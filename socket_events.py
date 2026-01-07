import logging
from flask import request
from flask_login import current_user
from flask_socketio import emit, join_room, leave_room

from app import socketio, db
from streaming_service import stream_manager

logging.basicConfig(level=logging.DEBUG)

@socketio.on('connect')
def handle_connect():
    """Handle client connection"""
    if current_user.is_authenticated:
        logging.info(f"Socket connected: {current_user.id}")
        join_room(f"user_{current_user.id}")
        emit('connected', {'status': 'connected', 'user_id': current_user.id})
    else:
        logging.warning("Unauthenticated socket connection attempt")
        return False


@socketio.on('disconnect')
def handle_disconnect():
    """Handle client disconnection"""
    if current_user.is_authenticated:
        logging.info(f"Socket disconnected: {current_user.id}")
        streamer = stream_manager.get_streamer(current_user.id)
        if streamer.is_streaming:
            streamer.stop()
        leave_room(f"user_{current_user.id}")


@socketio.on('start_stream')
def handle_start_stream(data):
    """Start RTMP stream with configured destinations"""
    if not current_user.is_authenticated:
        emit('stream_error', {'error': 'Not authenticated'})
        return
    
    from models import StreamDestination
    from routes import decrypt_stream_key
    
    destination_ids = data.get('destination_ids', [])
    
    if not destination_ids:
        emit('stream_error', {'error': 'No destinations selected'})
        return
    
    destinations = StreamDestination.query.filter(
        StreamDestination.id.in_(destination_ids),
        StreamDestination.user_id == current_user.id,
        StreamDestination.is_active == True
    ).all()
    
    if not destinations:
        emit('stream_error', {'error': 'No valid destinations found'})
        return
    
    streamer = stream_manager.get_streamer(current_user.id)
    
    if streamer.is_streaming:
        emit('stream_error', {'error': 'Already streaming'})
        return
    
    streamer.reset()
    for dest in destinations:
        try:
            stream_key = decrypt_stream_key(dest.stream_key_encrypted)
            streamer.add_destination(
                platform=dest.platform, 
                stream_key=stream_key, 
                rtmp_url=dest.rtmp_url,
                dest_id=dest.id,
                name=dest.name
            )
        except Exception as e:
            logging.error(f"Failed to decrypt stream key for destination {dest.id}: {e}")
            emit('stream_error', {'error': f'Failed to decrypt stream key for {dest.name}'})
            return
    
    width = data.get('width', 1280)
    height = data.get('height', 720)
    fps = data.get('fps', 30)
    
    if streamer.start(width=width, height=height, fps=fps):
        emit('stream_started', {
            'status': 'streaming',
            'destinations': [d.name for d in destinations]
        })
        logging.info(f"Stream started for user {current_user.id} to {len(destinations)} destinations")
    else:
        emit('stream_error', {'error': 'Failed to start stream'})


@socketio.on('stream_data')
def handle_stream_data(data):
    """Receive stream data chunk and forward to FFmpeg"""
    if not current_user.is_authenticated:
        return
    
    streamer = stream_manager.get_streamer(current_user.id)
    
    if not streamer.is_streaming:
        return
    
    chunk = data.get('chunk')
    if not chunk:
        return
    
    if isinstance(chunk, (bytes, bytearray)):
        chunk_bytes = bytes(chunk)
    elif isinstance(chunk, str):
        import base64
        try:
            chunk_bytes = base64.b64decode(chunk)
        except Exception as e:
            logging.error(f"Failed to decode stream chunk: {e}")
            return
    else:
        return
    
    if len(chunk_bytes) == 0:
        return
    
    if not streamer.write_chunk(chunk_bytes):
        if streamer.is_streaming:
            emit('stream_error', {'error': 'Stream write failed'})


@socketio.on('stop_stream')
def handle_stop_stream():
    """Stop the RTMP stream"""
    if not current_user.is_authenticated:
        return
    
    streamer = stream_manager.get_streamer(current_user.id)
    
    if streamer.is_streaming:
        result = streamer.stop()
        emit('stream_stopped', {
            'status': 'stopped',
            'duration': result['duration'],
            'bytes_sent': result['bytes_sent']
        })
        logging.info(f"Stream stopped for user {current_user.id}")
    else:
        emit('stream_stopped', {'status': 'not_streaming'})


@socketio.on('get_stream_status')
def handle_get_stream_status():
    """Get current stream status"""
    if not current_user.is_authenticated:
        emit('stream_status', {'is_streaming': False})
        return
    
    streamer = stream_manager.get_streamer(current_user.id)
    emit('stream_status', streamer.get_status())


@socketio.on('join_agent_session')
def handle_join_agent_session(data):
    """Join a specific agent session room for streaming updates"""
    if not current_user.is_authenticated:
        return False
    
    session_id = data.get('session_id')
    if session_id:
        room = f"agent_{session_id}"
        join_room(room)
        logging.info(f"User {current_user.id} joined agent session room: {room}")
        emit('agent_session_joined', {'session_id': session_id})


@socketio.on('leave_agent_session')
def handle_leave_agent_session(data):
    """Leave an agent session room"""
    if not current_user.is_authenticated:
        return
    
    session_id = data.get('session_id')
    if session_id:
        room = f"agent_{session_id}"
        leave_room(room)
        logging.info(f"User {current_user.id} left agent session room: {room}")


def emit_agent_event(session_id: str, event: str, data: dict):
    """Emit an event to all clients in an agent session room.
    Call this from the VideoAgentService to stream updates."""
    room = f"agent_{session_id}"
    socketio.emit(event, data, room=room)


def emit_agent_thinking(session_id: str):
    """Agent is processing the request"""
    emit_agent_event(session_id, 'agent_thinking', {'status': 'thinking'})


def emit_agent_tool_start(session_id: str, tool_name: str, tool_input: dict):
    """Agent started executing a tool"""
    emit_agent_event(session_id, 'agent_tool_start', {
        'tool': tool_name,
        'input': tool_input
    })


def emit_agent_tool_complete(session_id: str, tool_name: str, result: dict):
    """Agent completed a tool execution"""
    emit_agent_event(session_id, 'agent_tool_complete', {
        'tool': tool_name,
        'success': result.get('success', False),
        'output_path': result.get('output_path')
    })


def emit_agent_response_chunk(session_id: str, chunk: str):
    """Stream a chunk of the agent's response text"""
    emit_agent_event(session_id, 'agent_response_chunk', {'chunk': chunk})


def emit_agent_tool_progress(session_id: str, tool_name: str, progress: int, message: str = ""):
    """Stream progress updates during tool execution (0-100%)"""
    emit_agent_event(session_id, 'agent_tool_progress', {
        'tool': tool_name,
        'progress': progress,
        'message': message
    })


def emit_agent_response_complete(session_id: str, message: str, tool_calls: list, output_path: str = None):
    """Agent completed the full response"""
    emit_agent_event(session_id, 'agent_response_complete', {
        'message': message,
        'tool_calls': tool_calls,
        'output_path': output_path
    })
