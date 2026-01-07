"""
Concept Worker - Understanding Layer (LCM-style)

Generates semantic concept chunks from the timeline:
- Chunks transcript into 20-60s windows aligned to scenes
- Labels each chunk with concept type (problem_setup, twist, payoff, demo, etc.)
- Identifies intent tags (educational, emotional, controversial)
- Marks b-roll slots where visuals are referenced
- Assigns importance scores

Outputs: concepts.json
"""

import os
import json
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable

from .data_contracts import (
    TimelineJSON, ConceptsJSON, ConceptChunkJSON, BrollSlot,
    ConceptLabel, HOOK_PHRASES
)


CONCEPT_LABELS = [
    "intro", "problem_setup", "explanation", "demo", "tutorial",
    "twist", "payoff", "hot_take", "rant", "reaction", "story", "outro"
]

INTENT_TAGS = [
    "educational", "emotional", "controversial", "inspirational",
    "entertaining", "shocking", "relatable", "actionable"
]


class ConceptWorker:
    """Builds the concepts.json artifact from timeline data."""
    
    def __init__(self, artifacts_dir: str):
        self.artifacts_dir = artifacts_dir
        self.timeline: Optional[TimelineJSON] = None
        
    def run(self,
            timeline: Optional[TimelineJSON] = None,
            min_chunk_duration: float = 15.0,
            max_chunk_duration: float = 60.0,
            progress_callback: Optional[Callable[[str, int], None]] = None) -> ConceptsJSON:
        """
        Generate concept chunks from timeline data.
        
        Args:
            timeline: Pre-loaded timeline, or loads from artifacts_dir
            min_chunk_duration: Minimum chunk length in seconds
            max_chunk_duration: Maximum chunk length in seconds
            progress_callback: Optional progress callback(stage, percent)
        
        Returns:
            ConceptsJSON with semantic chunks
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Concept Worker: Understanding Layer")
        print(f"{'='*60}\n")
        
        if timeline is None:
            timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
            if not os.path.exists(timeline_path):
                raise FileNotFoundError(f"Timeline not found: {timeline_path}")
            timeline = TimelineJSON.load(timeline_path)
        
        self.timeline = timeline
        
        update_progress("Chunking", 0)
        raw_chunks = self._create_raw_chunks(min_chunk_duration, max_chunk_duration)
        update_progress("Chunking", 100)
        
        update_progress("Labeling", 0)
        concept_chunks = self._label_chunks(raw_chunks, progress_callback=lambda p: update_progress("Labeling", p))
        update_progress("Labeling", 100)
        
        concepts = ConceptsJSON(
            video_id=timeline.video_id,
            total_concepts=len(concept_chunks),
            concepts=concept_chunks
        )
        
        output_path = os.path.join(self.artifacts_dir, "concepts.json")
        concepts.save(output_path)
        print(f"\nSaved concepts to: {output_path}")
        
        self._print_summary(concepts)
        
        return concepts
    
    def _create_raw_chunks(self, 
                           min_duration: float, 
                           max_duration: float) -> List[Dict[str, Any]]:
        """
        Create raw transcript chunks aligned to scene boundaries.
        Uses scenes as natural break points, then merges/splits to target duration.
        """
        print("  Creating raw chunks from transcript and scenes...")
        
        if not self.timeline or not self.timeline.words:
            return []
        
        scene_times = [0.0]
        scene_times.extend([s.time for s in self.timeline.scenes])
        scene_times.append(self.timeline.duration)
        scene_times = sorted(set(scene_times))
        
        raw_chunks = []
        current_chunk_start = 0.0
        current_chunk_words = []
        
        for word in self.timeline.words:
            current_chunk_words.append(word)
            chunk_duration = word.end - current_chunk_start
            
            is_scene_boundary = any(
                abs(word.end - st) < 0.5 for st in scene_times
            )
            
            should_split = (
                (chunk_duration >= min_duration and is_scene_boundary) or
                chunk_duration >= max_duration
            )
            
            if should_split and current_chunk_words:
                raw_chunks.append({
                    "start": current_chunk_start,
                    "end": word.end,
                    "words": current_chunk_words,
                    "text": " ".join(w.word for w in current_chunk_words)
                })
                current_chunk_start = word.end
                current_chunk_words = []
        
        if current_chunk_words:
            raw_chunks.append({
                "start": current_chunk_start,
                "end": self.timeline.words[-1].end,
                "words": current_chunk_words,
                "text": " ".join(w.word for w in current_chunk_words)
            })
        
        print(f"  Created {len(raw_chunks)} raw chunks")
        return raw_chunks
    
    def _label_chunks(self, 
                      raw_chunks: List[Dict[str, Any]],
                      progress_callback: Optional[Callable[[int], None]] = None) -> List[ConceptChunkJSON]:
        """
        Label chunks using DETERMINISTIC heuristics (no LLM).
        Uses text patterns, position, and timeline signals for classification.
        """
        print("  Labeling chunks with deterministic heuristics...")
        
        if not raw_chunks:
            return []
        
        concept_chunks = []
        
        for i, chunk in enumerate(raw_chunks):
            if progress_callback:
                progress_callback(int((i / len(raw_chunks)) * 100))
            
            labels = self._classify_chunk_deterministic(chunk, i, len(raw_chunks))
            
            broll_slots = self._detect_broll_slots(chunk)
            
            concept_chunks.append(ConceptChunkJSON(
                concept_id=f"concept_{i+1:03d}",
                start=chunk["start"],
                end=chunk["end"],
                concept_label=labels["concept_label"],
                concept_summary=labels["summary"],
                intent_tags=labels["intent_tags"],
                importance=labels["importance"],
                entities=labels.get("entities", []),
                broll_slots=broll_slots,
                primary_speaker=None
            ))
        
        return concept_chunks
    
    def _classify_chunk_deterministic(self, 
                                      chunk: Dict[str, Any], 
                                      index: int, 
                                      total: int) -> Dict[str, Any]:
        """
        DETERMINISTIC classification using text patterns, position, AND timeline signals.
        Uses audio energy, motion, scene changes from perception layer.
        No LLM involved - same input always produces same output.
        """
        text = chunk["text"].lower()
        words = chunk.get("words", [])
        start = chunk["start"]
        end = chunk["end"]
        
        audio_energy = self._get_avg_audio_energy(start, end)
        motion_level = self._get_avg_motion(start, end)
        scene_count = self._count_scenes_in_range(start, end)
        speaker_changes = self._count_speaker_changes(start, end)
        
        if index == 0:
            label = "intro"
        elif index == total - 1:
            label = "outro"
        elif any(phrase in text for phrase in ["step", "first", "then", "next", "finally"]):
            label = "tutorial"
        elif any(phrase in text for phrase in ["look at this", "watch", "see how"]):
            label = "demo"
        elif audio_energy > 0.7 and any(phrase in text for phrase in ["i think", "my opinion", "honestly"]):
            label = "hot_take"
        elif any(phrase in text for phrase in ["but here's the thing", "plot twist", "actually"]):
            label = "twist"
        elif any(phrase in text for phrase in ["so basically", "the point is", "that's why"]):
            label = "payoff"
        elif speaker_changes >= 2:
            label = "reaction"
        elif motion_level > 0.6:
            label = "demo"
        elif audio_energy > 0.6:
            label = "rant" if "hate" in text or "annoying" in text else "story"
        else:
            label = "explanation"
        
        has_hook = any(phrase in text for phrase in HOOK_PHRASES)
        
        base_importance = 0.5
        if has_hook:
            base_importance += 0.2
        if audio_energy > 0.5:
            base_importance += 0.1
        if motion_level > 0.5:
            base_importance += 0.1
        if scene_count >= 2:
            base_importance += 0.05
        importance = min(1.0, base_importance)
        
        intent_tags = []
        if "learn" in text or "how to" in text or label == "tutorial":
            intent_tags.append("educational")
        if audio_energy > 0.6:
            intent_tags.append("emotional")
        if "opinion" in text or "think" in text:
            intent_tags.append("controversial")
        if not intent_tags:
            intent_tags.append("entertaining")
        
        return {
            "concept_label": label,
            "summary": chunk["text"][:80] + "...",
            "intent_tags": intent_tags[:3],
            "importance": round(importance, 2),
            "entities": [],
            "signals": {
                "audio_energy": round(audio_energy, 2),
                "motion_level": round(motion_level, 2),
                "scene_count": scene_count,
                "speaker_changes": speaker_changes
            }
        }
    
    def _get_avg_audio_energy(self, start: float, end: float) -> float:
        """Get average audio energy in time range from timeline."""
        if not self.timeline or not self.timeline.audio_energy:
            return 0.5
        samples = [a.energy for a in self.timeline.audio_energy 
                   if start <= a.time <= end]
        return sum(samples) / len(samples) if samples else 0.5
    
    def _get_avg_motion(self, start: float, end: float) -> float:
        """Get average motion in time range from timeline."""
        if not self.timeline or not self.timeline.motion_stats:
            return 0.5
        samples = [m.magnitude for m in self.timeline.motion_stats 
                   if start <= m.time <= end]
        return sum(samples) / len(samples) if samples else 0.5
    
    def _count_scenes_in_range(self, start: float, end: float) -> int:
        """Count scene changes in time range."""
        if not self.timeline or not self.timeline.scenes:
            return 0
        return sum(1 for s in self.timeline.scenes if start <= s.time <= end)
    
    def _count_speaker_changes(self, start: float, end: float) -> int:
        """Count speaker changes in time range."""
        if not self.timeline or not self.timeline.speakers:
            return 0
        changes = 0
        prev_speaker = None
        for seg in self.timeline.speakers:
            if seg.start >= start and seg.end <= end:
                if prev_speaker and seg.speaker_id != prev_speaker:
                    changes += 1
                prev_speaker = seg.speaker_id
        return changes
    
    def _detect_broll_slots(self, chunk: Dict[str, Any]) -> List[BrollSlot]:
        """
        Detect potential b-roll insertion points based on speech patterns.
        Looks for phrases that reference visuals.
        """
        broll_slots = []
        text = chunk["text"].lower()
        
        broll_triggers = [
            ("look at this", "visual demonstration"),
            ("here's the chart", "chart or graph"),
            ("as you can see", "visual example"),
            ("for example", "example footage"),
            ("step one", "step demonstration"),
            ("step two", "step demonstration"),
            ("step three", "step demonstration"),
            ("on screen", "screen capture"),
            ("this is what", "visual comparison"),
            ("the data shows", "data visualization"),
            ("let me show you", "demonstration"),
        ]
        
        for trigger, query in broll_triggers:
            if trigger in text:
                start_time = chunk["start"]
                for word in chunk.get("words", []):
                    if trigger.split()[0] in word.word.lower():
                        start_time = word.start
                        break
                
                broll_slots.append(BrollSlot(
                    time=start_time,
                    duration=3.0,
                    query=query,
                    reason=f"Speech contains '{trigger}'"
                ))
        
        return broll_slots
    
    def _print_summary(self, concepts: ConceptsJSON):
        """Print summary of generated concepts."""
        print(f"\n{'='*60}")
        print("Concepts Summary")
        print(f"{'='*60}")
        print(f"Total Concepts: {concepts.total_concepts}")
        
        label_counts = {}
        for c in concepts.concepts:
            label_counts[c.concept_label] = label_counts.get(c.concept_label, 0) + 1
        
        print("\nLabel Distribution:")
        for label, count in sorted(label_counts.items(), key=lambda x: -x[1]):
            print(f"  {label}: {count}")
        
        total_broll = sum(len(c.broll_slots) for c in concepts.concepts)
        print(f"\nB-roll Slots: {total_broll}")
        
        avg_importance = sum(c.importance for c in concepts.concepts) / len(concepts.concepts) if concepts.concepts else 0
        print(f"Average Importance: {avg_importance:.2f}")
        
        print(f"{'='*60}\n")


def run_concept_worker(artifacts_dir: str,
                       timeline: Optional[TimelineJSON] = None,
                       video_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Convenience function to run the concept worker.
    
    Args:
        artifacts_dir: Directory containing timeline.json
        timeline: Pre-loaded timeline (optional)
        video_id: Database video ID
    
    Returns:
        Dict with concepts path and stats
    """
    worker = ConceptWorker(artifacts_dir)
    concepts = worker.run(timeline=timeline)
    
    if video_id:
        concepts.video_id = video_id
        output_path = os.path.join(artifacts_dir, "concepts.json")
        concepts.save(output_path)
    
    return {
        "concepts_path": os.path.join(artifacts_dir, "concepts.json"),
        "video_id": video_id,
        "total_concepts": concepts.total_concepts,
        "labels": [c.concept_label for c in concepts.concepts],
        "broll_slots": sum(len(c.broll_slots) for c in concepts.concepts)
    }
