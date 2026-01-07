"""
Candidate Worker - Candidate Generation

Generates 500-2000 clip candidates from timeline and concept data:
- Uses concept boundaries as primary cut points
- Detects hook phrases for candidate starts
- Uses scene boundaries for clean cuts
- Considers OCR change points
- Creates sliding windows with overlap

Outputs: candidates.json
"""

import os
import json
from pathlib import Path
from typing import List, Optional, Dict, Any, Callable, Tuple
from dataclasses import dataclass, asdict

from .data_contracts import (
    TimelineJSON, ConceptsJSON, ClipCandidateJSON,
    CandidateFeatures, CandidateLabels, CandidateScores,
    ShotsJSON, Shot,
    HOOK_PHRASES
)


@dataclass
class RawCandidate:
    """Internal representation of a candidate before scoring."""
    candidate_id: str
    start: float
    end: float
    source_type: str
    source_concept_id: Optional[str] = None
    transcript: str = ""


class CandidateWorker:
    """Generates clip candidates from timeline and concept data."""
    
    ANGLE_SWITCH_BUFFER = 0.25
    
    def __init__(self, artifacts_dir: str):
        self.artifacts_dir = artifacts_dir
        self.timeline: Optional[TimelineJSON] = None
        self.concepts: Optional[ConceptsJSON] = None
        self.shots: Optional[ShotsJSON] = None
        
    def run(self,
            timeline: Optional[TimelineJSON] = None,
            concepts: Optional[ConceptsJSON] = None,
            min_duration: float = 15.0,
            max_duration: float = 60.0,
            target_candidates: int = 500,
            progress_callback: Optional[Callable[[str, int], None]] = None) -> List[ClipCandidateJSON]:
        """
        Generate clip candidates.
        
        Args:
            timeline: Pre-loaded timeline data
            concepts: Pre-loaded concepts data
            min_duration: Minimum clip duration
            max_duration: Maximum clip duration
            target_candidates: Target number of candidates to generate
            progress_callback: Progress callback(stage, percent)
        
        Returns:
            List of ClipCandidateJSON objects
        """
        
        def update_progress(stage: str, percent: int):
            if progress_callback:
                progress_callback(stage, percent)
            print(f"  [{stage}] {percent}%")
        
        print(f"\n{'='*60}")
        print("Candidate Worker: Generating Clip Candidates")
        print(f"{'='*60}\n")
        
        if timeline is None:
            timeline_path = os.path.join(self.artifacts_dir, "timeline.json")
            timeline = TimelineJSON.load(timeline_path)
        self.timeline = timeline
        
        if concepts is None:
            concepts_path = os.path.join(self.artifacts_dir, "concepts.json")
            if os.path.exists(concepts_path):
                concepts = ConceptsJSON.load(concepts_path)
        self.concepts = concepts
        
        shots_path = os.path.join(self.artifacts_dir, "shots.json")
        if os.path.exists(shots_path):
            self.shots = ShotsJSON.load(shots_path)
            print(f"  Loaded {self.shots.total_shots} shots from shots.json")
        
        update_progress("Signal candidates", 0)
        signal_candidates = self._generate_signal_based_candidates(min_duration, max_duration)
        update_progress("Signal candidates", 100)
        
        update_progress("Hook candidates", 0)
        hook_candidates = self._generate_hook_candidates(min_duration, max_duration)
        update_progress("Hook candidates", 100)
        
        update_progress("Concept candidates", 0)
        concept_candidates = self._generate_concept_candidates(min_duration, max_duration)
        update_progress("Concept candidates", 100)
        
        update_progress("Scene candidates", 0)
        scene_candidates = self._generate_scene_candidates(min_duration, max_duration)
        update_progress("Scene candidates", 100)
        
        update_progress("Sliding window", 0)
        window_candidates = self._generate_sliding_window_candidates(
            min_duration, max_duration, target_candidates
        )
        update_progress("Sliding window", 100)
        
        all_raw = signal_candidates + hook_candidates + concept_candidates + scene_candidates + window_candidates
        
        update_progress("Deduplication", 0)
        deduplicated = self._deduplicate_candidates(all_raw)
        update_progress("Deduplication", 100)
        
        update_progress("Feature extraction", 0)
        candidates = self._extract_features(deduplicated, progress_callback=lambda p: update_progress("Features", p))
        update_progress("Feature extraction", 100)
        
        output_path = os.path.join(self.artifacts_dir, "candidates.json")
        self._save_candidates(candidates, output_path)
        print(f"\nSaved {len(candidates)} candidates to: {output_path}")
        
        self._print_summary(candidates)
        
        return candidates
    
    def _generate_signal_based_candidates(self,
                                          min_dur: float,
                                          max_dur: float) -> List[RawCandidate]:
        """
        Generate candidates using multi-signal moment detection.
        
        Primary signals:
        - Audio energy spikes (high engagement moments)
        - Silence boundaries (natural break points)
        - Speaker turn changes
        - Scene change proximity
        
        This ensures clips contain meaningful moments, not random cuts.
        """
        if not self.timeline:
            return []
        
        print("  Generating signal-based candidates (energy spikes, silence, speaker turns)...")
        candidates = []
        
        moment_points = []
        
        if hasattr(self.timeline, 'audio_energy') and self.timeline.audio_energy:
            energies = self.timeline.audio_energy
            if len(energies) > 5:
                energy_values = [e.energy for e in energies]
                mean_energy = sum(energy_values) / len(energy_values)
                threshold = mean_energy * 1.5
                
                for i, e in enumerate(energies):
                    if e.energy > threshold:
                        moment_points.append({
                            'time': e.time,
                            'type': 'energy_spike',
                            'score': min(1.0, e.energy / max(energy_values)) if max(energy_values) > 0 else 0.5,
                            'use_as_start': True
                        })
        
        if hasattr(self.timeline, 'speakers') and self.timeline.speakers:
            prev_speaker = None
            for seg in self.timeline.speakers:
                if prev_speaker and seg.speaker_id != prev_speaker:
                    moment_points.append({
                        'time': seg.start,
                        'type': 'speaker_turn',
                        'score': 0.7,
                        'use_as_start': True
                    })
                prev_speaker = seg.speaker_id
        
        if self.timeline.words:
            words = self.timeline.words
            for i in range(1, len(words)):
                gap = words[i].start - words[i-1].end
                if gap > 0.8:
                    moment_points.append({
                        'time': words[i].start,
                        'type': 'silence_boundary',
                        'score': min(1.0, gap / 2.0),
                        'use_as_start': True
                    })
                    moment_points.append({
                        'time': words[i-1].end,
                        'type': 'silence_boundary_end',
                        'score': min(1.0, gap / 2.0),
                        'use_as_end': True
                    })
        
        if hasattr(self.timeline, 'scenes') and self.timeline.scenes:
            for scene in self.timeline.scenes:
                moment_points.append({
                    'time': scene.time,
                    'type': 'scene_change',
                    'score': scene.confidence if hasattr(scene, 'confidence') else 0.8,
                    'use_as_start': True,
                    'use_as_end': True
                })
        
        moment_points.sort(key=lambda m: m['time'])
        
        start_moments = [m for m in moment_points if m.get('use_as_start', False)]
        end_moments = [m for m in moment_points if m.get('use_as_end', False)]
        
        for start_moment in start_moments:
            start_time = start_moment['time']
            start_score = start_moment['score']
            
            for target_dur in [20, 30, 45, 60]:
                if target_dur < min_dur or target_dur > max_dur:
                    continue
                
                ideal_end = start_time + target_dur
                
                best_end = ideal_end
                best_end_score = 0.0
                
                for end_moment in end_moments:
                    end_time = end_moment['time']
                    if abs(end_time - ideal_end) < 5.0 and end_time > start_time + min_dur:
                        if end_moment['score'] > best_end_score:
                            best_end = end_time
                            best_end_score = end_moment['score']
                
                actual_end = min(best_end, self.timeline.duration)
                actual_duration = actual_end - start_time
                
                if min_dur <= actual_duration <= max_dur:
                    combined_score = (start_score + best_end_score) / 2
                    transcript = self._get_transcript_for_range(start_time, actual_end)
                    
                    if len(transcript.split()) >= 5:
                        candidates.append(RawCandidate(
                            candidate_id=f"signal_{len(candidates):04d}",
                            start=start_time,
                            end=actual_end,
                            source_type=f"signal_{start_moment['type']}",
                            transcript=transcript
                        ))
        
        print(f"  Generated {len(candidates)} signal-based candidates")
        return candidates

    def _generate_hook_candidates(self, 
                                   min_dur: float, 
                                   max_dur: float) -> List[RawCandidate]:
        """Generate candidates starting at hook phrases."""
        if not self.timeline or not self.timeline.words:
            return []
        
        print("  Searching for hook phrases...")
        candidates = []
        
        words = self.timeline.words
        full_text = " ".join(w.word.lower() for w in words)
        
        for phrase in HOOK_PHRASES:
            phrase_words = phrase.split()
            phrase_len = len(phrase_words)
            
            for i in range(len(words) - phrase_len + 1):
                window_text = " ".join(w.word.lower() for w in words[i:i+phrase_len])
                
                if phrase in window_text or window_text in phrase:
                    start_time = words[i].start
                    
                    for target_dur in [20, 30, 45, 60]:
                        if target_dur < min_dur or target_dur > max_dur:
                            continue
                        
                        end_time = min(start_time + target_dur, self.timeline.duration)
                        
                        if end_time - start_time >= min_dur:
                            transcript = self._get_transcript_for_range(start_time, end_time)
                            candidates.append(RawCandidate(
                                candidate_id=f"hook_{len(candidates):04d}",
                                start=start_time,
                                end=end_time,
                                source_type="hook_phrase",
                                transcript=transcript
                            ))
        
        print(f"  Found {len(candidates)} hook candidates")
        return candidates
    
    def _generate_concept_candidates(self, 
                                      min_dur: float, 
                                      max_dur: float) -> List[RawCandidate]:
        """Generate candidates from concept boundaries."""
        if not self.concepts or not self.concepts.concepts:
            return []
        
        print("  Generating concept-based candidates...")
        candidates = []
        
        high_importance_labels = ["twist", "payoff", "hot_take", "demo", "reaction"]
        
        for concept in self.concepts.concepts:
            duration = concept.end - concept.start
            
            if min_dur <= duration <= max_dur:
                candidates.append(RawCandidate(
                    candidate_id=f"concept_{concept.concept_id}",
                    start=concept.start,
                    end=concept.end,
                    source_type="concept_boundary",
                    source_concept_id=concept.concept_id,
                    transcript=concept.concept_summary or ""
                ))
            
            if concept.concept_label in high_importance_labels or concept.importance > 0.7:
                for offset in [-5, 0, 5]:
                    for target_dur in [20, 30, 45]:
                        start = max(0, concept.start + offset)
                        end = min(start + target_dur, self.timeline.duration if self.timeline else concept.end + 60)
                        
                        if end - start >= min_dur and end - start <= max_dur:
                            transcript = self._get_transcript_for_range(start, end)
                            candidates.append(RawCandidate(
                                candidate_id=f"concept_var_{len(candidates):04d}",
                                start=start,
                                end=end,
                                source_type="concept_boundary",
                                source_concept_id=concept.concept_id,
                                transcript=transcript
                            ))
        
        print(f"  Generated {len(candidates)} concept candidates")
        return candidates
    
    def _generate_scene_candidates(self, 
                                    min_dur: float, 
                                    max_dur: float) -> List[RawCandidate]:
        """Generate candidates aligned to scene boundaries."""
        if not self.timeline or not self.timeline.scenes:
            return []
        
        print("  Generating scene-based candidates...")
        candidates = []
        
        scene_times = [0.0] + [s.time for s in self.timeline.scenes] + [self.timeline.duration]
        scene_times = sorted(set(scene_times))
        
        for i, start_time in enumerate(scene_times[:-1]):
            for j, end_time in enumerate(scene_times[i+1:], i+1):
                duration = end_time - start_time
                
                if min_dur <= duration <= max_dur:
                    transcript = self._get_transcript_for_range(start_time, end_time)
                    candidates.append(RawCandidate(
                        candidate_id=f"scene_{len(candidates):04d}",
                        start=start_time,
                        end=end_time,
                        source_type="scene_boundary",
                        transcript=transcript
                    ))
                
                if duration > max_dur:
                    break
        
        print(f"  Generated {len(candidates)} scene candidates")
        return candidates
    
    def _generate_sliding_window_candidates(self,
                                             min_dur: float,
                                             max_dur: float,
                                             target_count: int) -> List[RawCandidate]:
        """Generate sliding window candidates to fill gaps."""
        if not self.timeline:
            return []
        
        print("  Generating sliding window candidates...")
        candidates = []
        
        duration = self.timeline.duration
        
        for window_size in [20, 30, 45, 60]:
            if window_size < min_dur or window_size > max_dur:
                continue
            
            step = window_size / 2
            
            start = 0.0
            while start + window_size <= duration:
                transcript = self._get_transcript_for_range(start, start + window_size)
                candidates.append(RawCandidate(
                    candidate_id=f"window_{len(candidates):04d}",
                    start=start,
                    end=start + window_size,
                    source_type="sliding_window",
                    transcript=transcript
                ))
                start += step
        
        print(f"  Generated {len(candidates)} window candidates")
        return candidates
    
    def _deduplicate_candidates(self, 
                                 candidates: List[RawCandidate],
                                 overlap_threshold: float = 0.8) -> List[RawCandidate]:
        """Remove near-duplicate candidates based on time overlap."""
        if not candidates:
            return []
        
        print(f"  Deduplicating {len(candidates)} candidates...")
        
        sorted_candidates = sorted(candidates, key=lambda c: (c.start, c.end))
        
        unique = []
        for candidate in sorted_candidates:
            is_duplicate = False
            
            for existing in unique[-20:]:
                overlap = self._calculate_overlap(
                    candidate.start, candidate.end,
                    existing.start, existing.end
                )
                
                if overlap > overlap_threshold:
                    is_duplicate = True
                    break
            
            if not is_duplicate:
                unique.append(candidate)
        
        print(f"  Kept {len(unique)} unique candidates")
        return unique
    
    def _calculate_overlap(self, 
                           s1: float, e1: float, 
                           s2: float, e2: float) -> float:
        """Calculate overlap ratio between two time ranges."""
        overlap_start = max(s1, s2)
        overlap_end = min(e1, e2)
        
        if overlap_start >= overlap_end:
            return 0.0
        
        overlap_duration = overlap_end - overlap_start
        min_duration = min(e1 - s1, e2 - s2)
        
        return overlap_duration / min_duration if min_duration > 0 else 0.0
    
    def _extract_features(self,
                          raw_candidates: List[RawCandidate],
                          progress_callback: Optional[Callable[[int], None]] = None) -> List[ClipCandidateJSON]:
        """Extract features from timeline data for each candidate."""
        if not self.timeline:
            return []
        
        print("  Extracting features for candidates...")
        candidates = []
        
        for i, raw in enumerate(raw_candidates):
            if progress_callback and i % 50 == 0:
                progress_callback(int((i / len(raw_candidates)) * 100))
            
            angle_features = self._compute_angle_features(raw.start, raw.end)
            
            features = CandidateFeatures(
                hook_phrases=self._count_hook_phrases(raw.transcript),
                speaker_changes=self._count_speaker_changes(raw.start, raw.end),
                scene_changes=self._count_scene_changes(raw.start, raw.end),
                audio_energy=self._avg_audio_energy(raw.start, raw.end),
                motion=self._avg_motion(raw.start, raw.end),
                word_count=self._count_words(raw.start, raw.end),
                asr_confidence=self._avg_asr_confidence(raw.start, raw.end),
                ocr_events=self._count_ocr_events(raw.start, raw.end),
                angle_switch_count=angle_features["angle_switch_count"],
                screen_share_present=angle_features["screen_share_present"],
                visual_continuity_score=angle_features["visual_continuity_score"],
                dominant_angle_id=angle_features["dominant_angle_id"],
                dominant_shot_type=angle_features["dominant_shot_type"]
            )
            
            candidates.append(ClipCandidateJSON(
                candidate_id=raw.candidate_id,
                start=raw.start,
                end=raw.end,
                duration=raw.end - raw.start,
                source_type=raw.source_type,
                source_concept_id=raw.source_concept_id,
                transcript=raw.transcript,
                features=features,
                labels=CandidateLabels(),
                scores=CandidateScores(),
                final_score=0.0
            ))
        
        return candidates
    
    def _get_transcript_for_range(self, start: float, end: float) -> str:
        """Get transcript text for a time range."""
        if not self.timeline or not self.timeline.words:
            return ""
        
        words = [w.word for w in self.timeline.words 
                 if w.start >= start and w.end <= end]
        return " ".join(words)
    
    def _count_hook_phrases(self, text: str) -> float:
        """Count hook phrases in text."""
        text_lower = text.lower()
        return sum(1 for phrase in HOOK_PHRASES if phrase in text_lower)
    
    def _count_speaker_changes(self, start: float, end: float) -> float:
        """Count speaker changes in range."""
        if not self.timeline or not self.timeline.speakers:
            return 0.0
        
        changes = 0
        prev_speaker = None
        
        for seg in self.timeline.speakers:
            if seg.start >= start and seg.end <= end:
                if prev_speaker and seg.speaker_id != prev_speaker:
                    changes += 1
                prev_speaker = seg.speaker_id
        
        return float(changes)
    
    def _count_scene_changes(self, start: float, end: float) -> float:
        """Count scene changes in range."""
        if not self.timeline or not self.timeline.scenes:
            return 0.0
        
        return sum(1 for s in self.timeline.scenes if start <= s.time <= end)
    
    def _avg_audio_energy(self, start: float, end: float) -> float:
        """Calculate average audio energy in range."""
        if not self.timeline or not self.timeline.audio_energy:
            return 0.0
        
        samples = [a.energy for a in self.timeline.audio_energy 
                   if start <= a.time <= end]
        return sum(samples) / len(samples) if samples else 0.0
    
    def _avg_motion(self, start: float, end: float) -> float:
        """Calculate average motion in range."""
        if not self.timeline or not self.timeline.motion_stats:
            return 0.0
        
        samples = [m.magnitude for m in self.timeline.motion_stats 
                   if start <= m.time <= end]
        return sum(samples) / len(samples) if samples else 0.0
    
    def _count_words(self, start: float, end: float) -> float:
        """Count words in range."""
        if not self.timeline or not self.timeline.words:
            return 0.0
        
        return sum(1 for w in self.timeline.words 
                   if w.start >= start and w.end <= end)
    
    def _avg_asr_confidence(self, start: float, end: float) -> float:
        """Calculate average ASR confidence in range."""
        if not self.timeline or not self.timeline.words:
            return 0.0
        
        words = [w for w in self.timeline.words 
                 if w.start >= start and w.end <= end]
        
        if not words:
            return 0.0
        
        return sum(w.confidence for w in words) / len(words)
    
    def _count_ocr_events(self, start: float, end: float) -> float:
        """Count OCR events in range."""
        if not self.timeline or not self.timeline.ocr_events:
            return 0.0
        
        return sum(1 for o in self.timeline.ocr_events 
                   if o.start >= start or o.end <= end)
    
    def _compute_angle_features(self, start: float, end: float) -> Dict[str, Any]:
        """Compute angle-related features for a candidate."""
        result = {
            "angle_switch_count": 0,
            "screen_share_present": False,
            "visual_continuity_score": 1.0,
            "dominant_angle_id": None,
            "dominant_shot_type": None
        }
        
        if not self.shots or not self.shots.shots:
            return result
        
        overlapping_shots = [
            s for s in self.shots.shots 
            if s.end > start and s.start < end
        ]
        
        if not overlapping_shots:
            return result
        
        angles_seen = []
        angle_durations: Dict[str, float] = {}
        shot_types_seen = []
        
        for shot in overlapping_shots:
            shot_start = max(shot.start, start)
            shot_end = min(shot.end, end)
            shot_duration = shot_end - shot_start
            
            if shot.angle_id:
                angles_seen.append(shot.angle_id)
                angle_durations[shot.angle_id] = angle_durations.get(shot.angle_id, 0) + shot_duration
            
            if shot.shot_type:
                shot_types_seen.append(shot.shot_type)
            
            if shot.shot_type == "screen_share":
                result["screen_share_present"] = True
        
        if len(angles_seen) > 1:
            result["angle_switch_count"] = sum(
                1 for i in range(1, len(angles_seen)) 
                if angles_seen[i] != angles_seen[i-1]
            )
        
        if angle_durations:
            result["dominant_angle_id"] = max(angle_durations.keys(), key=lambda k: angle_durations[k])
        
        if shot_types_seen:
            from collections import Counter
            result["dominant_shot_type"] = Counter(shot_types_seen).most_common(1)[0][0]
        
        clip_duration = end - start
        if clip_duration > 0 and result["angle_switch_count"] > 0:
            avg_segment = clip_duration / (result["angle_switch_count"] + 1)
            if avg_segment < 2.0:
                result["visual_continuity_score"] = 0.5
            elif avg_segment < 5.0:
                result["visual_continuity_score"] = 0.75
            else:
                result["visual_continuity_score"] = 1.0
        
        return result
    
    def _save_candidates(self, candidates: List[ClipCandidateJSON], path: str):
        """Save candidates to JSON file."""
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
                    "features": asdict(c.features),
                    "labels": asdict(c.labels),
                    "scores": asdict(c.scores),
                    "final_score": c.final_score
                }
                for c in candidates
            ]
        }
        
        with open(path, 'w') as f:
            json.dump(data, f, indent=2)
    
    def _print_summary(self, candidates: List[ClipCandidateJSON]):
        """Print summary of generated candidates."""
        print(f"\n{'='*60}")
        print("Candidate Summary")
        print(f"{'='*60}")
        print(f"Total Candidates: {len(candidates)}")
        
        source_counts = {}
        for c in candidates:
            source_counts[c.source_type] = source_counts.get(c.source_type, 0) + 1
        
        print("\nBy Source Type:")
        for source, count in sorted(source_counts.items(), key=lambda x: -x[1]):
            print(f"  {source}: {count}")
        
        if candidates:
            durations = [c.duration for c in candidates]
            print(f"\nDuration Range: {min(durations):.1f}s - {max(durations):.1f}s")
            print(f"Average Duration: {sum(durations)/len(durations):.1f}s")
        
        print(f"{'='*60}\n")


def run_candidate_worker(artifacts_dir: str,
                         min_duration: float = 15.0,
                         max_duration: float = 60.0) -> Dict[str, Any]:
    """
    Convenience function to run the candidate worker.
    """
    worker = CandidateWorker(artifacts_dir)
    candidates = worker.run(min_duration=min_duration, max_duration=max_duration)
    
    return {
        "candidates_path": os.path.join(artifacts_dir, "candidates.json"),
        "total_candidates": len(candidates),
        "source_types": list(set(c.source_type for c in candidates))
    }
