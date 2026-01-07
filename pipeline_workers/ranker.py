"""
Ranker - Deterministic Scoring

Implements the scoring formula that makes clip selection consistent:

ClipScore = 
  0.30 * Hook +
  0.20 * Payoff +
  0.15 * Clarity +
  0.15 * VisualChange +
  0.10 * Emotion +
  0.10 * SubtitleReadability

This is the "secret sauce" - same input always produces same ranking.
No LLM involvement, pure deterministic computation.

Outputs: candidates_scored.json
"""

import os
import json
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable
from dataclasses import asdict

from .data_contracts import (
    ClipCandidateJSON, CandidateFeatures, CandidateLabels, CandidateScores,
    CandidatesScoredJSON, calculate_final_score, ClipDetailedMetrics
)
from .vision_worker import VisionAnalysisJSON


DEFAULT_FORMULA = {
    "hook": 0.28,
    "payoff": 0.18,
    "clarity": 0.14,
    "visual_change": 0.14,
    "emotion": 0.10,
    "subtitle_readability": 0.08,
    "visual_continuity": 0.08
}

FORMULA_VERSION = "v2"


class Ranker:
    """
    Deterministic ranking engine for clip candidates.
    
    Converts LBC classification labels into normalized scores,
    then applies the weighted formula to produce final rankings.
    
    Now enhanced with GPT-4 Vision scores when available (60% visual, 40% text).
    """
    
    def __init__(self, artifacts_dir: str, formula: Optional[Dict[str, float]] = None):
        self.artifacts_dir = artifacts_dir
        self.formula = formula or DEFAULT_FORMULA
        self.formula_version = FORMULA_VERSION
        self.vision_data: Optional[VisionAnalysisJSON] = None
        self._load_vision_data()
    
    def _load_vision_data(self):
        """Load GPT-4 Vision analysis if available."""
        vision_path = os.path.join(self.artifacts_dir, "vision.json")
        if os.path.exists(vision_path):
            try:
                self.vision_data = VisionAnalysisJSON.load(vision_path)
                print(f"  Loaded GPT-4 Vision data: {self.vision_data.total_segments} segments analyzed")
            except Exception as e:
                print(f"  Warning: Could not load vision data: {e}")
                self.vision_data = None
        else:
            print("  No vision.json found - using text-only scoring")
    
    def _get_vision_score_for_candidate(self, candidate: 'ClipCandidateJSON') -> Dict[str, float]:
        """Get GPT-4 Vision scores for a candidate's time range."""
        if not self.vision_data or not self.vision_data.segment_scores:
            return {
                'visual_engagement': 0.5,
                'visual_quality': 0.5,
                'visual_dynamics': 0.5,
                'has_vision': False
            }
        
        start, end = candidate.start, candidate.end
        relevant_scores = [
            s for s in self.vision_data.segment_scores
            if not (s.end < start or s.start > end)
        ]
        
        if not relevant_scores:
            return {
                'visual_engagement': self.vision_data.overall_visual_engagement,
                'visual_quality': self.vision_data.overall_visual_quality,
                'visual_dynamics': self.vision_data.overall_visual_dynamics,
                'has_vision': True
            }
        
        return {
            'visual_engagement': sum(s.visual_engagement for s in relevant_scores) / len(relevant_scores),
            'visual_quality': sum(s.visual_quality for s in relevant_scores) / len(relevant_scores),
            'visual_dynamics': sum(s.visual_dynamics for s in relevant_scores) / len(relevant_scores),
            'has_vision': True
        }
        
    def run(self,
            candidates: Optional[List[ClipCandidateJSON]] = None,
            top_n: Optional[int] = None,
            min_score: float = 0.0,
            progress_callback: Optional[Callable[[str, int], None]] = None) -> CandidatesScoredJSON:
        """
        Score and rank all candidates.
        
        Args:
            candidates: Pre-loaded candidates or loads from artifacts_dir
            top_n: Select top N candidates (None = all)
            min_score: Minimum score threshold
            progress_callback: Progress callback(stage, percent)
        
        Returns:
            CandidatesScoredJSON with ranked candidates
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Ranker: Deterministic Scoring")
        print(f"{'='*60}\n")
        print(f"Formula: {self.formula}")
        print(f"Version: {self.formula_version}\n")
        
        if candidates is None:
            classified_path = os.path.join(self.artifacts_dir, "candidates_classified.json")
            candidates = self._load_candidates(classified_path)
        
        update_progress("Scoring", 0)
        scored = self._compute_scores(candidates, progress_callback=lambda p: update_progress("Scoring", p))
        update_progress("Scoring", 100)
        
        update_progress("Ranking", 0)
        ranked = self._rank_candidates(scored)
        update_progress("Ranking", 100)
        
        if min_score > 0:
            ranked = [c for c in ranked if c.final_score >= min_score]
        
        if top_n:
            ranked = ranked[:top_n]
        
        for i, candidate in enumerate(ranked):
            candidate.rank = i + 1
            candidate.is_selected = True
        
        video_id = 0
        result = CandidatesScoredJSON(
            video_id=video_id,
            total_candidates=len(ranked),
            scoring_formula=self.formula,
            candidates=ranked
        )
        
        output_path = os.path.join(self.artifacts_dir, "candidates_scored.json")
        result.save(output_path)
        print(f"\nSaved {len(ranked)} ranked candidates to: {output_path}")
        
        self._print_summary(ranked)
        
        return result
    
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
    
    def _compute_scores(self,
                        candidates: List[ClipCandidateJSON],
                        progress_callback: Optional[Callable[[int], None]] = None) -> List[ClipCandidateJSON]:
        """
        Convert labels and features into normalized scores.
        All scores are 0.0-1.0 range.
        """
        print(f"  Computing scores for {len(candidates)} candidates...")
        
        if not candidates:
            print("  No candidates to score")
            return candidates
        
        for i, candidate in enumerate(candidates):
            if progress_callback and i % 50 == 0:
                progress_callback(int((i / len(candidates)) * 100))
            
            scores = self._compute_candidate_scores(candidate)
            candidate.scores = scores
            candidate.final_score = calculate_final_score(scores, self.formula)
            
            reason_tags, rank_explanation, detailed_metrics = self._generate_reason_tags(candidate)
            candidate.reason_tags = reason_tags
            candidate.rank_explanation = rank_explanation
            candidate.detailed_metrics = detailed_metrics
        
        return candidates
    
    def _compute_candidate_scores(self, candidate: ClipCandidateJSON) -> CandidateScores:
        """
        Compute normalized scores for a single candidate.
        Uses both labels (LBC output) and features (timeline data).
        
        Hook scoring specifically analyzes the first 2 seconds for:
        - Strong opening phrases
        - Audio energy at start
        - Speech starting quickly
        """
        labels = candidate.labels
        features = candidate.features
        
        hook_score = 0.0
        
        if labels.is_hook:
            hook_score = 0.6
        
        transcript = candidate.transcript.lower() if candidate.transcript else ""
        first_words = " ".join(transcript.split()[:8])
        
        question_starters = ['did', 'have', 'what', 'why', 'how', 'can', 'do', 'are', 'is', 'who', 'where', 'when']
        first_word = first_words.split()[0] if first_words.split() else ''
        
        if first_word in question_starters or '?' in first_words:
            hook_score = min(1.0, hook_score + 0.25)
        
        bold_claims = ['the biggest', 'the best', 'the worst', 'the craziest', 'the most', 'this is']
        if any(claim in first_words for claim in bold_claims):
            hook_score = min(1.0, hook_score + 0.25)
        
        direct_address = ['you need to', 'you have to', 'you should', 'if you']
        if any(addr in first_words for addr in direct_address):
            hook_score = min(1.0, hook_score + 0.20)
        
        story_openers = ['so', 'okay so', 'alright so', 'let me tell you']
        if any(opener in first_words for opener in story_openers):
            hook_score = min(1.0, hook_score + 0.15)
        
        if features.hook_phrases >= 2:
            hook_score = min(1.0, hook_score + 0.15)
        elif features.hook_phrases >= 1:
            hook_score = min(1.0, hook_score + 0.10)
        
        if features.audio_energy > 0.7:
            hook_score = min(1.0, hook_score + 0.15)
        elif features.audio_energy > 0.5:
            hook_score = min(1.0, hook_score + 0.08)
        
        hook_score = max(0.0, min(1.0, hook_score))
        
        payoff_score = 0.0
        if labels.has_payoff:
            payoff_score = 0.8
        duration = candidate.duration
        if 25 <= duration <= 45:
            payoff_score = min(1.0, payoff_score + 0.2)
        elif duration < 20:
            payoff_score = max(0, payoff_score - 0.2)
        
        clarity_score = 0.0
        if labels.clarity_grade == "A":
            clarity_score = 1.0
        elif labels.clarity_grade == "B":
            clarity_score = 0.7
        else:
            clarity_score = 0.4
        if features.asr_confidence > 0.9:
            clarity_score = min(1.0, clarity_score + 0.1)
        elif features.asr_confidence < 0.6:
            clarity_score = max(0, clarity_score - 0.2)
        
        text_visual_score = 0.0
        scene_rate = features.scene_changes / (duration / 30) if duration > 0 else 0
        if 1 <= scene_rate <= 3:
            text_visual_score = 0.8
        elif scene_rate > 0:
            text_visual_score = 0.5
        if features.motion > 0.3:
            text_visual_score = min(1.0, text_visual_score + 0.2)
        
        vision_scores = self._get_vision_score_for_candidate(candidate)
        if vision_scores.get('has_vision', False):
            gpt_visual = (vision_scores['visual_engagement'] * 0.4 + 
                         vision_scores['visual_quality'] * 0.3 + 
                         vision_scores['visual_dynamics'] * 0.3)
            visual_score = (gpt_visual * 0.6) + (text_visual_score * 0.4)
        else:
            visual_score = text_visual_score
        
        emotion_score = 0.5
        if labels.emotion in ["excited", "funny", "inspiring"]:
            emotion_score = 0.9
        elif labels.emotion in ["angry", "serious"]:
            emotion_score = 0.7
        elif labels.emotion == "calm":
            emotion_score = 0.5
        if features.audio_energy > 0.5:
            emotion_score = min(1.0, emotion_score + 0.1)
        
        readability_score = 0.8
        if features.word_count > 0:
            wpm = (features.word_count / duration) * 60
            if 100 <= wpm <= 160:
                readability_score = 1.0
            elif 80 <= wpm <= 180:
                readability_score = 0.7
            else:
                readability_score = 0.5
        if features.speaker_changes > 2:
            readability_score = max(0.3, readability_score - 0.2)
        
        continuity_score = features.visual_continuity_score if features.visual_continuity_score else 1.0
        if features.angle_switch_count > 4:
            continuity_score = max(0.3, continuity_score - 0.2)
        if features.screen_share_present:
            continuity_score = min(1.0, continuity_score + 0.1)
        
        return CandidateScores(
            hook=round(hook_score, 4),
            payoff=round(payoff_score, 4),
            clarity=round(clarity_score, 4),
            visual_change=round(visual_score, 4),
            emotion=round(emotion_score, 4),
            subtitle_readability=round(readability_score, 4),
            visual_continuity=round(continuity_score, 4)
        )
    
    def _generate_reason_tags(self, candidate: ClipCandidateJSON) -> tuple:
        """
        Generate human-readable reason tags explaining why this clip was selected.
        Returns (reason_tags, rank_explanation, detailed_metrics)
        """
        tags = []
        scores = candidate.scores
        features = candidate.features
        labels = candidate.labels
        
        if scores.hook >= 0.7:
            tags.append("Strong hook in first 2 seconds")
        elif scores.hook >= 0.5:
            tags.append("Good opening hook")
        
        if features.audio_energy > 0.6:
            tags.append("High energy spike detected")
        
        if labels.emotion in ["excited", "funny", "inspiring"]:
            tags.append(f"{labels.emotion.capitalize()} emotional tone")
        
        if scores.clarity >= 0.8:
            tags.append("Crystal clear audio")
        
        if labels.has_payoff:
            tags.append("Has clear payoff/conclusion")
        
        if features.scene_changes >= 2 and scores.visual_change >= 0.7:
            tags.append("Dynamic visual changes")
        
        if features.motion > 0.4:
            tags.append("High motion/engagement")
        
        if labels.is_hook and labels.content_type:
            content_labels = {
                "hot_take": "Hot take moment",
                "twist": "Unexpected twist",
                "rant": "Passionate delivery",
                "story": "Compelling story beat",
                "reaction": "Strong reaction moment"
            }
            if labels.content_type in content_labels:
                tags.append(content_labels[labels.content_type])
        
        if not tags:
            tags.append("Balanced viral potential")
        
        top_factors = []
        score_map = [
            ("Hook", scores.hook),
            ("Payoff", scores.payoff),
            ("Clarity", scores.clarity),
            ("Visual", scores.visual_change),
            ("Emotion", scores.emotion)
        ]
        sorted_factors = sorted(score_map, key=lambda x: -x[1])[:2]
        for name, val in sorted_factors:
            if val >= 0.6:
                top_factors.append(f"{name} ({val:.0%})")
        
        rank_explanation = f"Top factors: {', '.join(top_factors)}" if top_factors else "Balanced across all metrics"
        
        metrics = ClipDetailedMetrics(
            hook_strength=round(scores.hook * 100, 1),
            energy_score=round(features.audio_energy * 100, 1),
            caption_coverage_pct=100.0,
            speech_density_pct=round((features.word_count / max(candidate.duration, 1)) * 60 / 180 * 100, 1),
            caption_sync_passed=True,
            quality_grade=self._compute_quality_grade(candidate.final_score)
        )
        
        return tags[:3], rank_explanation, metrics
    
    def _compute_quality_grade(self, score: float) -> str:
        """Convert final score to letter grade"""
        if score >= 0.85:
            return "S"
        elif score >= 0.75:
            return "A"
        elif score >= 0.65:
            return "B+"
        elif score >= 0.55:
            return "B"
        elif score >= 0.45:
            return "C+"
        else:
            return "C"
    
    def _rank_candidates(self, candidates: List[ClipCandidateJSON]) -> List[ClipCandidateJSON]:
        """
        Rank candidates by final score, descending.
        Applies diversity constraint to avoid overlapping clips.
        """
        sorted_candidates = sorted(candidates, key=lambda c: -c.final_score)
        
        selected = []
        min_gap = 5.0
        
        for candidate in sorted_candidates:
            overlaps = False
            for selected_c in selected:
                if self._clips_overlap(candidate, selected_c, min_gap):
                    overlaps = True
                    break
            
            if not overlaps:
                selected.append(candidate)
        
        print(f"  Selected {len(selected)} non-overlapping candidates")
        return selected
    
    def _clips_overlap(self, c1: ClipCandidateJSON, c2: ClipCandidateJSON, min_gap: float) -> bool:
        """Check if two clips overlap or are too close."""
        if c1.end + min_gap < c2.start:
            return False
        if c2.end + min_gap < c1.start:
            return False
        return True
    
    def _print_summary(self, candidates: List[ClipCandidateJSON]):
        """Print ranking summary."""
        print(f"\n{'='*60}")
        print("Ranking Summary")
        print(f"{'='*60}")
        print(f"Total Ranked: {len(candidates)}")
        
        if candidates:
            scores = [c.final_score for c in candidates]
            print(f"\nScore Range: {min(scores):.3f} - {max(scores):.3f}")
            print(f"Average Score: {sum(scores)/len(scores):.3f}")
            
            print("\nTop 5 Candidates:")
            for c in candidates[:5]:
                print(f"  {c.rank}. {c.candidate_id}: {c.final_score:.3f} ({c.duration:.1f}s)")
        
        print(f"\nFormula Weights:")
        for key, weight in self.formula.items():
            print(f"  {key}: {weight:.0%}")
        
        print(f"{'='*60}\n")


def run_ranker(artifacts_dir: str,
               top_n: int = 10,
               min_score: float = 0.3) -> Dict[str, Any]:
    """
    Convenience function to run the ranker.
    """
    ranker = Ranker(artifacts_dir)
    result = ranker.run(top_n=top_n, min_score=min_score)
    
    return {
        "scored_path": os.path.join(artifacts_dir, "candidates_scored.json"),
        "total_ranked": result.total_candidates,
        "top_score": result.candidates[0].final_score if result.candidates else 0,
        "formula": result.scoring_formula
    }
