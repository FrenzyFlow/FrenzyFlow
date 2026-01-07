"""
Frenzy Service Tests
Tests for core business logic services
"""
import pytest
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestTierService:
    """Tier and credit service tests"""
    
    def test_credit_calculation_basic(self):
        """Test basic credit calculation"""
        from tier_service import calculate_clip_credit_cost
        
        cost = calculate_clip_credit_cost(video_duration_minutes=5)
        assert cost == 5
    
    def test_credit_calculation_minimum(self):
        """Minimum 1 credit per job"""
        from tier_service import calculate_clip_credit_cost
        
        cost = calculate_clip_credit_cost(video_duration_minutes=0.1)
        assert cost >= 1
    
    def test_credit_calculation_with_voiceover(self):
        """Voiceover adds credits per clip"""
        from tier_service import calculate_clip_credit_cost
        
        base_cost = calculate_clip_credit_cost(video_duration_minutes=5, num_clips=3)
        voiceover_cost = calculate_clip_credit_cost(video_duration_minutes=5, num_clips=3, has_voiceover=True)
        
        assert voiceover_cost > base_cost
    
    def test_estimate_credit_cost(self):
        """Test credit estimation function"""
        from tier_service import estimate_credit_cost
        
        cost = estimate_credit_cost(video_duration_seconds=300, num_clips=3)
        assert cost >= 5
    
    def test_tier_limits(self):
        """Test tier limit retrieval"""
        from tier_service import get_tier_limits
        
        free_limits = get_tier_limits('free')
        assert 'credits_limit' in free_limits
        assert free_limits['credits_limit'] == 60
        
        pro_limits = get_tier_limits('pro')
        assert pro_limits['credits_limit'] == 500


class TestCaptionStyles:
    """Caption style service tests"""
    
    def test_caption_styles_exist(self):
        """Caption styles are available via API"""
        from app import app
        import routes
        
        with app.test_client() as client:
            response = client.get('/api/caption-styles')
            assert response.status_code == 200


class TestFeatureFlags:
    """Feature flag tests"""
    
    def test_feature_flags_exist(self):
        """Feature flags module loads"""
        from feature_flags import feature_flags
        
        assert feature_flags is not None


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
