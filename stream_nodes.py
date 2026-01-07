"""
Stream Node Registry

Typed node definitions for stream graph validation.
Each node type has capabilities, config schema, and credit multipliers.
"""

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Any, Set
from enum import Enum
import json


class MediaKind(Enum):
    VIDEO = "video"
    AUDIO = "audio"


class EventKind(Enum):
    CHAT = "chat"
    CAPTIONS = "captions"
    MARKERS = "markers"
    METRICS = "metrics"
    COMMANDS = "commands"


class LatencyClass(Enum):
    ULTRA_LOW = "ultra_low"
    BALANCED = "balanced"
    BUFFERED = "buffered"


class Port(Enum):
    VIDEO_IN = "video_in"
    AUDIO_IN = "audio_in"
    VIDEO_OUT = "video_out"
    AUDIO_OUT = "audio_out"
    EVENTS_IN = "events_in"
    EVENTS_OUT = "events_out"


@dataclass
class NodeTypeDefinition:
    """Definition of a node type in the registry"""
    node_type: str
    category: str
    name: str
    description: str
    
    input_ports: List[str] = field(default_factory=list)
    output_ports: List[str] = field(default_factory=list)
    
    config_schema: Dict[str, Any] = field(default_factory=dict)
    required_config: List[str] = field(default_factory=list)
    
    latency_class: str = "balanced"
    credit_multiplier: float = 1.0
    
    requires_nodes: List[str] = field(default_factory=list)
    incompatible_with: List[str] = field(default_factory=list)
    
    tier_required: str = "free"
    feature_flag: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class StreamNode:
    """Instance of a node in a stream graph"""
    id: str
    type: str
    name: str
    enabled: bool = True
    tags: List[str] = field(default_factory=list)
    config: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class StreamEdge:
    """Connection between nodes in a stream graph"""
    id: str
    from_node_id: str
    from_port: str
    to_node_id: str
    to_port: str
    kind: str
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GraphValidationResult:
    """Result of validating a stream graph"""
    valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    latency_class: str = "balanced"
    estimated_credit_rate: float = 0.0
    required_tier: str = "free"


class StreamNodeRegistry:
    """
    Registry of all available node types.
    Used for graph validation and UI generation.
    """
    
    def __init__(self):
        self._node_types: Dict[str, NodeTypeDefinition] = {}
        self._register_all_nodes()
    
    def _register_all_nodes(self):
        """Register all built-in node types"""
        
        # ========== INPUT NODES ==========
        
        self.register(NodeTypeDefinition(
            node_type="input.camera",
            category="input",
            name="Camera",
            description="Webcam or external camera input",
            output_ports=["video_out", "audio_out"],
            config_schema={
                "device_id": {"type": "string", "optional": True},
                "resolution": {"type": "enum", "values": ["720p", "1080p"]},
                "fps": {"type": "enum", "values": [30, 60]}
            },
            required_config=["resolution", "fps"],
            credit_multiplier=0.0
        ))
        
        self.register(NodeTypeDefinition(
            node_type="input.screen",
            category="input",
            name="Screen Share",
            description="Screen or window capture",
            output_ports=["video_out", "audio_out"],
            config_schema={
                "fps": {"type": "enum", "values": [30, 60]}
            },
            required_config=["fps"],
            credit_multiplier=0.0
        ))
        
        self.register(NodeTypeDefinition(
            node_type="input.rtmp_in",
            category="input",
            name="RTMP Input",
            description="Receive external RTMP stream",
            output_ports=["video_out", "audio_out"],
            config_schema={
                "listen_key": {"type": "string"}
            },
            required_config=["listen_key"],
            tier_required="pro",
            credit_multiplier=0.1
        ))
        
        self.register(NodeTypeDefinition(
            node_type="input.browser_guest",
            category="input",
            name="Browser Guest",
            description="WebRTC guest connection",
            output_ports=["video_out", "audio_out"],
            config_schema={
                "guest_id": {"type": "string"},
                "mode": {"type": "enum", "values": ["webrtc"]}
            },
            required_config=["guest_id"],
            credit_multiplier=0.2
        ))
        
        self.register(NodeTypeDefinition(
            node_type="input.file",
            category="input",
            name="VOD File",
            description="Video file input for VOD processing",
            output_ports=["video_out", "audio_out"],
            config_schema={
                "storage_url": {"type": "string"},
                "duration_sec": {"type": "number"}
            },
            required_config=["storage_url"],
            credit_multiplier=0.0
        ))
        
        # ========== TRANSFORM NODES ==========
        
        self.register(NodeTypeDefinition(
            node_type="xform.mixer",
            category="transform",
            name="Layout Mixer",
            description="Video layout compositor",
            input_ports=["video_in", "audio_in"],
            output_ports=["video_out", "audio_out"],
            config_schema={
                "layout": {"type": "enum", "values": ["solo", "pnp", "grid2", "grid4"]},
                "background": {"type": "string", "optional": True}
            },
            required_config=["layout"],
            credit_multiplier=0.1
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.switcher",
            category="transform",
            name="Scene Switcher",
            description="Switch between scenes/layouts",
            input_ports=["video_in"],
            output_ports=["video_out"],
            config_schema={
                "scenes": {"type": "array"}
            },
            required_config=["scenes"],
            credit_multiplier=0.05
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.audio_mixer",
            category="transform",
            name="Audio Mixer",
            description="Audio mixing with ducking and noise gate",
            input_ports=["audio_in"],
            output_ports=["audio_out"],
            config_schema={
                "ducking": {"type": "boolean"},
                "noise_gate": {"type": "boolean"},
                "target_lufs": {"type": "number"}
            },
            credit_multiplier=0.05
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.encoder",
            category="transform",
            name="Encoder",
            description="Video/audio encoding settings",
            input_ports=["video_in", "audio_in"],
            output_ports=["video_out", "audio_out"],
            config_schema={
                "video_bitrate_kbps": {"type": "number"},
                "keyint_sec": {"type": "number"},
                "codec": {"type": "enum", "values": ["h264"]},
                "audio_kbps": {"type": "number"}
            },
            required_config=["video_bitrate_kbps", "codec"],
            credit_multiplier=0.1
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.delay_buffer",
            category="transform",
            name="Latency Buffer",
            description="Configurable latency mode",
            input_ports=["video_in", "audio_in"],
            output_ports=["video_out", "audio_out"],
            config_schema={
                "mode": {"type": "enum", "values": ["ultra_low", "balanced", "buffered"]},
                "buffer_ms": {"type": "number"}
            },
            required_config=["mode"],
            credit_multiplier=0.0
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.ring_buffer",
            category="transform",
            name="Ring Buffer",
            description="Rolling buffer for live clipping",
            input_ports=["video_in", "audio_in"],
            output_ports=["video_out", "audio_out", "events_out"],
            config_schema={
                "buffer_sec": {"type": "enum", "values": [120, 300, 600]},
                "keyframe_align": {"type": "boolean"}
            },
            required_config=["buffer_sec"],
            latency_class="buffered",
            tier_required="pro",
            credit_multiplier=0.3
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.watermark",
            category="transform",
            name="Watermark",
            description="Add watermark overlay",
            input_ports=["video_in"],
            output_ports=["video_out"],
            config_schema={
                "image_url": {"type": "string"},
                "position": {"type": "enum", "values": ["top_left", "top_right", "bottom_left", "bottom_right"]},
                "opacity": {"type": "number"}
            },
            credit_multiplier=0.05
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.crop_scale",
            category="transform",
            name="Crop & Scale",
            description="Crop and scale video for different aspect ratios",
            input_ports=["video_in"],
            output_ports=["video_out"],
            config_schema={
                "aspect_ratio": {"type": "enum", "values": ["16:9", "9:16", "1:1", "4:5"]},
                "scale_mode": {"type": "enum", "values": ["fit", "fill", "stretch"]}
            },
            credit_multiplier=0.05
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.lower_third",
            category="transform",
            name="Lower Third",
            description="Add lower third graphics overlay",
            input_ports=["video_in"],
            output_ports=["video_out"],
            config_schema={
                "text": {"type": "string"},
                "style": {"type": "enum", "values": ["minimal", "branded", "animated"]},
                "position": {"type": "enum", "values": ["bottom", "top"]}
            },
            credit_multiplier=0.02
        ))
        
        self.register(NodeTypeDefinition(
            node_type="xform.noise_gate",
            category="transform",
            name="Noise Gate",
            description="Remove background noise from audio",
            input_ports=["audio_in"],
            output_ports=["audio_out"],
            config_schema={
                "threshold_db": {"type": "number"},
                "attack_ms": {"type": "number"},
                "release_ms": {"type": "number"}
            },
            credit_multiplier=0.02
        ))
        
        # ========== AI NODES ==========
        
        self.register(NodeTypeDefinition(
            node_type="ai.captions_live",
            category="ai",
            name="Live Captions",
            description="Real-time speech-to-text",
            input_ports=["audio_in"],
            output_ports=["events_out"],
            config_schema={
                "language": {"type": "string"},
                "partials": {"type": "boolean"}
            },
            required_config=["language"],
            latency_class="buffered",
            tier_required="pro",
            credit_multiplier=0.5
        ))
        
        self.register(NodeTypeDefinition(
            node_type="ai.transcribe_vod",
            category="ai",
            name="Transcribe VOD",
            description="Whisper transcription for VOD",
            input_ports=["audio_in"],
            output_ports=["events_out"],
            config_schema={
                "language": {"type": "string"}
            },
            credit_multiplier=0.3
        ))
        
        self.register(NodeTypeDefinition(
            node_type="ai.scene_detect_vod",
            category="ai",
            name="Scene Detection",
            description="Detect scene boundaries",
            input_ports=["video_in"],
            output_ports=["events_out"],
            config_schema={
                "sensitivity": {"type": "number"}
            },
            credit_multiplier=0.2
        ))
        
        self.register(NodeTypeDefinition(
            node_type="ai.clip_candidates",
            category="ai",
            name="Clip Candidates",
            description="Generate clip candidates",
            input_ports=["events_in"],
            output_ports=["events_out"],
            config_schema={
                "platform": {"type": "enum", "values": ["tiktok", "reels", "shorts"]},
                "max_candidates": {"type": "number"}
            },
            credit_multiplier=0.4
        ))
        
        self.register(NodeTypeDefinition(
            node_type="ai.clip_ranker",
            category="ai",
            name="Clip Ranker",
            description="LBC-style clip ranking",
            input_ports=["events_in"],
            output_ports=["events_out"],
            config_schema={
                "model": {"type": "enum", "values": ["lbc"]},
                "top_n": {"type": "number"}
            },
            credit_multiplier=0.3
        ))
        
        self.register(NodeTypeDefinition(
            node_type="ai.subtitle_renderer",
            category="ai",
            name="Subtitle Renderer",
            description="Generate subtitle files",
            input_ports=["events_in"],
            output_ports=["events_out"],
            config_schema={
                "style": {"type": "enum", "values": ["clean", "karaoke", "bold"]},
                "burn_in": {"type": "boolean"}
            },
            credit_multiplier=0.1
        ))
        
        # ========== OUTPUT NODES ==========
        
        self.register(NodeTypeDefinition(
            node_type="output.rtmp_out",
            category="output",
            name="RTMP Output",
            description="Stream to platform via RTMP",
            input_ports=["video_in", "audio_in"],
            config_schema={
                "platform": {"type": "enum", "values": ["youtube", "twitch", "x", "custom"]},
                "rtmp_url": {"type": "string"},
                "stream_key_ref": {"type": "string"}
            },
            required_config=["platform", "rtmp_url", "stream_key_ref"],
            credit_multiplier=0.2
        ))
        
        self.register(NodeTypeDefinition(
            node_type="output.recording",
            category="output",
            name="Recording",
            description="Record to file",
            input_ports=["video_in", "audio_in"],
            config_schema={
                "format": {"type": "enum", "values": ["mp4"]},
                "storage_path": {"type": "string"},
                "split_minutes": {"type": "number", "optional": True}
            },
            required_config=["format", "storage_path"],
            credit_multiplier=0.1
        ))
        
        self.register(NodeTypeDefinition(
            node_type="output.preview_hls",
            category="output",
            name="Preview HLS",
            description="HLS preview stream",
            input_ports=["video_in", "audio_in"],
            config_schema={
                "latency": {"type": "enum", "values": ["low", "normal"]},
                "storage_path": {"type": "string"}
            },
            credit_multiplier=0.05
        ))
        
        self.register(NodeTypeDefinition(
            node_type="output.storage",
            category="output",
            name="Artifact Storage",
            description="Store pipeline artifacts",
            input_ports=["events_in"],
            config_schema={
                "artifact_prefix": {"type": "string"}
            },
            credit_multiplier=0.0
        ))
        
        self.register(NodeTypeDefinition(
            node_type="output.webhook",
            category="output",
            name="Webhook",
            description="Send events to webhook",
            input_ports=["events_in"],
            config_schema={
                "url": {"type": "string"},
                "events": {"type": "array"}
            },
            required_config=["url"],
            tier_required="pro",
            credit_multiplier=0.0
        ))
    
    def register(self, node_def: NodeTypeDefinition):
        """Register a node type"""
        self._node_types[node_def.node_type] = node_def
    
    def get(self, node_type: str) -> Optional[NodeTypeDefinition]:
        """Get a node type definition"""
        return self._node_types.get(node_type)
    
    def get_all(self) -> Dict[str, NodeTypeDefinition]:
        """Get all registered node types"""
        return self._node_types.copy()
    
    def get_by_category(self, category: str) -> List[NodeTypeDefinition]:
        """Get all nodes in a category"""
        return [n for n in self._node_types.values() if n.category == category]
    
    def validate_node(self, node: StreamNode, user_tier: str = "free") -> List[str]:
        """Validate a single node"""
        errors = []
        
        node_def = self.get(node.type)
        if not node_def:
            errors.append(f"Unknown node type: {node.type}")
            return errors
        
        tier_order = ["free", "pro", "agency"]
        if tier_order.index(user_tier) < tier_order.index(node_def.tier_required):
            errors.append(f"Node '{node.type}' requires {node_def.tier_required} tier")
        
        for req in node_def.required_config:
            if req not in node.config:
                errors.append(f"Node '{node.id}' missing required config: {req}")
        
        return errors
    
    def validate_graph(
        self,
        nodes: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
        user_tier: str = "free"
    ) -> GraphValidationResult:
        """Validate a complete stream graph"""
        errors = []
        warnings = []
        latency_classes = set()
        total_credit_rate = 0.0
        required_tier = "free"
        
        tier_order = ["free", "pro", "agency"]
        
        node_ids = set()
        for node_dict in nodes:
            node = StreamNode(**node_dict) if isinstance(node_dict, dict) else node_dict
            node_ids.add(node.id)
            
            node_errors = self.validate_node(node, user_tier)
            errors.extend(node_errors)
            
            node_def = self.get(node.type)
            if node_def:
                latency_classes.add(node_def.latency_class)
                total_credit_rate += node_def.credit_multiplier
                
                if tier_order.index(node_def.tier_required) > tier_order.index(required_tier):
                    required_tier = node_def.tier_required
        
        for edge_dict in edges:
            edge = StreamEdge(**edge_dict) if isinstance(edge_dict, dict) else edge_dict
            
            if edge.from_node_id not in node_ids:
                errors.append(f"Edge '{edge.id}' references unknown source node: {edge.from_node_id}")
            if edge.to_node_id not in node_ids:
                errors.append(f"Edge '{edge.id}' references unknown target node: {edge.to_node_id}")
        
        if "buffered" in latency_classes:
            graph_latency = "buffered"
        elif "balanced" in latency_classes:
            graph_latency = "balanced"
        else:
            graph_latency = "ultra_low"
        
        has_input = any(self.get(n.get('type', '')).category == 'input' 
                       for n in nodes if isinstance(n, dict) and self.get(n.get('type', '')))
        has_output = any(self.get(n.get('type', '')).category == 'output' 
                        for n in nodes if isinstance(n, dict) and self.get(n.get('type', '')))
        
        if not has_input:
            errors.append("Graph must have at least one input node")
        if not has_output:
            errors.append("Graph must have at least one output node")
        
        return GraphValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            latency_class=graph_latency,
            estimated_credit_rate=total_credit_rate,
            required_tier=required_tier
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Export registry as dict"""
        return {
            node_type: node_def.to_dict()
            for node_type, node_def in self._node_types.items()
        }


stream_node_registry = StreamNodeRegistry()
