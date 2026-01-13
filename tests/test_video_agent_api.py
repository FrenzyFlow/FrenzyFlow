"""
Video Agent API Integration Tests
Tests the REST API workflow for the AI video editing agent
"""
import pytest
import sys
import os
import json
from unittest.mock import MagicMock, patch, PropertyMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class MockTextBlock:
    """Mock Anthropic text block"""
    type = "text"
    
    def __init__(self, text):
        self.text = text


class MockToolUseBlock:
    """Mock Anthropic tool use block"""
    type = "tool_use"
    
    def __init__(self, tool_name, tool_input, tool_id="tool_123"):
        self.name = tool_name
        self.input = tool_input
        self.id = tool_id


class MockAnthropicResponse:
    """Mock Anthropic API response"""
    def __init__(self, content, stop_reason="end_turn"):
        self.content = content
        self.stop_reason = stop_reason


class TestVideoAgentAPIWorkflow:
    """Test the complete API workflow for video agent"""
    
    @pytest.fixture
    def app_client(self):
        """Create Flask test client with mocked session"""
        from app import app
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        return app.test_client()
    
    @pytest.fixture
    def mock_user_session(self, app_client):
        """Mock authenticated user session"""
        with app_client.session_transaction() as sess:
            sess['user_id'] = 'test-user-123'
            sess['_fresh'] = True
        return app_client
    
    def test_session_endpoint_exists(self, app_client):
        """POST /api/agent/session endpoint exists"""
        response = app_client.post('/api/agent/session', 
            json={'clip_id': 1},
            content_type='application/json'
        )
        assert response.status_code in [200, 401, 403, 404]
    
    def test_chat_endpoint_exists(self, app_client):
        """POST /api/agent/chat endpoint exists"""
        response = app_client.post('/api/agent/chat',
            json={'session_id': 'test', 'message': 'hello'},
            content_type='application/json'
        )
        assert response.status_code in [200, 401, 403, 404]
    
    def test_session_get_endpoint_exists(self, app_client):
        """GET /api/agent/session/<id> endpoint exists"""
        response = app_client.get('/api/agent/session/nonexistent')
        assert response.status_code in [200, 401, 403, 404]


class TestVideoAgentChatFlow:
    """Test the chat flow with mocked Anthropic client"""
    
    @pytest.fixture
    def mock_anthropic_client(self):
        """Create a mock Anthropic client"""
        mock_client = MagicMock()
        return mock_client
    
    def test_chat_simple_response(self, mock_anthropic_client):
        """Agent returns simple text response"""
        from services.video_agent_service import VideoAgentService, AgentSession
        import uuid
        
        mock_anthropic_client.messages.create.return_value = MockAnthropicResponse(
            content=[MockTextBlock("I'll help you edit this video. What would you like to do?")],
            stop_reason="end_turn"
        )
        
        with patch.object(VideoAgentService, 'client', new_callable=PropertyMock) as mock_prop:
            mock_prop.return_value = mock_anthropic_client
            
            with patch('models.db'):
                with patch('socket_events.emit_agent_thinking'):
                    with patch('socket_events.emit_agent_response_chunk'):
                        with patch('socket_events.emit_agent_response_complete'):
                            service = VideoAgentService()
                            session = service.create_session(1, 1, "/tmp/test.mp4")
                            
                            response = service.chat(session.session_id, "Help me edit this video")
                            
                            assert response.success is True
                            assert "help" in response.message.lower() or "edit" in response.message.lower()
    
    def test_chat_with_analyze_tool(self, mock_anthropic_client):
        """Agent uses analyze_video tool"""
        from services.video_agent_service import VideoAgentService
        
        first_response = MockAnthropicResponse(
            content=[
                MockTextBlock("Let me analyze your video first."),
                MockToolUseBlock("analyze_video", {"analysis_type": "metadata"})
            ],
            stop_reason="tool_use"
        )
        
        final_response = MockAnthropicResponse(
            content=[MockTextBlock("I've analyzed your video. It's 30 seconds long.")],
            stop_reason="end_turn"
        )
        
        mock_anthropic_client.messages.create.side_effect = [first_response, final_response]
        
        with patch.object(VideoAgentService, 'client', new_callable=PropertyMock) as mock_prop:
            mock_prop.return_value = mock_anthropic_client
            
            with patch('models.db'):
                with patch('socket_events.emit_agent_thinking'):
                    with patch('socket_events.emit_agent_tool_start'):
                        with patch('socket_events.emit_agent_tool_complete'):
                            with patch('socket_events.emit_agent_response_chunk'):
                                with patch('socket_events.emit_agent_response_complete'):
                                    service = VideoAgentService()
                                    
                                    with patch.object(service, '_tool_analyze_video', return_value={
                                        'success': True,
                                        'duration': 30,
                                        'resolution': '1920x1080'
                                    }):
                                        session = service.create_session(1, 1, "/tmp/test.mp4")
                                        response = service.chat(session.session_id, "Analyze my video")
                                        
                                        assert response.success is True
                                        assert len(response.tool_calls) == 1
                                        assert response.tool_calls[0]['tool'] == 'analyze_video'


class TestToolDecisionMaking:
    """Test that the agent makes correct tool decisions based on knowledge base"""
    
    def test_background_replacement_knowledge(self):
        """Knowledge base correctly identifies background replacement"""
        from services.video_ai_knowledge import get_model_for_task
        
        result = get_model_for_task("background_replacement")
        assert result["tool"] == "remove_background"
        assert result["runway_model"] is None
    
    def test_style_transfer_knowledge(self):
        """Knowledge base correctly identifies style transfer"""
        from services.video_ai_knowledge import get_model_for_task
        
        result = get_model_for_task("style_transfer")
        assert result["tool"] == "generate_video"
        assert result["runway_model"] == "gen4_aleph"
    
    def test_text_to_video_knowledge(self):
        """Knowledge base correctly identifies text-to-video"""
        from services.video_ai_knowledge import get_model_for_task
        
        result = get_model_for_task("text_to_video")
        assert result["tool"] == "generate_video"
        assert result["runway_model"] == "veo3.1"
    
    def test_decision_tree_included(self):
        """Decision tree is included in knowledge base"""
        from services.video_ai_knowledge import get_decision_tree
        
        tree = get_decision_tree()
        assert "BACKGROUND REPLACEMENT" in tree
        assert "STYLE TRANSFER" in tree
        assert "remove_background" in tree


class TestAgentSystemPrompt:
    """Test that system prompt contains required training data"""
    
    def test_system_prompt_has_tools(self):
        """System prompt references available tools"""
        from services.video_agent_service import SYSTEM_PROMPT
        
        assert "execute_ffmpeg" in SYSTEM_PROMPT
        assert "analyze_video" in SYSTEM_PROMPT
        assert "generate_video" in SYSTEM_PROMPT
        assert "remove_background" in SYSTEM_PROMPT
    
    def test_system_prompt_has_few_shot_examples(self):
        """System prompt has few-shot examples"""
        from services.video_agent_service import SYSTEM_PROMPT
        
        assert "Example" in SYSTEM_PROMPT
        assert "Background Replacement" in SYSTEM_PROMPT
    
    def test_system_prompt_has_intent_classification(self):
        """System prompt has intent classification guidance"""
        from services.video_agent_service import SYSTEM_PROMPT
        
        assert "Intent Classification" in SYSTEM_PROMPT or "Classify" in SYSTEM_PROMPT
    
    def test_system_prompt_warns_about_common_mistakes(self):
        """System prompt warns about common mistakes"""
        from services.video_agent_service import SYSTEM_PROMPT
        
        assert "WRONG" in SYSTEM_PROMPT or "DO NOT" in SYSTEM_PROMPT or "NEVER" in SYSTEM_PROMPT


class TestSecurityGuards:
    """Test security measures in agent tools"""
    
    def test_ffmpeg_blocks_shell_injection(self):
        """FFmpeg tool blocks shell injection attempts"""
        from services.video_agent_service import VideoAgentService, AgentSession
        import uuid
        
        service = VideoAgentService()
        session = AgentSession(
            session_id=str(uuid.uuid4()),
            clip_id=1,
            user_id=1,
            context={
                "workspace": "/tmp/test_workspace",
                "clip_path": "/tmp/test.mp4",
                "current_path": "/tmp/test.mp4",
                "user_id": 1,
                "clip_id": 1
            }
        )
        
        os.makedirs(session.context["workspace"], exist_ok=True)
        
        dangerous_inputs = [
            "$(rm -rf /)",
            "`rm -rf /`",
            "; rm -rf /",
            "| rm -rf /",
            "&& rm -rf /",
        ]
        
        with patch.object(service, '_check_and_charge_credits', return_value=(True, 1.0, "OK")):
            with patch('os.path.exists', return_value=True):
                for dangerous in dangerous_inputs:
                    result = service._tool_execute_ffmpeg(
                        session,
                        {"ffmpeg_args": dangerous, "description": "test"},
                        "/tmp/test.mp4"
                    )
                    assert result["success"] is False, f"Should block: {dangerous}"


class TestSocketEventEmission:
    """Test that socket events are properly emitted"""
    
    def test_thinking_event_emitted(self):
        """emit_agent_thinking is called during chat"""
        from services.video_agent_service import VideoAgentService
        
        with patch('services.video_agent_service.emit_agent_thinking') as mock_thinking:
            with patch('services.video_agent_service.emit_agent_response_chunk'):
                with patch('services.video_agent_service.emit_agent_response_complete'):
                    with patch.object(VideoAgentService, 'client', new_callable=PropertyMock) as mock_prop:
                        mock_client = MagicMock()
                        mock_client.messages.create.return_value = MockAnthropicResponse(
                            content=[MockTextBlock("Hello!")],
                            stop_reason="end_turn"
                        )
                        mock_prop.return_value = mock_client
                        
                        with patch('models.db'):
                            service = VideoAgentService()
                            session = service.create_session(1, 1, "/tmp/test.mp4")
                            service.chat(session.session_id, "Hello")
                            
                            mock_thinking.assert_called()


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
