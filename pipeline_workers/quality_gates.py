"""
Quality Gates Module - Clip Quality Enforcement

Ensures clips meet minimum quality standards before rendering:
- Hook score threshold >= 0.35 (first 2 seconds must be engaging)
- Caption coverage >= 95% of spoken words
- Caption drift <= 200ms median
- Speech density >= 25%
- No mid-word cuts at start/end
- Clean boundaries with proper padding

Bad clips are rejected, never shipped.
"""

import logging
from dataclasses import dataclass, asdict, field
from typing import List, Optional, Dict, Any, Tuple
from enum import Enum

logger = logging.getLogger(__name__)


class QualityGateResult(str, Enum):
    PASSED = "passed"
    FAILED_HOOK = "failed_hook"
    FAILED_CAPTION_COVERAGE = "failed_caption_coverage"
    FAILED_CAPTION_DRIFT = "failed_caption_drift"
    FAILED_MID_WORD_CUT = "failed_mid_word_cut"
    FAILED_DURATION = "failed_duration"
    FAILED_SPEECH_DENSITY = "failed_speech_density"


@dataclass
class QualityGateConfig:
    """
    Configuration for quality gate thresholds.
    
    Default thresholds (per spec):
    - Hook score >= 0.35
    - Caption coverage >= 95%
    - Caption drift <= 200ms (relaxed to 500ms for non-English)
    - Speech density >= 25%
    - Overall score >= 0.35
    
    Non-English content uses relaxed thresholds since Whisper
    transcription may have less accurate timing for non-English.
    """
    min_hook_score: float = 0.35
    min_caption_coverage: float = 0.95
    max_caption_drift_ms: float = 200.0
    max_caption_drift_ms_non_english: float = 500.0
    min_word_padding_ms: float = 100.0
    min_duration: float = 15.0
    max_duration: float = 90.0
    min_speech_density: float = 0.25
    min_overall_score: float = 0.35
    is_english: bool = True


@dataclass
class HookAnalysisResult:
    """Detailed hook analysis for first 2 seconds"""
    hook_score: float
    first_words: str
    has_strong_opener: bool
    audio_energy_start: float
    speech_starts_within: float
    hook_techniques: List[str] = field(default_factory=list)


@dataclass
class CaptionQualityResult:
    """Caption quality metrics"""
    word_coverage: float
    median_drift_ms: float
    max_drift_ms: float
    missing_words: int
    total_words: int
    has_mid_word_cut_start: bool
    has_mid_word_cut_end: bool
    word_boundary_padding_start_ms: float
    word_boundary_padding_end_ms: float


@dataclass
class QualityReport:
    """Full quality assessment report for a clip candidate"""
    candidate_id: str
    result: QualityGateResult
    passed: bool
    hook_analysis: Optional[HookAnalysisResult]
    caption_quality: Optional[CaptionQualityResult]
    speech_density: float
    overall_score: float
    failure_reasons: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)


class QualityGates:
    """
    Quality gate enforcement for clip candidates.
    
    Ensures every clip that ships meets minimum quality standards.
    """
    
    def __init__(self, config: Optional[QualityGateConfig] = None):
        self.config = config or QualityGateConfig()
    
    def evaluate_candidate(self,
                           candidate: Dict[str, Any],
                           words: List[Dict[str, Any]],
                           audio_analysis: Optional[Dict[str, Any]] = None) -> QualityReport:
        """
        Evaluate a clip candidate against all quality gates.
        
        Args:
            candidate: Clip candidate with start, end, transcript, features
            words: List of word events with start, end, word
            audio_analysis: Optional audio analysis data
        
        Returns:
            QualityReport with pass/fail status and detailed metrics
        """
        start = candidate.get('start', 0)
        end = candidate.get('end', 0)
        duration = end - start
        candidate_id = candidate.get('candidate_id', 'unknown')
        
        failure_reasons = []
        recommendations = []
        
        if duration < self.config.min_duration:
            failure_reasons.append(f"Duration {duration:.1f}s below minimum {self.config.min_duration}s")
        if duration > self.config.max_duration:
            failure_reasons.append(f"Duration {duration:.1f}s exceeds maximum {self.config.max_duration}s")
        
        clip_words = self._get_words_in_range(words, start, end)
        
        hook_analysis = self._analyze_hook(candidate, clip_words, audio_analysis, start)
        if hook_analysis.hook_score < self.config.min_hook_score:
            failure_reasons.append(
                f"Hook score {hook_analysis.hook_score:.2f} below threshold {self.config.min_hook_score}"
            )
            recommendations.append("Start clip at a stronger hook phrase or high-energy moment")
        
        caption_quality = self._analyze_caption_quality(candidate, clip_words, start, end)
        
        if caption_quality.word_coverage < self.config.min_caption_coverage:
            failure_reasons.append(
                f"Caption coverage {caption_quality.word_coverage:.1%} below {self.config.min_caption_coverage:.0%}"
            )
            recommendations.append("Ensure all spoken words have accurate timestamps")
        
        max_drift = self.config.max_caption_drift_ms if self.config.is_english else self.config.max_caption_drift_ms_non_english
        if caption_quality.median_drift_ms > max_drift:
            failure_reasons.append(
                f"Caption drift {caption_quality.median_drift_ms:.0f}ms exceeds {max_drift:.0f}ms"
            )
            recommendations.append("Use forced alignment to improve caption timing")
        
        if caption_quality.has_mid_word_cut_start or caption_quality.has_mid_word_cut_end:
            failure_reasons.append("Clip cuts mid-word at start or end")
            recommendations.append("Add padding at word boundaries to avoid mid-word cuts")
        
        speech_density = self._calculate_speech_density(clip_words, duration)
        if speech_density < self.config.min_speech_density:
            failure_reasons.append(
                f"Speech density {speech_density:.1%} below minimum {self.config.min_speech_density:.0%}"
            )
            recommendations.append("Select clips with more continuous speech")
        
        overall_score = candidate.get('final_score', 0.0)
        if overall_score < self.config.min_overall_score:
            failure_reasons.append(
                f"Overall score {overall_score:.2f} below threshold {self.config.min_overall_score}"
            )
        
        passed = len(failure_reasons) == 0
        
        if failure_reasons:
            if "Hook score" in failure_reasons[0]:
                result = QualityGateResult.FAILED_HOOK
            elif "Caption coverage" in failure_reasons[0]:
                result = QualityGateResult.FAILED_CAPTION_COVERAGE
            elif "Caption drift" in failure_reasons[0]:
                result = QualityGateResult.FAILED_CAPTION_DRIFT
            elif "mid-word" in failure_reasons[0]:
                result = QualityGateResult.FAILED_MID_WORD_CUT
            elif "Duration" in failure_reasons[0]:
                result = QualityGateResult.FAILED_DURATION
            elif "Speech density" in failure_reasons[0]:
                result = QualityGateResult.FAILED_SPEECH_DENSITY
            else:
                result = QualityGateResult.FAILED_HOOK
        else:
            result = QualityGateResult.PASSED
        
        return QualityReport(
            candidate_id=candidate_id,
            result=result,
            passed=passed,
            hook_analysis=hook_analysis,
            caption_quality=caption_quality,
            speech_density=speech_density,
            overall_score=overall_score,
            failure_reasons=failure_reasons,
            recommendations=recommendations
        )
    
    def _get_words_in_range(self, 
                            words: List[Dict[str, Any]], 
                            start: float, 
                            end: float) -> List[Dict[str, Any]]:
        """Get words that fall within the clip time range"""
        clip_words = []
        for w in words:
            word_start = w.get('start', 0)
            word_end = w.get('end', word_start)
            if word_end > start and word_start < end:
                clip_words.append(w)
        return clip_words
    
    def _analyze_hook(self,
                      candidate: Dict[str, Any],
                      clip_words: List[Dict[str, Any]],
                      audio_analysis: Optional[Dict[str, Any]],
                      clip_start: float) -> HookAnalysisResult:
        """
        Analyze the hook strength in the first 2 seconds.
        
        Hook score is based on:
        - Hook phrase detection
        - Audio energy at start
        - Speech starting quickly
        - Engagement techniques
        """
        hook_window = 2.0
        hook_words = [w for w in clip_words 
                      if w.get('start', 0) < clip_start + hook_window]
        
        first_words_text = " ".join(w.get('word', '') for w in hook_words[:10]).lower()
        
        hook_score = 0.3
        techniques = []
        
        question_starters = ['did', 'have', 'what', 'why', 'how', 'can', 'do', 'are', 'is', 'who', 'where', 'when']
        bold_starters = ['the', 'this', "i'm", "i've", 'nobody', 'everyone', 'secret']
        story_starters = ['so', 'okay', 'alright', 'one', 'last', 'you']
        
        first_word = first_words_text.split()[0] if first_words_text.split() else ''
        
        if first_word in question_starters or '?' in first_words_text[:50]:
            hook_score += 0.25
            techniques.append('question_hook')
        
        if any(s in first_words_text[:30] for s in ['the biggest', 'the best', 'the worst', 'the craziest', 'the most']):
            hook_score += 0.25
            techniques.append('bold_claim')
        
        if 'you need to' in first_words_text or 'you have to' in first_words_text:
            hook_score += 0.20
            techniques.append('direct_address')
        
        if first_word in story_starters:
            hook_score += 0.15
            techniques.append('story_opener')
        
        audio_energy_start = 0.5
        if audio_analysis:
            energy_profile = audio_analysis.get('energy_profile', [])
            for ep in energy_profile:
                if ep.get('start', 0) <= clip_start + 1 <= ep.get('end', 0):
                    audio_energy_start = ep.get('energy', 0.5)
                    break
            
            if audio_energy_start > 0.6:
                hook_score += 0.15
                techniques.append('high_energy_start')
        
        speech_starts_within = 999.0
        if hook_words:
            first_speech = hook_words[0].get('start', clip_start) - clip_start
            speech_starts_within = first_speech
            if first_speech < 0.5:
                hook_score += 0.10
                techniques.append('immediate_speech')
            elif first_speech > 1.5:
                hook_score -= 0.15
        
        hook_score = max(0.0, min(1.0, hook_score))
        
        return HookAnalysisResult(
            hook_score=hook_score,
            first_words=first_words_text[:50],
            has_strong_opener=hook_score >= self.config.min_hook_score,
            audio_energy_start=audio_energy_start,
            speech_starts_within=speech_starts_within,
            hook_techniques=techniques
        )
    
    def _analyze_caption_quality(self,
                                  candidate: Dict[str, Any],
                                  clip_words: List[Dict[str, Any]],
                                  clip_start: float,
                                  clip_end: float) -> CaptionQualityResult:
        """
        Analyze caption quality including coverage and timing accuracy.
        """
        total_words = len(clip_words)
        
        words_with_timing = [w for w in clip_words 
                            if w.get('start') is not None and w.get('end') is not None]
        
        if total_words == 0:
            return CaptionQualityResult(
                word_coverage=1.0,
                median_drift_ms=0.0,
                max_drift_ms=0.0,
                missing_words=0,
                total_words=0,
                has_mid_word_cut_start=False,
                has_mid_word_cut_end=False,
                word_boundary_padding_start_ms=1000.0,
                word_boundary_padding_end_ms=1000.0
            )
        
        word_coverage = len(words_with_timing) / total_words if total_words > 0 else 1.0
        missing_words = total_words - len(words_with_timing)
        
        drifts = []
        for w in words_with_timing:
            duration = w.get('end', 0) - w.get('start', 0)
            expected_duration = len(w.get('word', '')) * 0.08
            drift = abs(duration - expected_duration) * 1000
            drifts.append(drift)
        
        median_drift = sorted(drifts)[len(drifts)//2] if drifts else 0.0
        max_drift = max(drifts) if drifts else 0.0
        
        has_mid_word_cut_start = False
        has_mid_word_cut_end = False
        padding_start_ms = 1000.0
        padding_end_ms = 1000.0
        
        mid_word_tolerance_sec = 0.2
        
        if clip_words:
            first_word = clip_words[0]
            first_word_start = first_word.get('start', clip_start)
            first_word_end = first_word.get('end', first_word_start + 0.5)
            padding_start_ms = (first_word_start - clip_start) * 1000
            
            if first_word_start < clip_start - mid_word_tolerance_sec:
                word_duration = first_word_end - first_word_start
                overlap = clip_start - first_word_start
                if overlap > word_duration * 0.5:
                    has_mid_word_cut_start = True
            
            last_word = clip_words[-1]
            last_word_start = last_word.get('start', clip_end - 0.5)
            last_word_end = last_word.get('end', clip_end)
            padding_end_ms = (clip_end - last_word_end) * 1000
            
            if last_word_end > clip_end + mid_word_tolerance_sec:
                word_duration = last_word_end - last_word_start
                overflow = last_word_end - clip_end
                if overflow > word_duration * 0.5:
                    has_mid_word_cut_end = True
        
        return CaptionQualityResult(
            word_coverage=word_coverage,
            median_drift_ms=median_drift,
            max_drift_ms=max_drift,
            missing_words=missing_words,
            total_words=total_words,
            has_mid_word_cut_start=has_mid_word_cut_start,
            has_mid_word_cut_end=has_mid_word_cut_end,
            word_boundary_padding_start_ms=padding_start_ms,
            word_boundary_padding_end_ms=padding_end_ms
        )
    
    def _calculate_speech_density(self, 
                                   clip_words: List[Dict[str, Any]], 
                                   duration: float) -> float:
        """Calculate what percentage of the clip has speech"""
        if not clip_words or duration <= 0:
            return 0.0
        
        speech_time = 0.0
        for w in clip_words:
            word_duration = w.get('end', 0) - w.get('start', 0)
            speech_time += max(0, word_duration)
        
        return min(1.0, speech_time / duration)
    
    def filter_candidates(self,
                          candidates: List[Dict[str, Any]],
                          words: List[Dict[str, Any]],
                          audio_analysis: Optional[Dict[str, Any]] = None,
                          max_to_return: int = 10) -> Tuple[List[Dict[str, Any]], List[QualityReport]]:
        """
        Filter candidates through quality gates, returning only passing clips.
        
        Args:
            candidates: List of clip candidates
            words: Word events from timeline
            audio_analysis: Optional audio analysis
            max_to_return: Maximum passing clips to return
        
        Returns:
            Tuple of (passing_candidates, all_reports)
        """
        reports = []
        passing = []
        
        for candidate in candidates:
            report = self.evaluate_candidate(candidate, words, audio_analysis)
            reports.append(report)
            
            if report.passed:
                candidate['quality_report'] = asdict(report)
                passing.append(candidate)
        
        passing.sort(key=lambda c: c.get('final_score', 0), reverse=True)
        
        passed_count = len(passing)
        failed_count = len(candidates) - passed_count
        
        logger.info(f"Quality gates: {passed_count} passed, {failed_count} rejected out of {len(candidates)}")
        
        failure_breakdown = {}
        for r in reports:
            if not r.passed:
                result_type = r.result.value
                failure_breakdown[result_type] = failure_breakdown.get(result_type, 0) + 1
        
        if failure_breakdown:
            logger.info(f"Failure breakdown: {failure_breakdown}")
        
        return passing[:max_to_return], reports


def adjust_clip_boundaries_for_words(clip_start: float, 
                                      clip_end: float,
                                      words: List[Dict[str, Any]],
                                      padding_ms: float = 100.0) -> Tuple[float, float]:
    """
    Adjust clip boundaries to avoid mid-word cuts.
    
    Args:
        clip_start: Original clip start time
        clip_end: Original clip end time
        words: Word events with timing
        padding_ms: Minimum padding at word boundaries
    
    Returns:
        Tuple of (adjusted_start, adjusted_end)
    """
    padding_sec = padding_ms / 1000.0
    
    clip_words = [w for w in words 
                  if w.get('end', 0) > clip_start and w.get('start', 0) < clip_end]
    
    if not clip_words:
        return clip_start, clip_end
    
    first_word = clip_words[0]
    first_word_start = first_word.get('start', clip_start)
    
    if clip_start > first_word_start:
        adjusted_start = max(0, first_word_start - padding_sec)
    else:
        adjusted_start = clip_start
    
    last_word = clip_words[-1]
    last_word_end = last_word.get('end', clip_end)
    
    if clip_end < last_word_end:
        adjusted_end = last_word_end + padding_sec
    else:
        adjusted_end = clip_end
    
    return adjusted_start, adjusted_end
