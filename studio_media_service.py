"""
Studio Media Library Service
Handles media asset management, ElevenLabs sound effects, and media playback
"""
import os
import uuid
import json
import mimetypes
from datetime import datetime
from werkzeug.utils import secure_filename
from flask import current_app

from models import db, StudioMediaAsset, SoundboardPreset, BackgroundMusicTrack, StudioPlaylist, StudioPlaylistItem
import elevenlabs_service

UPLOAD_FOLDER = 'static/studio_media'
ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'webm', 'mov', 'avi'}
ALLOWED_AUDIO_EXTENSIONS = {'mp3', 'wav', 'ogg', 'm4a', 'aac'}
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}

MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB

DEFAULT_SOUND_EFFECTS = [
    {"label": "Applause", "emoji": "👏", "description": "Crowd applause and cheering"},
    {"label": "Laugh", "emoji": "😂", "description": "Audience laughter"},
    {"label": "Airhorn", "emoji": "📢", "description": "Loud airhorn sound"},
    {"label": "Drumroll", "emoji": "🥁", "description": "Dramatic drumroll"},
    {"label": "Ding", "emoji": "🔔", "description": "Bell ding notification"},
    {"label": "Woosh", "emoji": "💨", "description": "Swoosh transition sound"},
    {"label": "Sad Trombone", "emoji": "🎺", "description": "Wah wah wah failure sound"},
    {"label": "Victory", "emoji": "🏆", "description": "Triumphant victory fanfare"},
    {"label": "Suspense", "emoji": "😱", "description": "Suspenseful tension builder"},
]


def ensure_upload_dirs():
    """Ensure all upload directories exist"""
    dirs = [
        UPLOAD_FOLDER,
        f"{UPLOAD_FOLDER}/videos",
        f"{UPLOAD_FOLDER}/audio",
        f"{UPLOAD_FOLDER}/images",
        f"{UPLOAD_FOLDER}/soundboard",
        f"{UPLOAD_FOLDER}/thumbnails",
    ]
    for d in dirs:
        os.makedirs(d, exist_ok=True)


def get_file_extension(filename):
    return filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''


def get_asset_type_from_extension(ext):
    if ext in ALLOWED_VIDEO_EXTENSIONS:
        return 'video'
    elif ext in ALLOWED_AUDIO_EXTENSIONS:
        return 'audio'
    elif ext in ALLOWED_IMAGE_EXTENSIONS:
        return 'image'
    return None


def validate_file(file, allowed_extensions):
    """Validate uploaded file"""
    if not file or not file.filename:
        return False, "No file provided"
    
    ext = get_file_extension(file.filename)
    if ext not in allowed_extensions:
        return False, f"Invalid file type. Allowed: {', '.join(allowed_extensions)}"
    
    return True, None


def save_uploaded_file(file, user_id, asset_type, subfolder=""):
    """Save an uploaded file and return the path"""
    ensure_upload_dirs()
    
    ext = get_file_extension(file.filename)
    filename = f"{user_id}_{uuid.uuid4().hex[:8]}.{ext}"
    
    if subfolder:
        folder = f"{UPLOAD_FOLDER}/{subfolder}"
    else:
        type_folder = 'videos' if asset_type == 'video' else 'audio' if asset_type == 'audio' else 'images'
        folder = f"{UPLOAD_FOLDER}/{type_folder}"
    
    os.makedirs(folder, exist_ok=True)
    filepath = os.path.join(folder, filename)
    file.save(filepath)
    
    return filepath


def get_media_metadata(filepath):
    """Extract metadata from media file"""
    try:
        file_size = os.path.getsize(filepath)
        mime_type, _ = mimetypes.guess_type(filepath)
        
        metadata = {
            'file_size_bytes': file_size,
            'mime_type': mime_type,
        }
        
        return metadata
    except Exception as e:
        print(f"Error getting metadata: {e}")
        return {}


# ==========================================
# MEDIA ASSET CRUD
# ==========================================

def upload_media_asset(user_id, file, name=None, asset_type=None, tags=None):
    """Upload a new media asset"""
    ext = get_file_extension(file.filename)
    
    # Determine asset type
    if not asset_type:
        asset_type = get_asset_type_from_extension(ext)
        if not asset_type:
            return {"error": f"Unsupported file type: {ext}"}
    
    # Validate file type
    all_allowed = ALLOWED_VIDEO_EXTENSIONS | ALLOWED_AUDIO_EXTENSIONS | ALLOWED_IMAGE_EXTENSIONS
    valid, error = validate_file(file, all_allowed)
    if not valid:
        return {"error": error}
    
    # Check file size before saving
    file.seek(0, 2)  # Seek to end
    file_size = file.tell()
    file.seek(0)  # Reset to beginning
    
    if file_size > MAX_FILE_SIZE:
        return {"error": f"File too large. Maximum size is {MAX_FILE_SIZE // (1024*1024)}MB"}
    
    # Validate MIME type
    mime_type, _ = mimetypes.guess_type(file.filename)
    allowed_mimes = {
        'video/mp4', 'video/webm', 'video/quicktime', 'video/x-msvideo',
        'audio/mpeg', 'audio/wav', 'audio/ogg', 'audio/x-m4a', 'audio/aac',
        'image/png', 'image/jpeg', 'image/gif', 'image/webp'
    }
    if mime_type and mime_type not in allowed_mimes:
        return {"error": f"Invalid MIME type: {mime_type}"}
    
    # Save file
    filepath = save_uploaded_file(file, user_id, asset_type)
    
    # Get metadata
    metadata = get_media_metadata(filepath)
    
    # Create database record
    asset = StudioMediaAsset(
        user_id=user_id,
        asset_type=asset_type,
        name=name or file.filename,
        storage_path=filepath,
        file_size_bytes=metadata.get('file_size_bytes'),
        mime_type=metadata.get('mime_type'),
        tags=json.dumps(tags) if tags else None
    )
    
    db.session.add(asset)
    db.session.commit()
    
    return {
        "success": True,
        "asset": asset_to_dict(asset)
    }


def list_media_assets(user_id, asset_type=None, folder_id=None, include_deleted=False):
    """List all media assets for a user"""
    query = StudioMediaAsset.query.filter_by(user_id=user_id)
    
    if not include_deleted:
        query = query.filter_by(is_deleted=False)
    
    if asset_type:
        query = query.filter_by(asset_type=asset_type)
    
    if folder_id:
        query = query.filter_by(folder_id=folder_id)
    
    assets = query.order_by(StudioMediaAsset.created_at.desc()).all()
    
    return {
        "assets": [asset_to_dict(a) for a in assets],
        "count": len(assets)
    }


def get_media_asset(asset_id, user_id):
    """Get a single media asset - user_id is REQUIRED for security"""
    if not user_id:
        return {"error": "Authorization required"}
    
    asset = StudioMediaAsset.query.filter_by(
        id=asset_id, 
        user_id=user_id, 
        is_deleted=False
    ).first()
    
    if not asset:
        return {"error": "Asset not found or access denied"}
    
    return {"asset": asset_to_dict(asset)}


def update_media_asset(asset_id, user_id, updates):
    """Update a media asset"""
    asset = StudioMediaAsset.query.filter_by(id=asset_id, user_id=user_id, is_deleted=False).first()
    if not asset:
        return {"error": "Asset not found"}
    
    allowed_updates = ['name', 'tags', 'color_label', 'folder_id']
    for key in allowed_updates:
        if key in updates:
            if key == 'tags' and isinstance(updates[key], list):
                setattr(asset, key, json.dumps(updates[key]))
            else:
                setattr(asset, key, updates[key])
    
    asset.updated_at = datetime.now()
    db.session.commit()
    
    return {"success": True, "asset": asset_to_dict(asset)}


def delete_media_asset(asset_id, user_id, hard_delete=False):
    """Delete a media asset"""
    asset = StudioMediaAsset.query.filter_by(id=asset_id, user_id=user_id).first()
    if not asset:
        return {"error": "Asset not found"}
    
    if hard_delete:
        # Delete file from disk
        if os.path.exists(asset.storage_path):
            os.remove(asset.storage_path)
        if asset.thumbnail_path and os.path.exists(asset.thumbnail_path):
            os.remove(asset.thumbnail_path)
        db.session.delete(asset)
    else:
        asset.is_deleted = True
        asset.updated_at = datetime.now()
    
    db.session.commit()
    
    return {"success": True}


def asset_to_dict(asset):
    """Convert asset to dictionary"""
    return {
        "id": asset.id,
        "asset_type": asset.asset_type,
        "name": asset.name,
        "storage_path": asset.storage_path,
        "thumbnail_path": asset.thumbnail_path,
        "duration_ms": asset.duration_ms,
        "width": asset.width,
        "height": asset.height,
        "file_size_bytes": asset.file_size_bytes,
        "mime_type": asset.mime_type,
        "tags": json.loads(asset.tags) if asset.tags else [],
        "color_label": asset.color_label,
        "use_count": asset.use_count,
        "last_used_at": asset.last_used_at.isoformat() if asset.last_used_at else None,
        "created_at": asset.created_at.isoformat() if asset.created_at else None
    }


# ==========================================
# SOUNDBOARD MANAGEMENT
# ==========================================

def get_soundboard_presets(user_id):
    """Get all soundboard presets for a user"""
    presets = SoundboardPreset.query.filter_by(
        user_id=user_id, 
        is_deleted=False
    ).order_by(SoundboardPreset.sort_order).all()
    
    return {
        "presets": [preset_to_dict(p) for p in presets],
        "count": len(presets)
    }


def create_soundboard_preset(user_id, asset_id, label, hotkey=None, volume=1.0, color="#00D4FF"):
    """Create a new soundboard preset"""
    # Verify asset exists and belongs to user
    asset = StudioMediaAsset.query.filter_by(id=asset_id, user_id=user_id, is_deleted=False).first()
    if not asset:
        return {"error": "Asset not found"}
    
    # Get next sort order
    max_order = db.session.query(db.func.max(SoundboardPreset.sort_order)).filter_by(user_id=user_id).scalar() or 0
    
    preset = SoundboardPreset(
        user_id=user_id,
        asset_id=asset_id,
        label=label,
        hotkey=hotkey,
        volume=volume,
        color=color,
        sort_order=max_order + 1
    )
    
    db.session.add(preset)
    db.session.commit()
    
    return {"success": True, "preset": preset_to_dict(preset)}


def update_soundboard_preset(preset_id, user_id, updates):
    """Update a soundboard preset"""
    preset = SoundboardPreset.query.filter_by(id=preset_id, user_id=user_id, is_deleted=False).first()
    if not preset:
        return {"error": "Preset not found"}
    
    allowed_updates = ['label', 'hotkey', 'volume', 'color', 'sort_order', 'ducking_db']
    for key in allowed_updates:
        if key in updates:
            setattr(preset, key, updates[key])
    
    db.session.commit()
    
    return {"success": True, "preset": preset_to_dict(preset)}


def delete_soundboard_preset(preset_id, user_id):
    """Delete a soundboard preset"""
    preset = SoundboardPreset.query.filter_by(id=preset_id, user_id=user_id).first()
    if not preset:
        return {"error": "Preset not found"}
    
    preset.is_deleted = True
    db.session.commit()
    
    return {"success": True}


def preset_to_dict(preset):
    """Convert preset to dictionary"""
    return {
        "id": preset.id,
        "asset_id": preset.asset_id,
        "label": preset.label,
        "hotkey": preset.hotkey,
        "volume": preset.volume,
        "color": preset.color,
        "ducking_db": preset.ducking_db,
        "sort_order": preset.sort_order,
        "asset": asset_to_dict(preset.asset) if preset.asset else None
    }


# ==========================================
# ELEVENLABS SOUND EFFECTS GENERATION
# ==========================================

def generate_sound_effect_with_elevenlabs(user_id, text, effect_type="sfx", duration_seconds=None):
    """Generate a sound effect using ElevenLabs Sound Effects API"""
    ensure_upload_dirs()
    
    filename = f"{user_id}_{uuid.uuid4().hex[:8]}.mp3"
    filepath = f"{UPLOAD_FOLDER}/soundboard/{filename}"
    
    # Use the dedicated Sound Effects API
    result = elevenlabs_service.generate_sound_effect(
        text=text,
        duration_seconds=duration_seconds or 3,
        prompt_influence=0.5,
        output_path=filepath
    )
    
    if "error" in result:
        return result
    
    asset = StudioMediaAsset(
        user_id=user_id,
        asset_type='audio',
        name=f"SFX: {text[:50]}",
        storage_path=filepath,
        file_size_bytes=result.get('size_bytes'),
        mime_type='audio/mpeg'
    )
    
    db.session.add(asset)
    db.session.commit()
    
    return {
        "success": True,
        "asset": asset_to_dict(asset)
    }


def generate_preset_sound_effect(user_id, preset_name):
    """Generate a soundboard effect from a preset (applause, laugh, airhorn, etc.)"""
    ensure_upload_dirs()
    
    presets = elevenlabs_service.get_soundboard_presets()
    if preset_name not in presets:
        return {"error": f"Unknown preset: {preset_name}", "available": list(presets.keys())}
    
    filename = f"{user_id}_{preset_name}_{uuid.uuid4().hex[:6]}.mp3"
    filepath = f"{UPLOAD_FOLDER}/soundboard/{filename}"
    
    result = elevenlabs_service.generate_soundboard_effect(preset_name, output_path=filepath)
    
    if "error" in result:
        return result
    
    asset = StudioMediaAsset(
        user_id=user_id,
        asset_type='audio',
        name=f"Soundboard: {preset_name.replace('_', ' ').title()}",
        storage_path=filepath,
        file_size_bytes=result.get('size_bytes'),
        mime_type='audio/mpeg'
    )
    
    db.session.add(asset)
    db.session.commit()
    
    return {
        "success": True,
        "asset": asset_to_dict(asset)
    }


def get_soundboard_preset_list():
    """Get list of available soundboard presets"""
    presets = elevenlabs_service.get_soundboard_presets()
    return {
        "presets": [
            {"id": k, "name": k.replace('_', ' ').title(), "description": v}
            for k, v in presets.items()
        ]
    }


def generate_voiceover(user_id, text, voice_id=None, name=None):
    """Generate a voiceover using ElevenLabs"""
    ensure_upload_dirs()
    
    filename = f"{user_id}_{uuid.uuid4().hex[:8]}.mp3"
    filepath = f"{UPLOAD_FOLDER}/audio/{filename}"
    
    result = elevenlabs_service.text_to_speech(
        text=text,
        voice_id=voice_id or "JBFqnCBsd6RMkjVDRZzb",  # George
        model_id="eleven_multilingual_v2",
        output_path=filepath
    )
    
    if "error" in result:
        return result
    
    asset = StudioMediaAsset(
        user_id=user_id,
        asset_type='audio',
        name=name or f"Voiceover: {text[:30]}...",
        storage_path=filepath,
        file_size_bytes=result.get('size_bytes'),
        mime_type='audio/mpeg'
    )
    
    db.session.add(asset)
    db.session.commit()
    
    return {
        "success": True,
        "asset": asset_to_dict(asset)
    }


def get_available_voices():
    """Get available ElevenLabs voices"""
    return elevenlabs_service.get_voices()


# ==========================================
# BACKGROUND MUSIC MANAGEMENT
# ==========================================

def get_background_tracks(user_id):
    """Get all background music tracks for a user"""
    tracks = BackgroundMusicTrack.query.filter_by(user_id=user_id).all()
    
    return {
        "tracks": [bgm_to_dict(t) for t in tracks],
        "count": len(tracks)
    }


def add_background_track(user_id, asset_id, name, volume=0.3, loop=True):
    """Add a background music track"""
    asset = StudioMediaAsset.query.filter_by(id=asset_id, user_id=user_id, is_deleted=False).first()
    if not asset:
        return {"error": "Asset not found"}
    
    track = BackgroundMusicTrack(
        user_id=user_id,
        asset_id=asset_id,
        name=name,
        volume=volume,
        loop=loop
    )
    
    db.session.add(track)
    db.session.commit()
    
    return {"success": True, "track": bgm_to_dict(track)}


def update_background_track(track_id, user_id, updates):
    """Update a background track"""
    track = BackgroundMusicTrack.query.filter_by(id=track_id, user_id=user_id).first()
    if not track:
        return {"error": "Track not found"}
    
    allowed_updates = ['name', 'volume', 'loop', 'fade_in_ms', 'fade_out_ms', 'ducking_config']
    for key in allowed_updates:
        if key in updates:
            if key == 'ducking_config' and isinstance(updates[key], dict):
                setattr(track, key, json.dumps(updates[key]))
            else:
                setattr(track, key, updates[key])
    
    db.session.commit()
    
    return {"success": True, "track": bgm_to_dict(track)}


def delete_background_track(track_id, user_id):
    """Delete a background track"""
    track = BackgroundMusicTrack.query.filter_by(id=track_id, user_id=user_id).first()
    if not track:
        return {"error": "Track not found"}
    
    db.session.delete(track)
    db.session.commit()
    
    return {"success": True}


def bgm_to_dict(track):
    """Convert background track to dictionary"""
    return {
        "id": track.id,
        "asset_id": track.asset_id,
        "name": track.name,
        "volume": track.volume,
        "loop": track.loop,
        "fade_in_ms": track.fade_in_ms,
        "fade_out_ms": track.fade_out_ms,
        "ducking_config": json.loads(track.ducking_config) if track.ducking_config else None,
        "asset": asset_to_dict(track.asset) if track.asset else None
    }


# ==========================================
# PLAYLISTS (INTRO/OUTRO)
# ==========================================

def get_playlists(user_id, kind=None):
    """Get all playlists for a user"""
    query = StudioPlaylist.query.filter_by(user_id=user_id, is_deleted=False)
    if kind:
        query = query.filter_by(kind=kind)
    
    playlists = query.all()
    
    return {
        "playlists": [playlist_to_dict(p) for p in playlists],
        "count": len(playlists)
    }


def create_playlist(user_id, name, kind, is_default=False):
    """Create a new playlist"""
    # If setting as default, unset other defaults of same kind
    if is_default:
        StudioPlaylist.query.filter_by(user_id=user_id, kind=kind, is_default=True).update({'is_default': False})
    
    playlist = StudioPlaylist(
        user_id=user_id,
        name=name,
        kind=kind,
        is_default=is_default
    )
    
    db.session.add(playlist)
    db.session.commit()
    
    return {"success": True, "playlist": playlist_to_dict(playlist)}


def add_playlist_item(playlist_id, user_id, asset_id, sort_order=None, trigger_type='auto', transition='fade'):
    """Add an item to a playlist"""
    playlist = StudioPlaylist.query.filter_by(id=playlist_id, user_id=user_id, is_deleted=False).first()
    if not playlist:
        return {"error": "Playlist not found"}
    
    asset = StudioMediaAsset.query.filter_by(id=asset_id, user_id=user_id, is_deleted=False).first()
    if not asset:
        return {"error": "Asset not found"}
    
    if sort_order is None:
        max_order = db.session.query(db.func.max(StudioPlaylistItem.sort_order)).filter_by(playlist_id=playlist_id).scalar() or 0
        sort_order = max_order + 1
    
    item = StudioPlaylistItem(
        playlist_id=playlist_id,
        asset_id=asset_id,
        sort_order=sort_order,
        trigger_type=trigger_type,
        transition=transition
    )
    
    db.session.add(item)
    db.session.commit()
    
    return {"success": True, "item": playlist_item_to_dict(item)}


def remove_playlist_item(item_id, user_id):
    """Remove an item from a playlist"""
    item = StudioPlaylistItem.query.join(StudioPlaylist).filter(
        StudioPlaylistItem.id == item_id,
        StudioPlaylist.user_id == user_id
    ).first()
    
    if not item:
        return {"error": "Item not found"}
    
    db.session.delete(item)
    db.session.commit()
    
    return {"success": True}


def get_default_playlist(user_id, kind):
    """Get the default playlist of a specific kind"""
    playlist = StudioPlaylist.query.filter_by(
        user_id=user_id, 
        kind=kind, 
        is_default=True, 
        is_deleted=False
    ).first()
    
    if not playlist:
        return {"playlist": None}
    
    return {"playlist": playlist_to_dict(playlist)}


def set_intro_outro(user_id, kind, asset_id):
    """Set a single asset as intro or outro"""
    if kind not in ['intro', 'outro']:
        return {"error": "Kind must be 'intro' or 'outro'"}
    
    # Get or create default playlist for this kind
    playlist = StudioPlaylist.query.filter_by(
        user_id=user_id, 
        kind=kind, 
        is_default=True, 
        is_deleted=False
    ).first()
    
    if not playlist:
        playlist = StudioPlaylist(
            user_id=user_id,
            name=f"Default {kind.title()}",
            kind=kind,
            is_default=True
        )
        db.session.add(playlist)
        db.session.commit()
    
    # Clear existing items
    StudioPlaylistItem.query.filter_by(playlist_id=playlist.id).delete()
    
    # Add new item
    if asset_id:
        asset = StudioMediaAsset.query.filter_by(id=asset_id, user_id=user_id, is_deleted=False).first()
        if not asset:
            return {"error": "Asset not found"}
        
        item = StudioPlaylistItem(
            playlist_id=playlist.id,
            asset_id=asset_id,
            sort_order=0,
            trigger_type='auto',
            transition='fade'
        )
        db.session.add(item)
    
    db.session.commit()
    
    return {"success": True, "playlist": playlist_to_dict(playlist)}


def playlist_to_dict(playlist):
    """Convert playlist to dictionary"""
    items = StudioPlaylistItem.query.filter_by(playlist_id=playlist.id).order_by(StudioPlaylistItem.sort_order).all()
    
    return {
        "id": playlist.id,
        "name": playlist.name,
        "kind": playlist.kind,
        "is_default": playlist.is_default,
        "autoplay_rules": json.loads(playlist.autoplay_rules) if playlist.autoplay_rules else None,
        "items": [playlist_item_to_dict(i) for i in items],
        "created_at": playlist.created_at.isoformat() if playlist.created_at else None
    }


def playlist_item_to_dict(item):
    """Convert playlist item to dictionary"""
    return {
        "id": item.id,
        "asset_id": item.asset_id,
        "sort_order": item.sort_order,
        "trigger_type": item.trigger_type,
        "transition": item.transition,
        "transition_duration_ms": item.transition_duration_ms,
        "ducking_level": item.ducking_level,
        "asset": asset_to_dict(item.asset) if item.asset else None
    }
