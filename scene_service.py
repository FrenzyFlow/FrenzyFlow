"""
Scene Service for Live Studio
Manages scene CRUD operations, scene switching, and scene templates.
"""
from datetime import datetime
from typing import Optional, List
from models import db, StudioScene, StudioBrandKit, Session, StudioMediaAsset


class SceneService:
    """Service for managing Live Studio scenes."""
    
    DEFAULT_SCENES = [
        {'name': 'Main Stage', 'layout_preset': 'auto', 'sort_order': 0},
        {'name': 'Solo', 'layout_preset': 'solo', 'sort_order': 1},
        {'name': 'Split Screen', 'layout_preset': 'two_up', 'sort_order': 2},
        {'name': 'Gallery', 'layout_preset': 'grid_4', 'sort_order': 3},
    ]
    
    @staticmethod
    def create_scene(session_id: str, user_id: str, name: str, 
                     layout_preset: str = 'auto', overlays: dict = None,
                     intro_media_id: int = None, outro_media_id: int = None,
                     background_color: str = '#0a0a14', 
                     background_media_id: int = None) -> StudioScene:
        """Create a new scene for a session."""
        max_order = db.session.query(db.func.max(StudioScene.sort_order))\
            .filter_by(session_id=session_id).scalar() or -1
        
        scene = StudioScene(
            session_id=session_id,
            user_id=user_id,
            name=name,
            layout_preset=layout_preset,
            overlays=overlays or {},
            intro_media_id=intro_media_id,
            outro_media_id=outro_media_id,
            background_color=background_color,
            background_media_id=background_media_id,
            sort_order=max_order + 1,
            is_active=False
        )
        db.session.add(scene)
        db.session.commit()
        return scene
    
    @staticmethod
    def create_default_scenes(session_id: str, user_id: str) -> List[StudioScene]:
        """Create default scenes for a new session."""
        scenes = []
        for i, scene_data in enumerate(SceneService.DEFAULT_SCENES):
            scene = StudioScene(
                session_id=session_id,
                user_id=user_id,
                name=scene_data['name'],
                layout_preset=scene_data['layout_preset'],
                sort_order=scene_data['sort_order'],
                is_active=(i == 0)
            )
            db.session.add(scene)
            scenes.append(scene)
        db.session.commit()
        return scenes
    
    @staticmethod
    def get_scenes(session_id: str) -> List[StudioScene]:
        """Get all scenes for a session, ordered by sort_order."""
        return StudioScene.query\
            .filter_by(session_id=session_id)\
            .order_by(StudioScene.sort_order)\
            .all()
    
    @staticmethod
    def get_scene(scene_id: str) -> Optional[StudioScene]:
        """Get a specific scene by ID."""
        return StudioScene.query.get(scene_id)
    
    @staticmethod
    def get_active_scene(session_id: str) -> Optional[StudioScene]:
        """Get the currently active scene for a session."""
        return StudioScene.query\
            .filter_by(session_id=session_id, is_active=True)\
            .first()
    
    @staticmethod
    def update_scene(scene_id: str, **kwargs) -> Optional[StudioScene]:
        """Update scene properties."""
        scene = StudioScene.query.get(scene_id)
        if not scene:
            return None
        
        allowed_fields = ['name', 'layout_preset', 'overlays', 'intro_media_id',
                         'outro_media_id', 'background_color', 'background_media_id',
                         'sort_order']
        
        for key, value in kwargs.items():
            if key in allowed_fields and hasattr(scene, key):
                setattr(scene, key, value)
        
        scene.updated_at = datetime.now()
        db.session.commit()
        return scene
    
    @staticmethod
    def activate_scene(scene_id: str) -> Optional[StudioScene]:
        """Activate a scene and deactivate all others in the session."""
        scene = StudioScene.query.get(scene_id)
        if not scene:
            return None
        
        StudioScene.query\
            .filter_by(session_id=scene.session_id)\
            .update({'is_active': False})
        
        scene.is_active = True
        scene.updated_at = datetime.now()
        db.session.commit()
        return scene
    
    @staticmethod
    def delete_scene(scene_id: str) -> bool:
        """Delete a scene."""
        scene = StudioScene.query.get(scene_id)
        if not scene:
            return False
        
        was_active = scene.is_active
        session_id = scene.session_id
        
        db.session.delete(scene)
        db.session.commit()
        
        if was_active:
            first_scene = StudioScene.query\
                .filter_by(session_id=session_id)\
                .order_by(StudioScene.sort_order)\
                .first()
            if first_scene:
                first_scene.is_active = True
                db.session.commit()
        
        return True
    
    @staticmethod
    def reorder_scenes(session_id: str, scene_ids: List[str]) -> List[StudioScene]:
        """Reorder scenes by providing an ordered list of scene IDs."""
        for i, scene_id in enumerate(scene_ids):
            scene = StudioScene.query.get(scene_id)
            if scene and scene.session_id == session_id:
                scene.sort_order = i
        db.session.commit()
        return SceneService.get_scenes(session_id)
    
    @staticmethod
    def duplicate_scene(scene_id: str) -> Optional[StudioScene]:
        """Duplicate an existing scene."""
        original = StudioScene.query.get(scene_id)
        if not original:
            return None
        
        return SceneService.create_scene(
            session_id=original.session_id,
            user_id=original.user_id,
            name=f"{original.name} (Copy)",
            layout_preset=original.layout_preset,
            overlays=original.overlays.copy() if original.overlays else {},
            intro_media_id=original.intro_media_id,
            outro_media_id=original.outro_media_id,
            background_color=original.background_color,
            background_media_id=original.background_media_id
        )
    
    @staticmethod
    def update_overlay(scene_id: str, overlay_type: str, overlay_data: dict) -> Optional[StudioScene]:
        """Update a specific overlay on a scene."""
        scene = StudioScene.query.get(scene_id)
        if not scene:
            return None
        
        if overlay_type not in ['lower_third', 'banner', 'ticker', 'logo_position']:
            return None
        
        overlays = scene.overlays or {}
        overlays[overlay_type] = overlay_data
        scene.overlays = overlays
        scene.updated_at = datetime.now()
        db.session.commit()
        return scene


class BrandKitService:
    """Service for managing Live Studio brand kits."""
    
    @staticmethod
    def get_or_create_default(user_id: str) -> StudioBrandKit:
        """Get the default brand kit or create one if it doesn't exist."""
        brand_kit = StudioBrandKit.query\
            .filter_by(user_id=user_id, is_default=True)\
            .first()
        
        if not brand_kit:
            brand_kit = StudioBrandKit(
                user_id=user_id,
                name='Default Brand',
                is_default=True
            )
            db.session.add(brand_kit)
            db.session.commit()
        
        return brand_kit
    
    @staticmethod
    def create_brand_kit(user_id: str, name: str, **kwargs) -> StudioBrandKit:
        """Create a new brand kit."""
        brand_kit = StudioBrandKit(
            user_id=user_id,
            name=name,
            **kwargs
        )
        db.session.add(brand_kit)
        db.session.commit()
        return brand_kit
    
    @staticmethod
    def get_brand_kits(user_id: str) -> List[StudioBrandKit]:
        """Get all brand kits for a user."""
        return StudioBrandKit.query\
            .filter_by(user_id=user_id)\
            .order_by(StudioBrandKit.is_default.desc(), StudioBrandKit.name)\
            .all()
    
    @staticmethod
    def get_brand_kit(brand_kit_id: str) -> Optional[StudioBrandKit]:
        """Get a specific brand kit."""
        return StudioBrandKit.query.get(brand_kit_id)
    
    @staticmethod
    def update_brand_kit(brand_kit_id: str, **kwargs) -> Optional[StudioBrandKit]:
        """Update brand kit properties."""
        brand_kit = StudioBrandKit.query.get(brand_kit_id)
        if not brand_kit:
            return None
        
        allowed_fields = ['name', 'font_display', 'font_body', 'color_primary',
                         'color_secondary', 'color_accent', 'color_background',
                         'color_text', 'logo_media_id', 'overlay_style']
        
        for key, value in kwargs.items():
            if key in allowed_fields and hasattr(brand_kit, key):
                setattr(brand_kit, key, value)
        
        brand_kit.updated_at = datetime.now()
        db.session.commit()
        return brand_kit
    
    @staticmethod
    def set_default(brand_kit_id: str) -> Optional[StudioBrandKit]:
        """Set a brand kit as the default."""
        brand_kit = StudioBrandKit.query.get(brand_kit_id)
        if not brand_kit:
            return None
        
        StudioBrandKit.query\
            .filter_by(user_id=brand_kit.user_id)\
            .update({'is_default': False})
        
        brand_kit.is_default = True
        db.session.commit()
        return brand_kit
    
    @staticmethod
    def delete_brand_kit(brand_kit_id: str) -> bool:
        """Delete a brand kit (cannot delete default)."""
        brand_kit = StudioBrandKit.query.get(brand_kit_id)
        if not brand_kit or brand_kit.is_default:
            return False
        
        db.session.delete(brand_kit)
        db.session.commit()
        return True
