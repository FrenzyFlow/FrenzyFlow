"""
Layout Engine for Frenzy Live Studio.
Manages layout presets, auto-layout rules, and slot computation.
"""

LAYOUT_PRESETS = {
    'solo': {
        'name': 'Solo',
        'description': 'Single speaker, full screen',
        'min_participants': 1,
        'max_participants': 1,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 0, 'width': 100, 'height': 100, 
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover', 
                     'safe_margins': {'top': 5, 'bottom': 15, 'left': 5, 'right': 5}, 
                     'z_order': 1}
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 15, 'width': 100, 'height': 70,
                     'aspect_ratio': '9:16', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 20, 'left': 5, 'right': 5},
                     'z_order': 1}
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 0, 'width': 100, 'height': 100,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 5, 'right': 5},
                     'z_order': 1}
                ]
            }
        }
    },
    'pip': {
        'name': 'Picture in Picture',
        'description': 'Main speaker with small overlay',
        'min_participants': 2,
        'max_participants': 2,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 0, 'width': 100, 'height': 100,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 15, 'left': 5, 'right': 30},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 72, 'y': 65, 'width': 25, 'height': 30,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 0, 'width': 100, 'height': 100,
                     'aspect_ratio': '9:16', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 20, 'left': 5, 'right': 5},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 60, 'y': 70, 'width': 35, 'height': 20,
                     'aspect_ratio': '9:16', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 0, 'width': 100, 'height': 100,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 5, 'right': 30},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 70, 'y': 65, 'width': 27, 'height': 27,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            }
        }
    },
    'two_up': {
        'name': 'Two Up',
        'description': 'Side by side speakers',
        'min_participants': 2,
        'max_participants': 2,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 10, 'width': 49, 'height': 80,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 5, 'right': 3},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 51, 'y': 10, 'width': 49, 'height': 80,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 3, 'right': 5},
                     'z_order': 1}
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': 0, 'x': 5, 'y': 20, 'width': 90, 'height': 28,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 3, 'bottom': 3, 'left': 3, 'right': 3},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 5, 'y': 52, 'width': 90, 'height': 28,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 3, 'bottom': 3, 'left': 3, 'right': 3},
                     'z_order': 1}
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': 0, 'x': 2, 'y': 15, 'width': 47, 'height': 70,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 5, 'left': 3, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 51, 'y': 15, 'width': 47, 'height': 70,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 5, 'left': 2, 'right': 3},
                     'z_order': 1}
                ]
            }
        }
    },
    'three_up': {
        'name': 'Three Up',
        'description': 'Three speakers in a row',
        'min_participants': 3,
        'max_participants': 3,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': 0, 'x': 0, 'y': 20, 'width': 33, 'height': 60,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 3, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 34, 'y': 20, 'width': 33, 'height': 60,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 2, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 2, 'x': 67, 'y': 20, 'width': 33, 'height': 60,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 2, 'right': 3},
                     'z_order': 1}
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': 0, 'x': 5, 'y': 15, 'width': 90, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 3, 'bottom': 2, 'left': 3, 'right': 3},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 5, 'y': 39, 'width': 90, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 3, 'right': 3},
                     'z_order': 1},
                    {'slot_id': 2, 'x': 5, 'y': 63, 'width': 90, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 3, 'left': 3, 'right': 3},
                     'z_order': 1}
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': 0, 'x': 2, 'y': 15, 'width': 31, 'height': 70,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 5, 'left': 2, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 35, 'y': 15, 'width': 31, 'height': 70,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 5, 'left': 2, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 2, 'x': 67, 'y': 15, 'width': 31, 'height': 70,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 5, 'bottom': 5, 'left': 2, 'right': 2},
                     'z_order': 1}
                ]
            }
        }
    },
    'grid_4': {
        'name': 'Grid 4',
        'description': '2x2 grid layout',
        'min_participants': 3,
        'max_participants': 4,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': 0, 'x': 2, 'y': 5, 'width': 47, 'height': 44,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 3, 'bottom': 2, 'left': 3, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 51, 'y': 5, 'width': 47, 'height': 44,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 3, 'bottom': 2, 'left': 2, 'right': 3},
                     'z_order': 1},
                    {'slot_id': 2, 'x': 2, 'y': 51, 'width': 47, 'height': 44,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 3, 'left': 3, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 3, 'x': 51, 'y': 51, 'width': 47, 'height': 44,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 3, 'left': 2, 'right': 3},
                     'z_order': 1}
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': 0, 'x': 5, 'y': 5, 'width': 43, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 52, 'y': 5, 'width': 43, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 2, 'x': 5, 'y': 29, 'width': 43, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 3, 'x': 52, 'y': 29, 'width': 43, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 1}
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': 0, 'x': 2, 'y': 2, 'width': 47, 'height': 47,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 3, 'bottom': 2, 'left': 3, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 1, 'x': 51, 'y': 2, 'width': 47, 'height': 47,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 3, 'bottom': 2, 'left': 2, 'right': 3},
                     'z_order': 1},
                    {'slot_id': 2, 'x': 2, 'y': 51, 'width': 47, 'height': 47,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 3, 'left': 3, 'right': 2},
                     'z_order': 1},
                    {'slot_id': 3, 'x': 51, 'y': 51, 'width': 47, 'height': 47,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 3, 'left': 2, 'right': 3},
                     'z_order': 1}
                ]
            }
        }
    },
    'grid_6': {
        'name': 'Grid 6',
        'description': '2x3 grid layout',
        'min_participants': 5,
        'max_participants': 6,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': i, 'x': 2 + (i % 3) * 32, 'y': 5 + (i // 3) * 46, 
                     'width': 31, 'height': 44,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 1}
                    for i in range(6)
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': i, 'x': 5 + (i % 2) * 47, 'y': 5 + (i // 2) * 17, 
                     'width': 43, 'height': 15,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 1}
                    for i in range(6)
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': i, 'x': 2 + (i % 3) * 33, 'y': 2 + (i // 3) * 50, 
                     'width': 31, 'height': 47,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 1}
                    for i in range(6)
                ]
            }
        }
    },
    'screen_share_speakers': {
        'name': 'Screen Share + Speakers',
        'description': 'Screen share with speaker thumbnails',
        'min_participants': 1,
        'max_participants': 4,
        'requires_screen_share': True,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': 'screen', 'x': 0, 'y': 0, 'width': 75, 'height': 100,
                     'aspect_ratio': '16:9', 'crop_strategy': 'contain',
                     'safe_margins': {'top': 5, 'bottom': 10, 'left': 5, 'right': 5},
                     'z_order': 1, 'is_screen_share': True},
                    {'slot_id': 0, 'x': 77, 'y': 5, 'width': 21, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 1, 'x': 77, 'y': 29, 'width': 21, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 2, 'x': 77, 'y': 53, 'width': 21, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 3, 'x': 77, 'y': 77, 'width': 21, 'height': 22,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': 'screen', 'x': 5, 'y': 10, 'width': 90, 'height': 50,
                     'aspect_ratio': '16:9', 'crop_strategy': 'contain',
                     'safe_margins': {'top': 3, 'bottom': 3, 'left': 3, 'right': 3},
                     'z_order': 1, 'is_screen_share': True},
                    {'slot_id': 0, 'x': 5, 'y': 65, 'width': 21, 'height': 15,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 1, 'x': 28, 'y': 65, 'width': 21, 'height': 15,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 2, 'x': 51, 'y': 65, 'width': 21, 'height': 15,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 3, 'x': 74, 'y': 65, 'width': 21, 'height': 15,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': 'screen', 'x': 5, 'y': 5, 'width': 90, 'height': 55,
                     'aspect_ratio': '16:9', 'crop_strategy': 'contain',
                     'safe_margins': {'top': 3, 'bottom': 3, 'left': 3, 'right': 3},
                     'z_order': 1, 'is_screen_share': True},
                    {'slot_id': 0, 'x': 5, 'y': 65, 'width': 21, 'height': 30,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 1, 'x': 28, 'y': 65, 'width': 21, 'height': 30,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 2, 'x': 51, 'y': 65, 'width': 21, 'height': 30,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2},
                    {'slot_id': 3, 'x': 74, 'y': 65, 'width': 21, 'height': 30,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            }
        }
    },
    'screen_share_full': {
        'name': 'Screen Share Full',
        'description': 'Full screen share with small speaker thumbnail',
        'min_participants': 1,
        'max_participants': 1,
        'requires_screen_share': True,
        'variants': {
            '16:9': {
                'slots': [
                    {'slot_id': 'screen', 'x': 0, 'y': 0, 'width': 100, 'height': 100,
                     'aspect_ratio': '16:9', 'crop_strategy': 'contain',
                     'safe_margins': {'top': 5, 'bottom': 15, 'left': 5, 'right': 25},
                     'z_order': 1, 'is_screen_share': True},
                    {'slot_id': 0, 'x': 75, 'y': 70, 'width': 23, 'height': 27,
                     'aspect_ratio': '16:9', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            },
            '9:16': {
                'slots': [
                    {'slot_id': 'screen', 'x': 0, 'y': 5, 'width': 100, 'height': 60,
                     'aspect_ratio': '16:9', 'crop_strategy': 'contain',
                     'safe_margins': {'top': 3, 'bottom': 3, 'left': 3, 'right': 3},
                     'z_order': 1, 'is_screen_share': True},
                    {'slot_id': 0, 'x': 60, 'y': 70, 'width': 35, 'height': 25,
                     'aspect_ratio': '9:16', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            },
            '1:1': {
                'slots': [
                    {'slot_id': 'screen', 'x': 0, 'y': 5, 'width': 100, 'height': 65,
                     'aspect_ratio': '16:9', 'crop_strategy': 'contain',
                     'safe_margins': {'top': 3, 'bottom': 3, 'left': 3, 'right': 3},
                     'z_order': 1, 'is_screen_share': True},
                    {'slot_id': 0, 'x': 70, 'y': 72, 'width': 27, 'height': 25,
                     'aspect_ratio': '1:1', 'crop_strategy': 'cover',
                     'safe_margins': {'top': 2, 'bottom': 2, 'left': 2, 'right': 2},
                     'z_order': 2}
                ]
            }
        }
    }
}


class LayoutEngine:
    """
    Computes optimal layout based on participants, screen share state, and overrides.
    """
    
    @staticmethod
    def get_all_presets():
        """Return all available layout presets."""
        return {
            key: {
                'id': key,
                'name': preset['name'],
                'description': preset['description'],
                'minParticipants': preset['min_participants'],
                'maxParticipants': preset['max_participants'],
                'requiresScreenShare': preset.get('requires_screen_share', False)
            }
            for key, preset in LAYOUT_PRESETS.items()
        }
    
    @staticmethod
    def compute_auto_layout(participant_count, screen_share_active=False, 
                           spotlight_id=None, pinned_id=None):
        """
        Determine best layout preset based on current state.
        
        Rules:
        - If screen share is on, prefer screen share layouts
        - If spotlight is set, keep spotlight dominant (PiP or Solo)
        - Otherwise, match participant count to appropriate grid
        """
        if screen_share_active:
            if participant_count <= 1:
                return 'screen_share_full'
            return 'screen_share_speakers'
        
        if spotlight_id or pinned_id:
            if participant_count <= 1:
                return 'solo'
            return 'pip'
        
        if participant_count <= 1:
            return 'solo'
        elif participant_count == 2:
            return 'two_up'
        elif participant_count == 3:
            return 'three_up'
        elif participant_count <= 4:
            return 'grid_4'
        else:
            return 'grid_6'
    
    @staticmethod
    def get_preset_slots(preset_id, aspect_ratio='16:9'):
        """Get slot configuration for a preset and aspect ratio."""
        preset = LAYOUT_PRESETS.get(preset_id)
        if not preset:
            return None
        
        variant = preset['variants'].get(aspect_ratio)
        if not variant:
            variant = preset['variants'].get('16:9', {})
        
        return variant.get('slots', [])
    
    @staticmethod
    def assign_participants_to_slots(participants, preset_id, aspect_ratio='16:9',
                                    spotlight_id=None, pinned_id=None, 
                                    screen_share_participant_id=None):
        """
        Assign participants to layout slots.
        Returns list of slot assignments with participant IDs.
        
        Priority:
        1. Spotlight participant gets primary slot
        2. Pinned participant gets primary slot (if no spotlight)
        3. Other participants fill remaining slots in order
        """
        slots = LayoutEngine.get_preset_slots(preset_id, aspect_ratio)
        if not slots:
            return []
        
        speaker_slots = [s for s in slots if not s.get('is_screen_share')]
        screen_slot = next((s for s in slots if s.get('is_screen_share')), None)
        
        assignments = []
        assigned_ids = set()
        
        if screen_slot and screen_share_participant_id:
            assignments.append({
                **screen_slot,
                'participantId': screen_share_participant_id,
                'type': 'screen_share'
            })
        
        priority_id = spotlight_id or pinned_id
        if priority_id and priority_id in [p.get('id') for p in participants]:
            if speaker_slots:
                assignments.append({
                    **speaker_slots[0],
                    'participantId': priority_id,
                    'type': 'spotlight' if spotlight_id else 'pinned'
                })
                assigned_ids.add(priority_id)
                speaker_slots = speaker_slots[1:]
        
        remaining_participants = [p for p in participants if p.get('id') not in assigned_ids]
        for i, participant in enumerate(remaining_participants):
            if i >= len(speaker_slots):
                break
            assignments.append({
                **speaker_slots[i],
                'participantId': participant.get('id'),
                'type': 'speaker'
            })
        
        return sorted(assignments, key=lambda x: x.get('z_order', 0))
    
    @staticmethod
    def compute_layout(session_id, participants=None, layout=None):
        """
        Main entry point: compute full layout for a session.
        Returns updated layout data including preset, slots, and assignments.
        """
        from models import SessionParticipant, StageLayout, db
        
        if layout is None:
            layout = StageLayout.query.filter_by(session_id=session_id).first()
        
        if participants is None:
            participants = SessionParticipant.query.filter_by(
                session_id=session_id,
                state='onstage'
            ).order_by(SessionParticipant.stage_position).all()
            participants = [p.to_dict() for p in participants]
        
        if layout is None:
            return None
        
        auto_layout = layout.auto_layout_enabled
        current_preset = layout.layout_preset
        aspect_ratio = layout.active_aspect_ratio or '16:9'
        
        if auto_layout or current_preset == 'auto':
            current_preset = LayoutEngine.compute_auto_layout(
                len(participants),
                layout.screen_share_active,
                layout.spotlight_participant_id,
                layout.pinned_participant_id
            )
        
        slots = LayoutEngine.get_preset_slots(current_preset, aspect_ratio)
        
        assignments = LayoutEngine.assign_participants_to_slots(
            participants,
            current_preset,
            aspect_ratio,
            layout.spotlight_participant_id,
            layout.pinned_participant_id,
            layout.screen_share_participant_id
        )
        
        layout.layout_preset = current_preset
        layout.slots = assignments
        layout.layout_type = current_preset
        
        db.session.commit()
        
        return {
            'preset': current_preset,
            'aspectRatio': aspect_ratio,
            'autoLayoutEnabled': auto_layout,
            'slots': assignments,
            'participantCount': len(participants),
            'screenShareActive': layout.screen_share_active
        }
