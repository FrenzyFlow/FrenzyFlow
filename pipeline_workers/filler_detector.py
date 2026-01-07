"""
Filler Word and Silence Detection Module
Identifies filler words (um, uh, like, you know) and awkward pauses for removal
"""

import re
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, asdict
import json


@dataclass
class FillerWord:
    word: str
    start_time: float
    end_time: float
    confidence: float
    filler_type: str


@dataclass
class SilenceGap:
    start_time: float
    end_time: float
    duration: float
    is_natural: bool


@dataclass
class FillerAnalysis:
    total_fillers: int
    total_silence_gaps: int
    filler_density: float
    fillers: List[Dict]
    silence_gaps: List[Dict]
    removable_time: float
    clean_transcript: str


FILLER_PATTERNS = {
    'hesitation': [
        r'\buh+\b', r'\bum+\b', r'\ber+\b', r'\bahh*\b', r'\behh*\b',
        r'\bhmm+\b', r'\bmm+\b'
    ],
    'verbal_crutch': [
        r'\blike\b(?=\s*,|\s+you|\s+I|\s+we|\s+they|\s+he|\s+she|\s+it)',
        r'\byou know\b', r'\bI mean\b', r'\bkind of\b', r'\bsort of\b',
        r'\bbasically\b', r'\bactually\b', r'\bliterally\b',
        r'\bhonestly\b', r'\bobviously\b'
    ],
    'repetition': [
        r'\b(\w+)\s+\1\b'
    ],
    'false_start': [
        r'\bI\s+I\b', r'\bwe\s+we\b', r'\bthe\s+the\b',
        r'\band\s+and\b', r'\bbut\s+but\b'
    ]
}

NATURAL_PAUSE_CONTEXTS = [
    r'\.\s*$',
    r'\?\s*$', 
    r'!\s*$',
    r',\s*$'
]


class FillerDetector:
    def __init__(self, min_silence_duration: float = 0.5, max_natural_pause: float = 1.0):
        self.min_silence_duration = min_silence_duration
        self.max_natural_pause = max_natural_pause
        self._compile_patterns()
    
    def _compile_patterns(self):
        self.compiled_patterns = {}
        for filler_type, patterns in FILLER_PATTERNS.items():
            self.compiled_patterns[filler_type] = [
                re.compile(p, re.IGNORECASE) for p in patterns
            ]
    
    def analyze_transcript(self, words: List[Dict], full_transcript: str = "") -> FillerAnalysis:
        fillers = []
        silence_gaps = []
        
        for i, word_data in enumerate(words):
            word = word_data.get('word', '').strip()
            start = word_data.get('start', 0)
            end = word_data.get('end', 0)
            
            filler_type = self._detect_filler_type(word, words, i)
            if filler_type:
                fillers.append({
                    'word': word,
                    'start_time': start,
                    'end_time': end,
                    'confidence': 0.8 if filler_type == 'hesitation' else 0.6,
                    'filler_type': filler_type
                })
            
            if i > 0:
                prev_end = words[i-1].get('end', 0)
                gap = start - prev_end
                
                if gap >= self.min_silence_duration:
                    is_natural = self._is_natural_pause(words, i, gap)
                    silence_gaps.append({
                        'start_time': prev_end,
                        'end_time': start,
                        'duration': gap,
                        'is_natural': is_natural
                    })
        
        total_duration = words[-1].get('end', 0) - words[0].get('start', 0) if words else 1
        filler_density = len(fillers) / (total_duration / 60) if total_duration > 0 else 0
        
        removable_time = sum(f['end_time'] - f['start_time'] for f in fillers)
        removable_time += sum(g['duration'] - 0.3 for g in silence_gaps 
                              if not g['is_natural'] and g['duration'] > 0.3)
        
        clean_transcript = self._generate_clean_transcript(words, fillers)
        
        return FillerAnalysis(
            total_fillers=len(fillers),
            total_silence_gaps=len(silence_gaps),
            filler_density=filler_density,
            fillers=fillers,
            silence_gaps=silence_gaps,
            removable_time=removable_time,
            clean_transcript=clean_transcript
        )
    
    def _detect_filler_type(self, word: str, words: List[Dict], index: int) -> Optional[str]:
        word_lower = word.lower().strip('.,!?')
        
        for filler_type, patterns in self.compiled_patterns.items():
            for pattern in patterns:
                if pattern.search(word_lower):
                    if filler_type == 'verbal_crutch':
                        if self._is_meaningful_usage(word_lower, words, index):
                            continue
                    return filler_type
        
        return None
    
    def _is_meaningful_usage(self, word: str, words: List[Dict], index: int) -> bool:
        if word == 'like':
            if index > 0:
                prev_word = words[index-1].get('word', '').lower()
                if prev_word in ['look', 'looks', 'looked', 'looking', 'feel', 'feels', 'felt']:
                    return True
            if index < len(words) - 1:
                next_word = words[index+1].get('word', '').lower()
                if next_word in ['this', 'that', 'a', 'an', 'the']:
                    return True
        
        return False
    
    def _is_natural_pause(self, words: List[Dict], current_index: int, gap_duration: float) -> bool:
        if gap_duration > self.max_natural_pause:
            return False
        
        if current_index > 0:
            prev_word = words[current_index - 1].get('word', '')
            for pattern in NATURAL_PAUSE_CONTEXTS:
                if re.search(pattern, prev_word):
                    return True
        
        return False
    
    def _generate_clean_transcript(self, words: List[Dict], fillers: List[Dict]) -> str:
        filler_positions = set()
        for f in fillers:
            for i, w in enumerate(words):
                if abs(w.get('start', 0) - f['start_time']) < 0.01:
                    filler_positions.add(i)
        
        clean_words = [w.get('word', '') for i, w in enumerate(words) if i not in filler_positions]
        return ' '.join(clean_words)
    
    def get_trim_segments(self, analysis: FillerAnalysis) -> List[Dict]:
        segments_to_remove = []
        
        for filler in analysis.fillers:
            segments_to_remove.append({
                'start': filler['start_time'],
                'end': filler['end_time'],
                'type': 'filler',
                'reason': f"Filler word: {filler['word']}"
            })
        
        for gap in analysis.silence_gaps:
            if not gap['is_natural'] and gap['duration'] > self.min_silence_duration:
                trim_amount = gap['duration'] - 0.2
                if trim_amount > 0.1:
                    segments_to_remove.append({
                        'start': gap['start_time'] + 0.1,
                        'end': gap['end_time'] - 0.1,
                        'type': 'silence',
                        'reason': f"Awkward pause ({gap['duration']:.1f}s)"
                    })
        
        segments_to_remove.sort(key=lambda x: x['start'])
        return segments_to_remove
    
    def to_dict(self, analysis: FillerAnalysis) -> Dict:
        return asdict(analysis)
    
    def to_json(self, analysis: FillerAnalysis) -> str:
        return json.dumps(self.to_dict(analysis), indent=2)
