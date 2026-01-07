"""
Hook and Punchline Detection for Clip Analysis

Identifies strong opening hooks and closing punchlines in clip transcripts
to improve viral potential scoring and provide actionable feedback.
"""

import re
import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple

logger = logging.getLogger(__name__)


@dataclass
class HookAnalysis:
    """Result of hook detection analysis"""
    hook_text: str
    hook_score: float
    hook_type: str
    hook_techniques: List[str]
    suggestions: List[str]


@dataclass  
class PunchlineAnalysis:
    """Result of punchline detection analysis"""
    punchline_text: str
    punchline_score: float
    punchline_type: str
    punchline_techniques: List[str]
    suggestions: List[str]


@dataclass
class HookPunchlineResult:
    """Combined hook and punchline analysis"""
    hook: Optional[HookAnalysis]
    punchline: Optional[PunchlineAnalysis]
    overall_score: float
    balance_score: float
    recommendations: List[str]


HOOK_PATTERNS = {
    'question': {
        'patterns': [
            r'^(did you know|have you ever|what if|why do|how does|can you|do you|are you|is it|what\'s)',
            r'^(who|what|where|when|why|how)\b.*\?',
            r'ever wonder(ed)?',
        ],
        'weight': 0.9,
        'description': 'Question hook - engages curiosity'
    },
    'bold_claim': {
        'patterns': [
            r'^(the (biggest|best|worst|craziest|most|only|first|last))',
            r'^(this is (the|why|how))',
            r'^(i\'m going to (show|tell|teach|reveal))',
            r'^(nobody|everyone|no one) (knows|realizes|understands)',
            r'(secret|trick|hack|tip) (that|to)',
        ],
        'weight': 0.85,
        'description': 'Bold claim - creates intrigue'
    },
    'story_opener': {
        'patterns': [
            r'^(so|okay so|alright so)',
            r'^(this one time|one day|last (week|month|year))',
            r'^(i (just|recently|finally))',
            r'^(you won\'t believe)',
            r'^(let me tell you)',
        ],
        'weight': 0.75,
        'description': 'Story opener - builds narrative'
    },
    'controversy': {
        'patterns': [
            r'(unpopular opinion|hot take|controversial)',
            r'^(i don\'t care what)',
            r'^(stop|don\'t|never)',
            r'(wrong|mistake|lie)',
        ],
        'weight': 0.8,
        'description': 'Controversy - triggers engagement'
    },
    'direct_address': {
        'patterns': [
            r'^(you need to|you have to|you should)',
            r'^(if you\'re|if you want|if you\'ve)',
            r'^(here\'s (what|how|why))',
            r'^(listen|look|watch)',
        ],
        'weight': 0.7,
        'description': 'Direct address - creates connection'
    },
    'number_hook': {
        'patterns': [
            r'^(\d+|three|five|seven|ten) (ways|tips|things|reasons|secrets|steps|mistakes)',
            r'^(number \d+|#\d+)',
            r'(top|best|worst) \d+',
        ],
        'weight': 0.75,
        'description': 'Number hook - promises structure'
    },
    'emotion_hook': {
        'patterns': [
            r'^(i\'m (so|really|honestly) (tired|frustrated|excited|shocked))',
            r'^(this (made me|got me))',
            r'(blew my mind|changed my life|can\'t believe)',
        ],
        'weight': 0.7,
        'description': 'Emotion hook - triggers empathy'
    }
}

PUNCHLINE_PATTERNS = {
    'call_to_action': {
        'patterns': [
            r'(follow|subscribe|like|share|comment|save|bookmark)',
            r'(check (out|the link)|link in bio)',
            r'(let me know|tell me|drop a comment)',
            r'(hit that|smash that|tap)',
        ],
        'weight': 0.6,
        'description': 'Call to action - drives engagement'
    },
    'payoff': {
        'patterns': [
            r'(that\'s (why|how|what))',
            r'(so (that\'s|there you|now you))',
            r'(and that\'s)',
            r'(bottom line|moral of)',
        ],
        'weight': 0.85,
        'description': 'Payoff - delivers on promise'
    },
    'twist': {
        'patterns': [
            r'(plot twist|but here\'s the thing|but wait)',
            r'(turns out|actually|surprisingly)',
            r'(the crazy (thing|part) is)',
        ],
        'weight': 0.9,
        'description': 'Twist - memorable ending'
    },
    'callback': {
        'patterns': [
            r'(remember (when|what|how))',
            r'(that\'s why i said)',
            r'(like i mentioned)',
        ],
        'weight': 0.75,
        'description': 'Callback - creates satisfaction'
    },
    'cliffhanger': {
        'patterns': [
            r'(but that\'s (not|just))',
            r'(stay tuned|part \d+|more on)',
            r'(wait (for|till|until))',
            r'(to be continued)',
        ],
        'weight': 0.7,
        'description': 'Cliffhanger - builds anticipation'
    },
    'wisdom': {
        'patterns': [
            r'(life lesson|remember|never forget)',
            r'(take it from me|trust me on)',
            r'(if there\'s one thing)',
        ],
        'weight': 0.75,
        'description': 'Wisdom - leaves lasting impression'
    },
    'humor': {
        'patterns': [
            r'(just kidding|i\'m joking)',
            r'(anyway|but seriously)',
            r'(don\'t @ me|fight me)',
        ],
        'weight': 0.65,
        'description': 'Humor - ends on high note'
    }
}

HOOK_SIGNALS = [
    ('exclamation', r'!', 0.1),
    ('ellipsis', r'\.\.\.', 0.15),
    ('caps_word', r'\b[A-Z]{2,}\b', 0.1),
    ('emoji_text', r':\)|:\(|:D|<3', 0.05),
    ('short_sentence', lambda t: len(t.split()) <= 10, 0.1),
]

PUNCHLINE_SIGNALS = [
    ('exclamation', r'!', 0.1),
    ('period_ending', r'\.$', 0.05),
    ('definitive_tone', r'\b(definitely|absolutely|100%|always|never)\b', 0.1),
    ('short_conclusive', lambda t: len(t.split()) <= 15, 0.05),
]


class HookPunchlineDetector:
    """Detects hooks and punchlines in clip transcripts"""
    
    def __init__(self):
        self.hook_patterns = HOOK_PATTERNS
        self.punchline_patterns = PUNCHLINE_PATTERNS
        
    def analyze_transcript(self, transcript: str, duration: float = 0) -> HookPunchlineResult:
        """
        Analyze a transcript for hook and punchline quality.
        
        Args:
            transcript: Full transcript text
            duration: Clip duration in seconds (for pacing analysis)
            
        Returns:
            HookPunchlineResult with analysis details
        """
        if not transcript or not transcript.strip():
            return HookPunchlineResult(
                hook=None,
                punchline=None,
                overall_score=0.0,
                balance_score=0.0,
                recommendations=['No transcript available for analysis']
            )
        
        sentences = self._split_sentences(transcript)
        if not sentences:
            return HookPunchlineResult(
                hook=None,
                punchline=None,
                overall_score=0.0,
                balance_score=0.0,
                recommendations=['Could not parse transcript sentences']
            )
        
        hook_text = sentences[0] if sentences else ''
        opening_context = ' '.join(sentences[:min(3, len(sentences))])
        
        punchline_text = sentences[-1] if sentences else ''
        closing_context = ' '.join(sentences[-min(3, len(sentences)):])
        
        hook_analysis = self._analyze_hook(hook_text, opening_context)
        punchline_analysis = self._analyze_punchline(punchline_text, closing_context)
        
        hook_score = hook_analysis.hook_score if hook_analysis else 0.0
        punchline_score = punchline_analysis.punchline_score if punchline_analysis else 0.0
        
        overall_score = (hook_score * 0.55 + punchline_score * 0.45)
        
        if hook_score > 0 and punchline_score > 0:
            balance_score = 1.0 - abs(hook_score - punchline_score)
        else:
            balance_score = 0.0
        
        recommendations = self._generate_recommendations(
            hook_analysis, punchline_analysis, duration
        )
        
        return HookPunchlineResult(
            hook=hook_analysis,
            punchline=punchline_analysis,
            overall_score=overall_score,
            balance_score=balance_score,
            recommendations=recommendations
        )
    
    def _split_sentences(self, text: str) -> List[str]:
        """Split text into sentences"""
        text = text.strip()
        sentences = re.split(r'(?<=[.!?])\s+', text)
        sentences = [s.strip() for s in sentences if s.strip()]
        return sentences
    
    def _analyze_hook(self, hook_text: str, context: str) -> Optional[HookAnalysis]:
        """Analyze the opening hook"""
        if not hook_text:
            return None
            
        hook_lower = hook_text.lower().strip()
        context_lower = context.lower()
        
        matched_types = []
        techniques = []
        total_weight = 0.0
        
        for hook_type, config in self.hook_patterns.items():
            for pattern in config['patterns']:
                if re.search(pattern, hook_lower, re.IGNORECASE):
                    if hook_type not in matched_types:
                        matched_types.append(hook_type)
                        techniques.append(config['description'])
                        total_weight += config['weight']
                    break
        
        signal_boost = 0.0
        for signal_name, signal, boost in HOOK_SIGNALS:
            if callable(signal):
                if signal(hook_text):
                    signal_boost += boost
            elif re.search(signal, hook_text):
                signal_boost += boost
        
        base_score = min(total_weight, 1.0) if matched_types else 0.3
        final_score = min(base_score + signal_boost, 1.0)
        
        primary_type = matched_types[0] if matched_types else 'neutral'
        
        suggestions = []
        if final_score < 0.6:
            suggestions.extend(self._get_hook_suggestions(hook_text, matched_types))
        
        return HookAnalysis(
            hook_text=hook_text,
            hook_score=final_score,
            hook_type=primary_type,
            hook_techniques=techniques,
            suggestions=suggestions
        )
    
    def _analyze_punchline(self, punchline_text: str, context: str) -> Optional[PunchlineAnalysis]:
        """Analyze the closing punchline"""
        if not punchline_text:
            return None
            
        punchline_lower = punchline_text.lower().strip()
        context_lower = context.lower()
        
        matched_types = []
        techniques = []
        total_weight = 0.0
        
        for punch_type, config in self.punchline_patterns.items():
            for pattern in config['patterns']:
                if re.search(pattern, punchline_lower, re.IGNORECASE):
                    if punch_type not in matched_types:
                        matched_types.append(punch_type)
                        techniques.append(config['description'])
                        total_weight += config['weight']
                    break
        
        signal_boost = 0.0
        for signal_name, signal, boost in PUNCHLINE_SIGNALS:
            if callable(signal):
                if signal(punchline_text):
                    signal_boost += boost
            elif re.search(signal, punchline_text):
                signal_boost += boost
        
        base_score = min(total_weight, 1.0) if matched_types else 0.25
        final_score = min(base_score + signal_boost, 1.0)
        
        primary_type = matched_types[0] if matched_types else 'neutral'
        
        suggestions = []
        if final_score < 0.6:
            suggestions.extend(self._get_punchline_suggestions(punchline_text, matched_types))
        
        return PunchlineAnalysis(
            punchline_text=punchline_text,
            punchline_score=final_score,
            punchline_type=primary_type,
            punchline_techniques=techniques,
            suggestions=suggestions
        )
    
    def _get_hook_suggestions(self, hook_text: str, current_types: List[str]) -> List[str]:
        """Generate suggestions to improve hook"""
        suggestions = []
        
        if 'question' not in current_types:
            suggestions.append('Consider opening with a question to engage curiosity')
        
        if 'bold_claim' not in current_types and 'controversy' not in current_types:
            suggestions.append('Try a bold statement or surprising fact to grab attention')
        
        if len(hook_text.split()) > 15:
            suggestions.append('Shorten your hook - aim for under 10 words')
        
        if not any(c in hook_text for c in '!?'):
            suggestions.append('Add emphasis with punctuation (! or ?)')
        
        return suggestions[:3]
    
    def _get_punchline_suggestions(self, punchline_text: str, current_types: List[str]) -> List[str]:
        """Generate suggestions to improve punchline"""
        suggestions = []
        
        if 'payoff' not in current_types and 'twist' not in current_types:
            suggestions.append('Add a clear payoff or twist at the end')
        
        if 'call_to_action' not in current_types:
            suggestions.append('Consider adding a call-to-action (follow, comment, share)')
        
        if len(punchline_text.split()) > 20:
            suggestions.append('Keep your closing concise and punchy')
        
        return suggestions[:3]
    
    def _generate_recommendations(
        self,
        hook: Optional[HookAnalysis],
        punchline: Optional[PunchlineAnalysis],
        duration: float
    ) -> List[str]:
        """Generate overall recommendations"""
        recommendations = []
        
        hook_score = hook.hook_score if hook else 0
        punch_score = punchline.punchline_score if punchline else 0
        
        if hook_score < 0.5:
            recommendations.append('Weak hook - consider trimming the beginning to start with a stronger moment')
        elif hook_score >= 0.8:
            recommendations.append('Strong hook detected - great opening!')
        
        if punch_score < 0.5:
            recommendations.append('Weak ending - find a more conclusive or impactful moment to end on')
        elif punch_score >= 0.8:
            recommendations.append('Strong punchline - memorable ending!')
        
        if hook_score >= 0.7 and punch_score >= 0.7:
            recommendations.append('Excellent hook-punchline balance - high viral potential')
        elif hook_score >= 0.7 and punch_score < 0.5:
            recommendations.append('Strong start but weak finish - consider extending to a better endpoint')
        elif hook_score < 0.5 and punch_score >= 0.7:
            recommendations.append('Weak start but strong finish - consider starting later in the content')
        
        if duration > 0 and duration < 15:
            recommendations.append('Short format - every word counts. Maximize hook impact.')
        elif duration > 60:
            recommendations.append('Longer format - ensure middle content justifies the hook promise')
        
        return recommendations


def analyze_clip_hook_punchline(transcript: str, duration: float = 0) -> Dict[str, Any]:
    """
    Convenience function to analyze a clip's hook and punchline.
    
    Returns a dictionary with hook/punchline analysis suitable for API response.
    """
    detector = HookPunchlineDetector()
    result = detector.analyze_transcript(transcript, duration)
    
    return {
        'overall_score': result.overall_score,
        'balance_score': result.balance_score,
        'hook': {
            'text': result.hook.hook_text if result.hook else None,
            'score': result.hook.hook_score if result.hook else 0,
            'type': result.hook.hook_type if result.hook else None,
            'techniques': result.hook.hook_techniques if result.hook else [],
            'suggestions': result.hook.suggestions if result.hook else []
        } if result.hook else None,
        'punchline': {
            'text': result.punchline.punchline_text if result.punchline else None,
            'score': result.punchline.punchline_score if result.punchline else 0,
            'type': result.punchline.punchline_type if result.punchline else None,
            'techniques': result.punchline.punchline_techniques if result.punchline else [],
            'suggestions': result.punchline.suggestions if result.punchline else []
        } if result.punchline else None,
        'recommendations': result.recommendations
    }
