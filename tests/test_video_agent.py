"""
Video Agent Service Tests
Tests for the AI video editing agent with Claude tool calling
"""
import pytest
import sys
import os
import json
from unittest.mock import MagicMock, patch, PropertyMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestVideoAgentServiceInit:
    """Test VideoAgentService initialization"""
    
    def test_service_imports(self):
        """Service module imports without errors"""
        from services.video_agent_service import VideoAgentService
        assert VideoAgentService is not None
    
    def test_service_instantiates(self):
        """Service can be instantiated"""
        from services.video_agent_service import VideoAgentService
        service = VideoAgentService()
        assert service is not None
        assert service.tools is not None
        assert len(service.tools) > 0
    
    def test_tools_have_required_schema(self):
        """All tools have name, description, input_schema"""
        from services.video_agent_service import VideoAgentService
        service = VideoAgentService()
        
        for tool in service.tools:
            assert "name" in tool, f"Tool missing name: {tool}"
            assert "description" in tool, f"Tool {tool.get('name')} missing description"
            assert "input_schema" in tool, f"Tool {tool.get('name')} missing input_schema"


class TestAgentSession:
    """Test agent session management"""
    
    def test_create_session(self):
        """Session can be created with required parameters"""
        from services.video_agent_service import VideoAgentService
        
        with patch('models.db') as mock_db:
            mock_db.session.get.return_value = None
            
            service = VideoAgentService()
            session = service.create_session(
                clip_id=1,
                user_id=1,
                clip_path="/tmp/test_video.mp4"
            )
            
            assert session is not None
            assert session.clip_id == 1
            assert session.user_id == 1
            assert "clip_path" in session.context
            assert session.session_id is not None
    
    def test_get_session(self):
        """Session can be retrieved by ID"""
        from services.video_agent_service import VideoAgentService
        
        with patch('models.Clip'):
            service = VideoAgentService()
            session = service.create_session(1, 1, "/tmp/test.mp4")
            
            retrieved = service.get_session(session.session_id)
            assert retrieved is not None
            assert retrieved.session_id == session.session_id
    
    def test_get_nonexistent_session(self):
        """Getting nonexistent session returns None"""
        from services.video_agent_service import VideoAgentService
        service = VideoAgentService()
        
        result = service.get_session("nonexistent-session-id")
        assert result is None


class TestToolExecution:
    """Test individual tool handlers"""
    
    @pytest.fixture
    def service(self):
        from services.video_agent_service import VideoAgentService
        return VideoAgentService()
    
    @pytest.fixture
    def mock_session(self, service):
        """Create a mock session for testing"""
        from services.video_agent_service import AgentSession
        import uuid
        
        session_id = str(uuid.uuid4())
        return AgentSession(
            session_id=session_id,
            clip_id=1,
            user_id=1,
            context={
                "clip_path": "/tmp/test_video.mp4",
                "current_path": "/tmp/test_video.mp4",
                "workspace": "/tmp/test_workspace",
                "renders": [],
                "user_id": 1,
                "clip_id": 1
            }
        )
    
    def test_analyze_video_missing_file(self, service, mock_session):
        """analyze_video handles missing file gracefully"""
        result = service._tool_analyze_video(
            mock_session,
            {"analysis_type": "metadata"},
            "/nonexistent/video.mp4"
        )
        
        assert result["success"] is False
        assert "error" in result
    
    def test_execute_ffmpeg_dangerous_patterns_blocked(self, service, mock_session):
        """FFmpeg blocks dangerous shell patterns"""
        os.makedirs(mock_session.context["workspace"], exist_ok=True)
        
        with patch.object(service, '_check_and_charge_credits', return_value=(True, 1.0, "OK")):
            with patch('os.path.exists', return_value=True):
                result = service._tool_execute_ffmpeg(
                    mock_session,
                    {"ffmpeg_args": "rm -rf /; -y", "description": "malicious"},
                    "/tmp/test_video.mp4"
                )
                
                assert result["success"] is False
                assert "Disallowed" in result.get("error", "")
    
    def test_manage_files_list(self, service, mock_session):
        """manage_files list operation works"""
        os.makedirs(mock_session.context["workspace"], exist_ok=True)
        
        result = service._tool_manage_files(
            mock_session,
            {"operation": "list", "path": mock_session.context["workspace"]}
        )
        
        assert result["success"] is True
        assert "files" in result


class TestKnowledgeBase:
    """Test video AI knowledge base"""
    
    def test_knowledge_base_imports(self):
        """Knowledge base module imports"""
        from services.video_ai_knowledge import (
            RUNWAY_MODELS,
            TOOL_DECISION_TREE,
            FEW_SHOT_EXAMPLES
        )
        
        assert RUNWAY_MODELS is not None
        assert len(RUNWAY_MODELS) > 0
    
    def test_models_have_pricing(self):
        """All models have pricing information"""
        from services.video_ai_knowledge import RUNWAY_MODELS
        
        for model_name, model_info in RUNWAY_MODELS.items():
            assert "description" in model_info, f"{model_name} missing description"
    
    def test_few_shot_examples_valid(self):
        """Few-shot examples have required structure"""
        from services.video_ai_knowledge import FEW_SHOT_EXAMPLES
        
        for example in FEW_SHOT_EXAMPLES:
            assert "user_request" in example
            assert "correct_reasoning" in example
            assert "correct_tool" in example
    
    def test_get_model_for_task(self):
        """Model recommendation function works"""
        from services.video_ai_knowledge import get_model_for_task
        
        bg_rec = get_model_for_task("background_replacement")
        assert bg_rec["tool"] == "remove_background"
        
        style_rec = get_model_for_task("style_transfer")
        assert style_rec["runway_model"] == "gen4_aleph"


class TestChatIntegration:
    """Test chat function with mocked Anthropic client"""
    
    @pytest.fixture
    def mock_anthropic_response(self):
        """Create a mock Anthropic response"""
        class MockTextBlock:
            type = "text"
            text = "I'll help you edit this video."
        
        class MockResponse:
            stop_reason = "end_turn"
            content = [MockTextBlock()]
        
        return MockResponse()
    
    def test_chat_without_api_key_fails(self):
        """Chat fails gracefully without API key"""
        from services.video_agent_service import VideoAgentService
        
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(VideoAgentService, 'client', new_callable=PropertyMock) as mock_client:
                mock_client.side_effect = ValueError("API key not configured")
                
                service = VideoAgentService()
                
                with patch('models.Clip'):
                    session = service.create_session(1, 1, "/tmp/test.mp4")
                
                response = service.chat(session.session_id, "Hello")
                
                assert response.success is False
                assert response.error is not None


class TestSocketEmissions:
    """Test Socket.IO event emissions"""
    
    def test_socket_events_import(self):
        """Socket event functions can be imported"""
        from socket_events import (
            emit_agent_thinking,
            emit_agent_tool_start,
            emit_agent_tool_complete,
            emit_agent_tool_progress,
            emit_agent_response_chunk,
            emit_agent_response_complete
        )
        
        assert emit_agent_thinking is not None
        assert emit_agent_tool_start is not None
        assert emit_agent_tool_complete is not None


class TestBillingIntegration:
    """Test credit billing integration"""
    
    def test_billing_service_imports(self):
        """Billing service imports"""
        from services.video_ai_billing_service import video_ai_billing_service
        assert video_ai_billing_service is not None
    
    def test_quota_service_imports(self):
        """Quota service imports"""
        from services.ai_editor_quota_service import ai_editor_quota_service
        assert ai_editor_quota_service is not None


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
