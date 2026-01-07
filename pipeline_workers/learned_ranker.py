"""
Learned Clip Ranker - Uses ClipFeedback data to train and apply ranking model

This module learns from user feedback to improve clip scoring over time.
Uses a simple weighted scoring model that can be trained on ClipFeedback data.
"""

import logging
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass
import json

logger = logging.getLogger(__name__)


@dataclass
class RankingFeatures:
    """Features extracted for ranking"""
    hook_score: float = 0.0
    punchline_score: float = 0.0
    clarity_score: float = 0.0
    visual_change_score: float = 0.0
    emotion_score: float = 0.0
    duration: float = 0.0
    word_count: int = 0
    scene_count: int = 0
    energy_variance: float = 0.0
    silence_ratio: float = 0.0
    

@dataclass
class LearnedWeights:
    """Learned weights from feedback data"""
    hook_weight: float = 0.28
    punchline_weight: float = 0.18
    clarity_weight: float = 0.14
    visual_weight: float = 0.14
    emotion_weight: float = 0.10
    duration_penalty: float = 0.05
    engagement_boost: float = 0.0
    
    updated_at: str = None
    sample_count: int = 0
    

DEFAULT_WEIGHTS = LearnedWeights()


class LearnedRanker:
    """Ranking model that learns from user feedback"""
    
    def __init__(self):
        self.weights = DEFAULT_WEIGHTS
        self._loaded = False
    
    def load_weights(self) -> LearnedWeights:
        """Load trained weights from database"""
        if self._loaded:
            return self.weights
        
        try:
            from models import db
            from sqlalchemy import text
            
            result = db.session.execute(
                text("SELECT weights FROM ranking_weights ORDER BY updated_at DESC LIMIT 1")
            ).fetchone()
            
            if result and result[0]:
                weights_data = json.loads(result[0]) if isinstance(result[0], str) else result[0]
                self.weights = LearnedWeights(
                    hook_weight=weights_data.get('hook_weight', 0.28),
                    punchline_weight=weights_data.get('punchline_weight', 0.18),
                    clarity_weight=weights_data.get('clarity_weight', 0.14),
                    visual_weight=weights_data.get('visual_weight', 0.14),
                    emotion_weight=weights_data.get('emotion_weight', 0.10),
                    duration_penalty=weights_data.get('duration_penalty', 0.05),
                    engagement_boost=weights_data.get('engagement_boost', 0.0),
                    sample_count=weights_data.get('sample_count', 0)
                )
                logger.info(f"Loaded trained weights from {self.weights.sample_count} samples")
        except Exception as e:
            logger.debug(f"Using default weights (no trained weights found): {e}")
            self.weights = DEFAULT_WEIGHTS
        
        self._loaded = True
        return self.weights
    
    def score_clip(self, features: Dict[str, Any]) -> Tuple[float, Dict[str, float]]:
        """Score a clip using learned weights
        
        Returns:
            Tuple of (overall_score, breakdown_dict)
        """
        self.load_weights()
        w = self.weights
        
        hook = features.get('hook_score', 0) or features.get('hook_strength', 0) or 0
        punchline = features.get('punchline_score', 0) or features.get('payoff_score', 0) or 0
        clarity = features.get('clarity_score', 0) or features.get('speech_clarity', 0) or 0
        visual = features.get('visual_score', 0) or features.get('visual_change', 0) or 0
        emotion = features.get('emotion_score', 0) or features.get('energy', 0) or 0
        
        duration = features.get('duration', 45)
        ideal_min, ideal_max = 15, 60
        if duration < ideal_min:
            duration_score = 0.7
        elif duration > ideal_max:
            duration_score = max(0.5, 1 - (duration - ideal_max) / 60 * w.duration_penalty)
        else:
            duration_score = 1.0
        
        breakdown = {
            'hook': hook * w.hook_weight,
            'punchline': punchline * w.punchline_weight,
            'clarity': clarity * w.clarity_weight,
            'visual': visual * w.visual_weight,
            'emotion': emotion * w.emotion_weight,
            'duration_factor': duration_score
        }
        
        raw_score = (
            breakdown['hook'] +
            breakdown['punchline'] +
            breakdown['clarity'] +
            breakdown['visual'] +
            breakdown['emotion']
        ) * 100
        
        final_score = raw_score * duration_score
        final_score = min(100, max(0, final_score))
        
        if w.engagement_boost > 0:
            final_score = final_score * (1 + w.engagement_boost)
        
        return final_score, breakdown
    
    def train_from_feedback(self) -> Dict[str, Any]:
        """Train weights from ClipFeedback data
        
        Uses simple gradient-based adjustment based on rating correlations.
        """
        try:
            from models import db, ClipFeedback, Clip
            from sqlalchemy import func
            
            feedbacks = db.session.query(ClipFeedback).filter(
                ClipFeedback.rating.isnot(None)
            ).all()
            
            if len(feedbacks) < 10:
                return {
                    'success': False,
                    'message': f'Need at least 10 feedback samples, have {len(feedbacks)}',
                    'sample_count': len(feedbacks)
                }
            
            hook_ratings = []
            punchline_ratings = []
            flow_ratings = []
            visual_ratings = []
            overall_ratings = []
            
            for fb in feedbacks:
                overall = fb.rating / 5.0
                overall_ratings.append(overall)
                
                if fb.hook_rating:
                    hook_ratings.append((fb.hook_rating / 5.0, overall))
                if fb.punchline_rating:
                    punchline_ratings.append((fb.punchline_rating / 5.0, overall))
                if fb.flow_rating:
                    flow_ratings.append((fb.flow_rating / 5.0, overall))
                if fb.visual_rating:
                    visual_ratings.append((fb.visual_rating / 5.0, overall))
            
            def calc_correlation_weight(pairs, default_weight):
                if len(pairs) < 5:
                    return default_weight
                
                sum_product = sum(a * b for a, b in pairs)
                sum_a = sum(a for a, _ in pairs)
                sum_b = sum(b for _, b in pairs)
                n = len(pairs)
                
                correlation = (n * sum_product - sum_a * sum_b) / (n * n)
                
                adjusted = default_weight * (1 + correlation * 0.5)
                return max(0.05, min(0.5, adjusted))
            
            new_hook = calc_correlation_weight(hook_ratings, 0.28)
            new_punchline = calc_correlation_weight(punchline_ratings, 0.18)
            new_clarity = calc_correlation_weight(flow_ratings, 0.14)
            new_visual = calc_correlation_weight(visual_ratings, 0.14)
            
            total = new_hook + new_punchline + new_clarity + new_visual + 0.10
            new_hook /= total
            new_punchline /= total
            new_clarity /= total
            new_visual /= total
            new_emotion = 0.10 / total
            
            would_post_rate = sum(1 for fb in feedbacks if fb.would_post) / len(feedbacks)
            engagement_boost = max(0, (would_post_rate - 0.5) * 0.1)
            
            from datetime import datetime
            weights_data = {
                'hook_weight': round(new_hook, 4),
                'punchline_weight': round(new_punchline, 4),
                'clarity_weight': round(new_clarity, 4),
                'visual_weight': round(new_visual, 4),
                'emotion_weight': round(new_emotion, 4),
                'duration_penalty': 0.05,
                'engagement_boost': round(engagement_boost, 4),
                'sample_count': len(feedbacks),
                'trained_at': datetime.utcnow().isoformat()
            }
            
            try:
                from sqlalchemy import text
                db.session.execute(
                    text("""
                        INSERT INTO ranking_weights (weights, updated_at)
                        VALUES (:weights, NOW())
                    """),
                    {'weights': json.dumps(weights_data)}
                )
                db.session.commit()
            except Exception as e:
                logger.warning(f"Could not save weights to DB: {e}")
            
            self.weights = LearnedWeights(**{k: v for k, v in weights_data.items() 
                                            if k in LearnedWeights.__dataclass_fields__})
            self._loaded = True
            
            logger.info(f"Trained ranking model from {len(feedbacks)} feedback samples")
            
            return {
                'success': True,
                'sample_count': len(feedbacks),
                'new_weights': weights_data,
                'would_post_rate': round(would_post_rate, 2)
            }
            
        except Exception as e:
            logger.error(f"Training failed: {e}")
            return {
                'success': False,
                'error': str(e)
            }
    
    def rank_clips(self, clips: List[Dict]) -> List[Dict]:
        """Rank a list of clips using learned weights
        
        Args:
            clips: List of clip dicts with feature scores
            
        Returns:
            Same clips sorted by learned score with 'learned_score' added
        """
        scored_clips = []
        
        for clip in clips:
            score, breakdown = self.score_clip(clip)
            clip_copy = clip.copy()
            clip_copy['learned_score'] = score
            clip_copy['score_breakdown'] = breakdown
            scored_clips.append(clip_copy)
        
        scored_clips.sort(key=lambda x: x.get('learned_score', 0), reverse=True)
        
        return scored_clips


learned_ranker = LearnedRanker()
