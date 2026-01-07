"""
Virality Explainer - Explains why a clip has viral potential

Generates human-readable explanations of why a clip scored well or poorly
based on multiple signals from the perception layer and hook/punchline analysis.
"""

import logging
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class ViralityFactor:
    """A single factor contributing to virality"""
    name: str
    score: float
    weight: float
    impact: str
    explanation: str
    suggestions: List[str] = field(default_factory=list)


@dataclass
class ViralityExplanation:
    """Complete virality explanation for a clip"""
    overall_score: float
    grade: str
    headline: str
    factors: List[ViralityFactor]
    strengths: List[str]
    weaknesses: List[str]
    top_recommendations: List[str]
    platform_fit: Dict[str, float]


VIRAL_WEIGHTS = {
    'hook_strength': {'weight': 0.28, 'label': 'Hook Strength'},
    'payoff': {'weight': 0.18, 'label': 'Content Payoff'},
    'clarity': {'weight': 0.14, 'label': 'Speech Clarity'},
    'visual_change': {'weight': 0.14, 'label': 'Visual Dynamics'},
    'emotion': {'weight': 0.10, 'label': 'Emotional Energy'},
    'readability': {'weight': 0.08, 'label': 'Caption Readability'},
    'continuity': {'weight': 0.08, 'label': 'Visual Continuity'},
}

GRADE_THRESHOLDS = [
    (90, 'S', 'Viral Hit', 'This clip has exceptional viral potential across all dimensions'),
    (80, 'A', 'High Potential', 'Strong clip with excellent hook and payoff balance'),
    (70, 'B+', 'Good', 'Solid clip that should perform well with the right audience'),
    (60, 'B', 'Average', 'Decent clip with room for optimization'),
    (50, 'C+', 'Below Average', 'Some viral elements but needs improvement'),
    (40, 'C', 'Weak', 'Missing key viral elements'),
    (0, 'D', 'Poor', 'Significant work needed across multiple dimensions'),
]

HOOK_EXPLANATIONS = {
    'question': 'Opens with a question that hooks curiosity - proven to boost watch time',
    'bold_claim': 'Makes a bold claim that demands attention - creates "I need to know" tension',
    'story_opener': 'Starts a story loop - viewers want to hear how it ends',
    'controversy': 'Takes a stance that triggers engagement and comments',
    'direct_address': 'Speaks directly to viewer - creates personal connection',
    'number_hook': 'Promises specific value (X tips/reasons) - sets clear expectation',
    'emotion_hook': 'Opens with emotion - triggers empathy and relatability',
    'neutral': 'Generic opening without strong hook pattern',
}

PUNCHLINE_EXPLANATIONS = {
    'call_to_action': 'Ends with clear CTA - drives follows, shares, and saves',
    'payoff': 'Delivers on the hook promise - creates satisfaction',
    'twist': 'Ends with unexpected turn - makes clip memorable and shareable',
    'callback': 'References the opening - creates satisfying closure',
    'cliffhanger': 'Leaves wanting more - drives profile visits and follow',
    'wisdom': 'Ends with insight - makes viewers feel they learned something',
    'humor': 'Closes with humor - leaves positive impression',
    'neutral': 'Standard ending without strong impact pattern',
}

PLATFORM_PREFERENCES = {
    'tiktok': {
        'ideal_duration': (15, 30),
        'hook_priority': 0.35,
        'trend_importance': 0.25,
        'casual_tone': 0.2,
        'music_importance': 0.15,
    },
    'youtube_shorts': {
        'ideal_duration': (30, 60),
        'hook_priority': 0.30,
        'value_importance': 0.25,
        'production_quality': 0.2,
        'clarity_importance': 0.15,
    },
    'instagram_reels': {
        'ideal_duration': (15, 45),
        'hook_priority': 0.30,
        'visual_aesthetic': 0.25,
        'trend_importance': 0.2,
        'aspirational': 0.15,
    },
}


class ViralityExplainerService:
    """Generates explanations for clip virality scores"""
    
    def __init__(self, use_learned_weights: bool = True):
        self.weights = VIRAL_WEIGHTS
        self.use_learned_weights = use_learned_weights
        self._learned_ranker = None
    
    @property
    def learned_ranker(self):
        if self._learned_ranker is None and self.use_learned_weights:
            try:
                from pipeline_workers.learned_ranker import learned_ranker
                self._learned_ranker = learned_ranker
            except ImportError:
                self._learned_ranker = None
        return self._learned_ranker
        
    def explain_clip(
        self,
        clip_data: Dict[str, Any],
        hook_analysis: Optional[Dict[str, Any]] = None,
        perception_data: Optional[Dict[str, Any]] = None
    ) -> ViralityExplanation:
        """
        Generate a complete virality explanation for a clip.
        
        Args:
            clip_data: Clip model data including scores
            hook_analysis: Result from hook/punchline detector
            perception_data: Perception layer signals
            
        Returns:
            ViralityExplanation with detailed breakdown
        """
        factors = []
        
        hook_score = self._extract_score(clip_data, 'hook', hook_analysis)
        factors.append(self._explain_hook(hook_score, hook_analysis))
        
        payoff_score = self._extract_score(clip_data, 'value', hook_analysis)
        factors.append(self._explain_payoff(payoff_score, hook_analysis))
        
        clarity_score = self._extract_score(clip_data, 'flow', perception_data)
        factors.append(self._explain_clarity(clarity_score, perception_data))
        
        visual_score = self._extract_score(clip_data, 'visual_dynamics', perception_data)
        factors.append(self._explain_visual(visual_score, perception_data))
        
        emotion_score = self._extract_score(clip_data, 'visual_engagement', perception_data)
        factors.append(self._explain_emotion(emotion_score, perception_data))
        
        readability_score = self._calculate_readability(clip_data, perception_data)
        factors.append(self._explain_readability(readability_score))
        
        continuity_score = self._calculate_continuity(clip_data, perception_data)
        factors.append(self._explain_continuity(continuity_score))
        
        if self.learned_ranker:
            learned_score, breakdown = self.learned_ranker.score_clip({
                'hook_score': hook_score,
                'punchline_score': payoff_score,
                'clarity_score': clarity_score,
                'visual_score': visual_score,
                'emotion_score': emotion_score,
                'duration': clip_data.get('duration', 45)
            })
            overall_score = learned_score
        else:
            overall_score = sum(
                f.score * f.weight for f in factors
            ) * 100
        
        grade, grade_label, headline = self._get_grade(overall_score)
        
        strengths = [f.name for f in factors if f.impact == 'positive']
        weaknesses = [f.name for f in factors if f.impact == 'negative']
        
        all_suggestions = []
        for f in factors:
            if f.impact == 'negative' and f.suggestions:
                all_suggestions.extend(f.suggestions)
        
        platform_fit = self._calculate_platform_fit(clip_data, factors, perception_data)
        
        return ViralityExplanation(
            overall_score=overall_score,
            grade=grade,
            headline=headline,
            factors=factors,
            strengths=strengths[:5],
            weaknesses=weaknesses[:5],
            top_recommendations=all_suggestions[:5],
            platform_fit=platform_fit
        )
    
    def _extract_score(
        self,
        clip_data: Dict,
        key: str,
        secondary_data: Optional[Dict] = None
    ) -> float:
        """Extract a score from clip data or secondary source"""
        if key in clip_data and clip_data[key] is not None:
            return float(clip_data[key])
        
        if secondary_data:
            if key in secondary_data and secondary_data[key] is not None:
                return float(secondary_data[key])
            
            if 'hook' in secondary_data and key == 'hook':
                hook = secondary_data.get('hook', {})
                if isinstance(hook, dict):
                    return hook.get('score', 0.5)
            
            if 'punchline' in secondary_data and key == 'value':
                punch = secondary_data.get('punchline', {})
                if isinstance(punch, dict):
                    return punch.get('score', 0.5)
        
        return 0.5
    
    def _get_grade(self, score: float) -> tuple:
        """Get grade and headline for a score"""
        for threshold, grade, label, headline in GRADE_THRESHOLDS:
            if score >= threshold:
                return grade, label, headline
        return 'D', 'Poor', 'Needs significant improvement'
    
    def _explain_hook(
        self,
        score: float,
        hook_analysis: Optional[Dict] = None
    ) -> ViralityFactor:
        """Explain hook strength"""
        hook_type = 'neutral'
        techniques = []
        
        if hook_analysis and hook_analysis.get('hook'):
            hook = hook_analysis['hook']
            hook_type = hook.get('type', 'neutral')
            techniques = hook.get('techniques', [])
        
        if score >= 0.7:
            impact = 'positive'
            explanation = HOOK_EXPLANATIONS.get(hook_type, HOOK_EXPLANATIONS['neutral'])
            if techniques:
                explanation += f" Uses: {', '.join(techniques[:2])}"
        elif score >= 0.5:
            impact = 'neutral'
            explanation = 'Hook is adequate but could be stronger'
        else:
            impact = 'negative'
            explanation = 'Weak hook - most viewers will scroll past in first 2 seconds'
        
        suggestions = []
        if score < 0.7:
            suggestions = [
                'Start with a question or bold statement',
                'Cut the first 1-2 seconds if they\'re filler',
                'Add text overlay for silent viewers'
            ]
        
        return ViralityFactor(
            name='Hook Strength',
            score=score,
            weight=self.weights['hook_strength']['weight'],
            impact=impact,
            explanation=explanation,
            suggestions=suggestions
        )
    
    def _explain_payoff(
        self,
        score: float,
        hook_analysis: Optional[Dict] = None
    ) -> ViralityFactor:
        """Explain content payoff"""
        punch_type = 'neutral'
        
        if hook_analysis and hook_analysis.get('punchline'):
            punch = hook_analysis['punchline']
            punch_type = punch.get('type', 'neutral')
        
        if score >= 0.7:
            impact = 'positive'
            explanation = PUNCHLINE_EXPLANATIONS.get(punch_type, 'Delivers satisfying content')
        elif score >= 0.5:
            impact = 'neutral'
            explanation = 'Content delivers but ending could be more impactful'
        else:
            impact = 'negative'
            explanation = 'Weak payoff - viewers won\'t feel satisfied enough to engage'
        
        suggestions = []
        if score < 0.7:
            suggestions = [
                'End on a high note - twist, insight, or clear CTA',
                'Make sure the ending matches the hook promise',
                'Add a "save for later" moment'
            ]
        
        return ViralityFactor(
            name='Content Payoff',
            score=score,
            weight=self.weights['payoff']['weight'],
            impact=impact,
            explanation=explanation,
            suggestions=suggestions
        )
    
    def _explain_clarity(
        self,
        score: float,
        perception_data: Optional[Dict] = None
    ) -> ViralityFactor:
        """Explain speech clarity and flow"""
        if score >= 0.7:
            impact = 'positive'
            explanation = 'Clear speech with good pacing - easy to follow'
        elif score >= 0.5:
            impact = 'neutral'
            explanation = 'Speech is understandable but has some pacing issues'
        else:
            impact = 'negative'
            explanation = 'Speech clarity issues may cause viewers to disengage'
        
        suggestions = []
        if score < 0.7:
            suggestions = [
                'Remove filler words (um, uh, like)',
                'Trim pauses longer than 0.5 seconds',
                'Consider adding captions for clarity'
            ]
        
        return ViralityFactor(
            name='Speech Clarity',
            score=score,
            weight=self.weights['clarity']['weight'],
            impact=impact,
            explanation=explanation,
            suggestions=suggestions
        )
    
    def _explain_visual(
        self,
        score: float,
        perception_data: Optional[Dict] = None
    ) -> ViralityFactor:
        """Explain visual dynamics"""
        if score >= 0.7:
            impact = 'positive'
            explanation = 'Good visual variety keeps viewers engaged'
        elif score >= 0.5:
            impact = 'neutral'
            explanation = 'Visual pacing is adequate'
        else:
            impact = 'negative'
            explanation = 'Static visuals may bore viewers'
        
        suggestions = []
        if score < 0.7:
            suggestions = [
                'Add jump cuts or zoom changes',
                'Include B-roll or overlay graphics',
                'Use motion in the frame'
            ]
        
        return ViralityFactor(
            name='Visual Dynamics',
            score=score,
            weight=self.weights['visual_change']['weight'],
            impact=impact,
            explanation=explanation,
            suggestions=suggestions
        )
    
    def _explain_emotion(
        self,
        score: float,
        perception_data: Optional[Dict] = None
    ) -> ViralityFactor:
        """Explain emotional energy"""
        if score >= 0.7:
            impact = 'positive'
            explanation = 'High energy that triggers emotional response'
        elif score >= 0.5:
            impact = 'neutral'
            explanation = 'Moderate emotional impact'
        else:
            impact = 'negative'
            explanation = 'Low emotional energy - viewers won\'t feel compelled to engage'
        
        suggestions = []
        if score < 0.7:
            suggestions = [
                'Show authentic emotion or reaction',
                'Add music to enhance mood',
                'Include relatable moments'
            ]
        
        return ViralityFactor(
            name='Emotional Energy',
            score=score,
            weight=self.weights['emotion']['weight'],
            impact=impact,
            explanation=explanation,
            suggestions=suggestions
        )
    
    def _calculate_readability(
        self,
        clip_data: Dict,
        perception_data: Optional[Dict] = None
    ) -> float:
        """Calculate caption readability score"""
        duration = clip_data.get('duration', 30)
        transcript = clip_data.get('transcript_text', '')
        
        if not transcript:
            return 0.5
        
        word_count = len(transcript.split())
        words_per_second = word_count / max(duration, 1)
        
        if 2.0 <= words_per_second <= 3.5:
            return 0.9
        elif 1.5 <= words_per_second <= 4.5:
            return 0.7
        elif 1.0 <= words_per_second <= 5.0:
            return 0.5
        else:
            return 0.3
    
    def _explain_readability(self, score: float) -> ViralityFactor:
        """Explain subtitle readability"""
        if score >= 0.7:
            impact = 'positive'
            explanation = 'Good speech pacing for captions - 70%+ watch muted'
        elif score >= 0.5:
            impact = 'neutral'
            explanation = 'Caption pacing is acceptable'
        else:
            impact = 'negative'
            explanation = 'Speech too fast/slow for comfortable caption reading'
        
        suggestions = []
        if score < 0.7:
            suggestions = [
                'Aim for 2-3 words per second',
                'Use short, punchy sentences',
                'Add strategic pauses for emphasis'
            ]
        
        return ViralityFactor(
            name='Caption Readability',
            score=score,
            weight=self.weights['readability']['weight'],
            impact=impact,
            explanation=explanation,
            suggestions=suggestions
        )
    
    def _calculate_continuity(
        self,
        clip_data: Dict,
        perception_data: Optional[Dict] = None
    ) -> float:
        """Calculate visual continuity score"""
        return clip_data.get('visual_quality', 0.6) or 0.6
    
    def _explain_continuity(self, score: float) -> ViralityFactor:
        """Explain visual continuity"""
        if score >= 0.7:
            impact = 'positive'
            explanation = 'Smooth visual flow - no jarring transitions'
        elif score >= 0.5:
            impact = 'neutral'
            explanation = 'Visual continuity is acceptable'
        else:
            impact = 'negative'
            explanation = 'Choppy visuals may disorient viewers'
        
        suggestions = []
        if score < 0.7:
            suggestions = [
                'Ensure cuts are intentional and motivated',
                'Maintain consistent framing',
                'Use transitions between different scenes'
            ]
        
        return ViralityFactor(
            name='Visual Continuity',
            score=score,
            weight=self.weights['continuity']['weight'],
            impact=impact,
            explanation=explanation,
            suggestions=suggestions
        )
    
    def _calculate_platform_fit(
        self,
        clip_data: Dict,
        factors: List[ViralityFactor],
        perception_data: Optional[Dict] = None
    ) -> Dict[str, float]:
        """Calculate fit score for each platform"""
        duration = clip_data.get('duration', 30)
        
        scores = {}
        
        for platform, prefs in PLATFORM_PREFERENCES.items():
            base_score = 0.5
            
            min_dur, max_dur = prefs['ideal_duration']
            if min_dur <= duration <= max_dur:
                base_score += 0.2
            elif duration < min_dur * 0.5 or duration > max_dur * 1.5:
                base_score -= 0.2
            
            hook_factor = next((f for f in factors if f.name == 'Hook Strength'), None)
            if hook_factor:
                base_score += hook_factor.score * prefs['hook_priority']
            
            scores[platform] = min(max(base_score, 0.0), 1.0)
        
        return scores


def explain_clip_virality(
    clip_data: Dict[str, Any],
    hook_analysis: Optional[Dict[str, Any]] = None,
    perception_data: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Generate a virality explanation for a clip.
    
    Returns a dictionary suitable for API response.
    """
    explainer = ViralityExplainerService()
    result = explainer.explain_clip(clip_data, hook_analysis, perception_data)
    
    return {
        'overall_score': round(result.overall_score, 1),
        'grade': result.grade,
        'headline': result.headline,
        'factors': [
            {
                'name': f.name,
                'score': round(f.score * 100, 1),
                'weight': f.weight,
                'impact': f.impact,
                'explanation': f.explanation,
                'suggestions': f.suggestions
            }
            for f in result.factors
        ],
        'strengths': result.strengths,
        'weaknesses': result.weaknesses,
        'top_recommendations': result.top_recommendations,
        'platform_fit': {k: round(v * 100, 1) for k, v in result.platform_fit.items()}
    }
