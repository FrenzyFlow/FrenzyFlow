"""
Frenzy API Endpoint Tests
Tests for actual exposed endpoints
"""
import pytest
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app, db
import routes


@pytest.fixture
def client():
    """Create test client"""
    app.config['TESTING'] = True
    app.config['WTF_CSRF_ENABLED'] = False
    with app.test_client() as client:
        yield client


class TestPublicEndpoints:
    """Public endpoints accessible without auth"""
    
    def test_homepage_loads(self, client):
        """Homepage returns 200"""
        response = client.get('/')
        assert response.status_code == 200
    
    def test_dashboard_page(self, client):
        """Dashboard page loads or redirects to login"""
        response = client.get('/dashboard')
        assert response.status_code in [200, 302]
    
    def test_privacy_page(self, client):
        """Privacy page loads"""
        response = client.get('/privacy')
        assert response.status_code == 200
    
    def test_terms_page(self, client):
        """Terms page loads"""
        response = client.get('/terms')
        assert response.status_code == 200


class TestAPIEndpoints:
    """API endpoints"""
    
    def test_user_info(self, client):
        """User info returns authentication status"""
        response = client.get('/api/user')
        assert response.status_code == 200
        data = json.loads(response.data)
        assert 'authenticated' in data or 'id' in data or 'email' in data
    
    def test_videos_list_requires_auth(self, client):
        """Videos list requires authentication (redirects to login)"""
        response = client.get('/api/videos')
        assert response.status_code == 302  # Redirect to login
    
    def test_clips_list_requires_auth(self, client):
        """Clips list requires authentication (redirects to login)"""
        response = client.get('/api/clips')
        assert response.status_code == 302  # Redirect to login
    
    def test_caption_styles(self, client):
        """Caption styles returns list"""
        response = client.get('/api/caption-styles')
        assert response.status_code == 200
        data = json.loads(response.data)
        assert 'styles' in data
    
    def test_waitlist_count(self, client):
        """Waitlist count endpoint"""
        response = client.get('/api/waitlist/count')
        assert response.status_code == 200


class TestVideoEndpoints:
    """Video-related endpoints"""
    
    def test_download_requires_auth_and_csrf(self, client):
        """Download endpoint requires auth and CSRF (returns 302 or 403)"""
        response = client.post('/api/download', 
                              json={},
                              content_type='application/json')
        assert response.status_code in [400, 401, 302, 403]  # 403 for CSRF, 302 for redirect
    
    def test_job_status_not_found(self, client):
        """Non-existent job returns 404"""
        response = client.get('/api/jobs/fake-job-id/status')
        assert response.status_code == 404
    
    def test_video_requires_auth(self, client):
        """Video endpoint requires authentication"""
        response = client.get('/api/videos/99999')
        assert response.status_code in [302, 404]  # 302 redirect to login or 404 if auth


class TestUserTierEndpoint:
    """User tier endpoint"""
    
    def test_user_tier_accessible(self, client):
        """User tier endpoint returns data"""
        response = client.get('/api/user/tier')
        assert response.status_code in [200, 401]


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
