"""
Classify Worker - Decision Layer (LBC-style)

Classifies each candidate with fixed labels using verbalizer prompts:
- is_hook: yes/no
- has_payoff: yes/no (within 45s)
- clarity_grade: A/B/C
- needs_broll: yes/no
- platform_fit: shorts/reels/tiktok/youtube
- emotion: excited/calm/angry/funny
- content_type: tutorial/reaction/story/rant

This is the key innovation from the LBC paper - turning LLM into a reliable
classifier using structured prompts and verbalizers for stable outputs.

Outputs: Updates candidates with classification labels
"""

import os
import json
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable
import openai

from .data_contracts import (
    ClipCandidateJSON, CandidateLabels, CandidateScores,
    CandidateFeatures, CandidatesScoredJSON, calculate_final_score
)


CLARITY_GRADES = ["A", "B", "C"]
PLATFORMS = ["shorts", "reels", "tiktok", "youtube"]
EMOTIONS = ["excited", "calm", "angry", "funny", "serious", "inspiring"]
CONTENT_TYPES = ["tutorial", "reaction", "story", "rant", "explanation", "demo"]


class ClassifyWorker:
    """
    LBC-style classification worker.
    
    Uses structured prompts with verbalizers to get stable, consistent
    classifications from the LLM rather than freeform text.
    """
    
    def __init__(self, artifacts_dir: str):
        self.artifacts_dir = artifacts_dir
        self.candidates: List[ClipCandidateJSON] = []
        
    def run(self,
            candidates: Optional[List[ClipCandidateJSON]] = None,
            batch_size: int = 5,
            progress_callback: Optional[Callable[[str, int], None]] = None) -> List[ClipCandidateJSON]:
        """
        Classify all candidates with LBC-style labels.
        
        Args:
            candidates: Pre-loaded candidates or loads from artifacts_dir
            batch_size: Number of candidates to classify per LLM call
            progress_callback: Progress callback(stage, percent)
        
        Returns:
            List of candidates with labels filled in
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Classify Worker: LBC-Style Classification")
        print(f"{'='*60}\n")
        
        if candidates is None:
            candidates_path = os.path.join(self.artifacts_dir, "candidates.json")
            candidates = self._load_candidates(candidates_path)
        
        self.candidates = candidates
        
        update_progress("Classification", 0)
        classified = self._classify_all(batch_size, progress_callback=lambda p: update_progress("Classification", p))
        update_progress("Classification", 100)
        
        output_path = os.path.join(self.artifacts_dir, "candidates_classified.json")
        self._save_candidates(classified, output_path)
        print(f"\nSaved classified candidates to: {output_path}")
        
        self._print_summary(classified)
        
        return classified
    
    def _load_candidates(self, path: str) -> List[ClipCandidateJSON]:
        """Load candidates from JSON file."""
        with open(path, 'r') as f:
            data = json.load(f)
        
        candidates = []
        for c in data.get("candidates", []):
            candidates.append(ClipCandidateJSON(
                candidate_id=c["candidate_id"],
                start=c["start"],
                end=c["end"],
                duration=c["duration"],
                source_type=c["source_type"],
                source_concept_id=c.get("source_concept_id"),
                transcript=c.get("transcript", ""),
                features=CandidateFeatures(**c.get("features", {})),
                labels=CandidateLabels(**c.get("labels", {})),
                scores=CandidateScores(**c.get("scores", {})),
                final_score=c.get("final_score", 0.0)
            ))
        
        return candidates
    
    def _classify_all(self,
                      batch_size: int,
                      progress_callback: Optional[Callable[[int], None]] = None) -> List[ClipCandidateJSON]:
        """Classify all candidates in batches."""
        print(f"  Classifying {len(self.candidates)} candidates...")
        
        classified = []
        
        for i in range(0, len(self.candidates), batch_size):
            batch = self.candidates[i:i+batch_size]
            
            if progress_callback:
                progress_callback(int((i / len(self.candidates)) * 100))
            
            batch_results = self._classify_batch(batch)
            classified.extend(batch_results)
        
        return classified
    
    def _classify_batch(self, batch: List[ClipCandidateJSON]) -> List[ClipCandidateJSON]:
        """
        Classify a batch of candidates using LBC-style prompts.
        Uses structured JSON output for reliable parsing.
        """
        
        batch_prompts = []
        for i, candidate in enumerate(batch):
            transcript = candidate.transcript[:500] if candidate.transcript else "[no transcript]"
            batch_prompts.append(f"""
CANDIDATE {i+1}:
Duration: {candidate.duration:.1f}s
Transcript: "{transcript}"
Hook phrases: {candidate.features.hook_phrases}
Scene changes: {candidate.features.scene_changes}
Audio energy: {candidate.features.audio_energy:.2f}
""")
        
        prompt = f"""You are a video clip classifier. Classify each candidate using ONLY the allowed values.

{chr(10).join(batch_prompts)}

For each candidate, classify:
1. is_hook: true if starts with attention-grabbing hook, false otherwise
2. has_payoff: true if has clear resolution/conclusion, false otherwise  
3. clarity_grade: "A" (crystal clear), "B" (mostly clear), "C" (confusing/rambling)
4. needs_broll: true if references visuals that aren't in speech, false otherwise
5. platform_fit: "shorts" (under 60s, punchy), "reels" (visual focus), "tiktok" (trendy/casual), "youtube" (longer form)
6. emotion: "excited", "calm", "angry", "funny", "serious", or "inspiring"
7. content_type: "tutorial", "reaction", "story", "rant", "explanation", or "demo"

Respond with JSON array of classifications:
[
  {{"is_hook": true, "has_payoff": false, "clarity_grade": "A", "needs_broll": false, "platform_fit": "tiktok", "emotion": "excited", "content_type": "tutorial"}},
  ...
]"""
        
        try:
            api_key = os.environ.get('OpenAI_API_Key')
            if not api_key:
                raise ValueError("OpenAI_API_Key not found")
            client = openai.OpenAI(api_key=api_key)
            response = client.chat.completions.create(
                model="gpt-4o",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                max_tokens=500,
                temperature=0.1
            )
            
            content = response.choices[0].message.content
            result = json.loads(content)
            
            if isinstance(result, dict) and "classifications" in result:
                classifications = result["classifications"]
            elif isinstance(result, list):
                classifications = result
            else:
                classifications = [result]
            
            for i, candidate in enumerate(batch):
                if i < len(classifications):
                    labels = classifications[i]
                    candidate.labels = CandidateLabels(
                        is_hook=labels.get("is_hook", False),
                        has_payoff=labels.get("has_payoff", False),
                        clarity_grade=self._validate_clarity(labels.get("clarity_grade", "B")),
                        needs_broll=labels.get("needs_broll", False),
                        platform_fit=self._validate_platform(labels.get("platform_fit", "shorts")),
                        emotion=self._validate_emotion(labels.get("emotion", "calm")),
                        content_type=self._validate_content_type(labels.get("content_type", "explanation"))
                    )
                else:
                    candidate.labels = self._fallback_labels(candidate)
            
            return batch
            
        except Exception as e:
            print(f"    Warning: Batch classification failed: {e}")
            for candidate in batch:
                candidate.labels = self._fallback_labels(candidate)
            return batch
    
    def _validate_clarity(self, value: str) -> str:
        """Validate clarity grade."""
        if value in CLARITY_GRADES:
            return value
        return "B"
    
    def _validate_platform(self, value: str) -> str:
        """Validate platform."""
        value = value.lower()
        if value in PLATFORMS:
            return value
        return "shorts"
    
    def _validate_emotion(self, value: str) -> str:
        """Validate emotion."""
        value = value.lower()
        if value in EMOTIONS:
            return value
        return "calm"
    
    def _validate_content_type(self, value: str) -> str:
        """Validate content type."""
        value = value.lower()
        if value in CONTENT_TYPES:
            return value
        return "explanation"
    
    def _fallback_labels(self, candidate: ClipCandidateJSON) -> CandidateLabels:
        """Generate intelligent fallback labels using heuristics when OpenAI fails."""
        import re
        
        transcript = (candidate.transcript or "").lower()
        
        is_hook = candidate.features.hook_phrases > 0
        hook_patterns = [
            r'\b(you won\'?t believe|here\'?s the thing|listen|watch this|check this out)\b',
            r'\b(secret|truth|never|always|best|worst|amazing|shocking)\b',
            r'\b(why|how|what if|did you know|the problem|the reason)\b',
            r'^\s*(so|now|okay|alright|look)\b',
        ]
        for pattern in hook_patterns:
            if re.search(pattern, transcript[:100]):
                is_hook = True
                break
        
        has_payoff = candidate.duration > 25
        payoff_patterns = [
            r'\b(that\'?s why|so that\'?s|and that\'?s how|the point is|in conclusion)\b',
            r'\b(lesson|takeaway|remember|key|important)\b',
            r'[!?]{1,2}\s*$',
        ]
        for pattern in payoff_patterns:
            if re.search(pattern, transcript[-150:] if len(transcript) > 150 else transcript):
                has_payoff = True
                break
        
        asr_conf = candidate.features.asr_confidence
        if asr_conf > 0.85:
            clarity = "A"
        elif asr_conf > 0.7:
            clarity = "B"
        else:
            clarity = "C"
        
        emotion = "calm"
        emotion_patterns = {
            "excited": r'\b(amazing|incredible|awesome|wow|excited|love|fantastic|insane|crazy)\b',
            "funny": r'\b(lol|haha|hilarious|joke|funny|lmao)\b',
            "angry": r'\b(hate|angry|furious|ridiculous|stupid|terrible|worst)\b',
            "inspiring": r'\b(dream|believe|possible|achieve|success|powerful|change)\b',
            "serious": r'\b(important|serious|critical|issue|problem|concern)\b',
        }
        for emo, pattern in emotion_patterns.items():
            if re.search(pattern, transcript):
                emotion = emo
                break
        
        if candidate.features.audio_energy > 0.7:
            if emotion == "calm":
                emotion = "excited"
        
        duration = candidate.duration
        if duration < 30:
            platform = "tiktok"
        elif duration < 60:
            platform = "shorts"
        else:
            platform = "youtube"
        
        content_type = "explanation"
        if re.search(r'\b(step|first|then|finally|how to|tutorial)\b', transcript):
            content_type = "tutorial"
        elif re.search(r'\b(react|response|watching|saw|can\'?t believe)\b', transcript):
            content_type = "reaction"
        elif re.search(r'\b(story|happened|experience|told|remember when)\b', transcript):
            content_type = "story"
        elif re.search(r'\b(frustrated|annoying|rant|vent|hate when)\b', transcript):
            content_type = "rant"
        
        return CandidateLabels(
            is_hook=is_hook,
            has_payoff=has_payoff,
            clarity_grade=clarity,
            needs_broll=False,
            platform_fit=platform,
            emotion=emotion,
            content_type=content_type
        )
    
    def _save_candidates(self, candidates: List[ClipCandidateJSON], path: str):
        """Save classified candidates to JSON."""
        data = {
            "total_candidates": len(candidates),
            "candidates": [
                {
                    "candidate_id": c.candidate_id,
                    "start": c.start,
                    "end": c.end,
                    "duration": c.duration,
                    "source_type": c.source_type,
                    "source_concept_id": c.source_concept_id,
                    "transcript": c.transcript,
                    "features": {
                        "hook_phrases": c.features.hook_phrases,
                        "speaker_changes": c.features.speaker_changes,
                        "scene_changes": c.features.scene_changes,
                        "audio_energy": c.features.audio_energy,
                        "motion": c.features.motion,
                        "word_count": c.features.word_count,
                        "asr_confidence": c.features.asr_confidence,
                        "ocr_events": c.features.ocr_events
                    },
                    "labels": {
                        "is_hook": c.labels.is_hook,
                        "has_payoff": c.labels.has_payoff,
                        "clarity_grade": c.labels.clarity_grade,
                        "needs_broll": c.labels.needs_broll,
                        "platform_fit": c.labels.platform_fit,
                        "emotion": c.labels.emotion,
                        "content_type": c.labels.content_type
                    },
                    "scores": {
                        "hook": c.scores.hook,
                        "payoff": c.scores.payoff,
                        "clarity": c.scores.clarity,
                        "visual_change": c.scores.visual_change,
                        "emotion": c.scores.emotion,
                        "subtitle_readability": c.scores.subtitle_readability
                    },
                    "final_score": c.final_score
                }
                for c in candidates
            ]
        }
        
        with open(path, 'w') as f:
            json.dump(data, f, indent=2)
    
    def _print_summary(self, candidates: List[ClipCandidateJSON]):
        """Print classification summary."""
        print(f"\n{'='*60}")
        print("Classification Summary")
        print(f"{'='*60}")
        print(f"Total Classified: {len(candidates)}")
        
        hooks = sum(1 for c in candidates if c.labels.is_hook)
        print(f"\nHooks: {hooks} ({100*hooks/len(candidates):.1f}%)")
        
        payoffs = sum(1 for c in candidates if c.labels.has_payoff)
        print(f"Has Payoff: {payoffs} ({100*payoffs/len(candidates):.1f}%)")
        
        grade_counts = {}
        for c in candidates:
            grade = c.labels.clarity_grade or "B"
            grade_counts[grade] = grade_counts.get(grade, 0) + 1
        
        print("\nClarity Grades:")
        for grade in ["A", "B", "C"]:
            count = grade_counts.get(grade, 0)
            print(f"  {grade}: {count}")
        
        platform_counts = {}
        for c in candidates:
            plat = c.labels.platform_fit or "shorts"
            platform_counts[plat] = platform_counts.get(plat, 0) + 1
        
        print("\nPlatform Fit:")
        for plat, count in sorted(platform_counts.items(), key=lambda x: -x[1]):
            print(f"  {plat}: {count}")
        
        print(f"{'='*60}\n")


def run_classify_worker(artifacts_dir: str) -> Dict[str, Any]:
    """Convenience function to run the classify worker."""
    worker = ClassifyWorker(artifacts_dir)
    candidates = worker.run()
    
    return {
        "classified_path": os.path.join(artifacts_dir, "candidates_classified.json"),
        "total_classified": len(candidates),
        "hooks": sum(1 for c in candidates if c.labels.is_hook),
        "grade_a": sum(1 for c in candidates if c.labels.clarity_grade == "A")
    }
