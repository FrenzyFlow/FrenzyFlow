"""
Caption Style Templates for Viral Clip Generation
Provides 10+ modern caption styles matching popular short-form video aesthetics
"""

from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Tuple
import json


@dataclass
class CaptionStyle:
    name: str
    display_name: str
    font_family: str
    font_size: int
    font_weight: str
    primary_color: str
    secondary_color: str
    background_color: Optional[str]
    background_opacity: float
    outline_color: Optional[str]
    outline_width: int
    shadow_color: Optional[str]
    shadow_offset: Tuple[int, int]
    position: str
    alignment: str
    text_transform: str
    highlight_color: Optional[str]
    highlight_style: str
    animation_type: str
    word_spacing: int
    line_height: float
    max_words_per_line: int
    ass_style_string: str = ""


CAPTION_STYLES: Dict[str, CaptionStyle] = {
    "modern": CaptionStyle(
        name="modern",
        display_name="Modern Clean",
        font_family="Inter",
        font_size=48,
        font_weight="Bold",
        primary_color="#FFFFFF",
        secondary_color="#00D4FF",
        background_color=None,
        background_opacity=0.0,
        outline_color="#000000",
        outline_width=3,
        shadow_color="#000000",
        shadow_offset=(2, 2),
        position="bottom",
        alignment="center",
        text_transform="none",
        highlight_color="#00D4FF",
        highlight_style="word",
        animation_type="pop",
        word_spacing=4,
        line_height=1.2,
        max_words_per_line=6
    ),
    
    "bold_impact": CaptionStyle(
        name="bold_impact",
        display_name="Bold Impact",
        font_family="Impact",
        font_size=56,
        font_weight="Normal",
        primary_color="#FFFFFF",
        secondary_color="#FF0080",
        background_color=None,
        background_opacity=0.0,
        outline_color="#000000",
        outline_width=4,
        shadow_color=None,
        shadow_offset=(0, 0),
        position="center",
        alignment="center",
        text_transform="uppercase",
        highlight_color="#FF0080",
        highlight_style="word",
        animation_type="scale",
        word_spacing=6,
        line_height=1.1,
        max_words_per_line=4
    ),
    
    "neon_glow": CaptionStyle(
        name="neon_glow",
        display_name="Neon Glow",
        font_family="Montserrat",
        font_size=52,
        font_weight="ExtraBold",
        primary_color="#00FF88",
        secondary_color="#FF00FF",
        background_color=None,
        background_opacity=0.0,
        outline_color="#00FF88",
        outline_width=2,
        shadow_color="#00FF88",
        shadow_offset=(0, 0),
        position="bottom",
        alignment="center",
        text_transform="none",
        highlight_color="#FF00FF",
        highlight_style="glow",
        animation_type="pulse",
        word_spacing=4,
        line_height=1.3,
        max_words_per_line=5
    ),
    
    "minimal_box": CaptionStyle(
        name="minimal_box",
        display_name="Minimal Box",
        font_family="Roboto",
        font_size=44,
        font_weight="Medium",
        primary_color="#FFFFFF",
        secondary_color="#FFFFFF",
        background_color="#000000",
        background_opacity=0.8,
        outline_color=None,
        outline_width=0,
        shadow_color=None,
        shadow_offset=(0, 0),
        position="bottom",
        alignment="center",
        text_transform="none",
        highlight_color="#FFD700",
        highlight_style="background",
        animation_type="fade",
        word_spacing=3,
        line_height=1.4,
        max_words_per_line=8
    ),
    
    "karaoke": CaptionStyle(
        name="karaoke",
        display_name="Karaoke Style",
        font_family="Poppins",
        font_size=50,
        font_weight="Bold",
        primary_color="#FFFFFF",
        secondary_color="#FFD700",
        background_color=None,
        background_opacity=0.0,
        outline_color="#000000",
        outline_width=3,
        shadow_color="#000000",
        shadow_offset=(3, 3),
        position="bottom",
        alignment="center",
        text_transform="none",
        highlight_color="#FFD700",
        highlight_style="fill",
        animation_type="wipe",
        word_spacing=4,
        line_height=1.2,
        max_words_per_line=5
    ),
    
    "tiktok_viral": CaptionStyle(
        name="tiktok_viral",
        display_name="TikTok Viral",
        font_family="Proxima Nova",
        font_size=54,
        font_weight="Black",
        primary_color="#FFFFFF",
        secondary_color="#FE2C55",
        background_color=None,
        background_opacity=0.0,
        outline_color="#000000",
        outline_width=4,
        shadow_color=None,
        shadow_offset=(0, 0),
        position="center",
        alignment="center",
        text_transform="none",
        highlight_color="#FE2C55",
        highlight_style="word",
        animation_type="bounce",
        word_spacing=5,
        line_height=1.15,
        max_words_per_line=4
    ),
    
    "youtube_shorts": CaptionStyle(
        name="youtube_shorts",
        display_name="YouTube Shorts",
        font_family="YouTube Sans",
        font_size=48,
        font_weight="Bold",
        primary_color="#FFFFFF",
        secondary_color="#FF0000",
        background_color="#000000",
        background_opacity=0.6,
        outline_color=None,
        outline_width=0,
        shadow_color=None,
        shadow_offset=(0, 0),
        position="bottom",
        alignment="center",
        text_transform="none",
        highlight_color="#FF0000",
        highlight_style="underline",
        animation_type="slide",
        word_spacing=4,
        line_height=1.3,
        max_words_per_line=6
    ),
    
    "instagram_reels": CaptionStyle(
        name="instagram_reels",
        display_name="Instagram Reels",
        font_family="SF Pro Display",
        font_size=46,
        font_weight="Semibold",
        primary_color="#FFFFFF",
        secondary_color="#E1306C",
        background_color=None,
        background_opacity=0.0,
        outline_color="#000000",
        outline_width=2,
        shadow_color="#000000",
        shadow_offset=(1, 1),
        position="bottom",
        alignment="center",
        text_transform="none",
        highlight_color="#E1306C",
        highlight_style="word",
        animation_type="pop",
        word_spacing=3,
        line_height=1.25,
        max_words_per_line=7
    ),
    
    "podcast_style": CaptionStyle(
        name="podcast_style",
        display_name="Podcast Style",
        font_family="Georgia",
        font_size=42,
        font_weight="Bold",
        primary_color="#F5F5F5",
        secondary_color="#4A90D9",
        background_color="#1A1A2E",
        background_opacity=0.9,
        outline_color=None,
        outline_width=0,
        shadow_color=None,
        shadow_offset=(0, 0),
        position="bottom",
        alignment="left",
        text_transform="none",
        highlight_color="#4A90D9",
        highlight_style="word",
        animation_type="typewriter",
        word_spacing=3,
        line_height=1.5,
        max_words_per_line=10
    ),
    
    "gaming": CaptionStyle(
        name="gaming",
        display_name="Gaming Stream",
        font_family="Bebas Neue",
        font_size=58,
        font_weight="Normal",
        primary_color="#00FF00",
        secondary_color="#FF4500",
        background_color=None,
        background_opacity=0.0,
        outline_color="#000000",
        outline_width=5,
        shadow_color="#00FF00",
        shadow_offset=(0, 0),
        position="top",
        alignment="center",
        text_transform="uppercase",
        highlight_color="#FF4500",
        highlight_style="shake",
        animation_type="glitch",
        word_spacing=6,
        line_height=1.0,
        max_words_per_line=3
    ),
    
    "cinematic": CaptionStyle(
        name="cinematic",
        display_name="Cinematic",
        font_family="Playfair Display",
        font_size=44,
        font_weight="Regular",
        primary_color="#FFFFFF",
        secondary_color="#C9A227",
        background_color=None,
        background_opacity=0.0,
        outline_color=None,
        outline_width=0,
        shadow_color="#000000",
        shadow_offset=(2, 2),
        position="bottom",
        alignment="center",
        text_transform="none",
        highlight_color="#C9A227",
        highlight_style="word",
        animation_type="fade",
        word_spacing=5,
        line_height=1.4,
        max_words_per_line=8
    ),
    
    "energetic": CaptionStyle(
        name="energetic",
        display_name="Energetic Pop",
        font_family="Bangers",
        font_size=60,
        font_weight="Normal",
        primary_color="#FFFF00",
        secondary_color="#FF1493",
        background_color=None,
        background_opacity=0.0,
        outline_color="#000000",
        outline_width=4,
        shadow_color="#FF1493",
        shadow_offset=(4, 4),
        position="center",
        alignment="center",
        text_transform="uppercase",
        highlight_color="#FF1493",
        highlight_style="word",
        animation_type="bounce",
        word_spacing=8,
        line_height=1.0,
        max_words_per_line=3
    ),
}


class CaptionStyleManager:
    def __init__(self):
        self.styles = CAPTION_STYLES
        self.custom_styles: Dict[str, CaptionStyle] = {}
    
    def get_style(self, style_name: str) -> Optional[CaptionStyle]:
        if style_name in self.custom_styles:
            return self.custom_styles[style_name]
        return self.styles.get(style_name)
    
    def get_all_styles(self) -> Dict[str, CaptionStyle]:
        return {**self.styles, **self.custom_styles}
    
    def list_styles(self) -> List[Dict]:
        all_styles = self.get_all_styles()
        return [
            {
                "name": name,
                "display_name": style.display_name,
                "preview": {
                    "font": style.font_family,
                    "color": style.primary_color,
                    "highlight": style.highlight_color,
                    "position": style.position
                }
            }
            for name, style in all_styles.items()
        ]
    
    def add_custom_style(self, name: str, style: CaptionStyle):
        self.custom_styles[name] = style
    
    def generate_ass_style(self, style: CaptionStyle, video_width: int = 1080,
                            video_height: int = 1920) -> str:
        def hex_to_ass(hex_color: str) -> str:
            hex_color = hex_color.lstrip('#')
            r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
            return f"&H00{b:02X}{g:02X}{r:02X}"
        
        primary = hex_to_ass(style.primary_color)
        secondary = hex_to_ass(style.secondary_color) if style.secondary_color else primary
        outline = hex_to_ass(style.outline_color) if style.outline_color else "&H00000000"
        
        if style.background_color:
            bg = hex_to_ass(style.background_color)
            bg_alpha = int((1 - style.background_opacity) * 255)
            back = f"&H{bg_alpha:02X}{bg[4:]}"
        else:
            back = "&H00000000"
        
        alignment = 2
        if style.position == "top":
            alignment = 8
        elif style.position == "center":
            alignment = 5
        
        margin_v = int(video_height * 0.08)
        
        bold = 1 if style.font_weight in ['Bold', 'ExtraBold', 'Black', 'Semibold'] else 0
        italic = 0
        underline = 0
        strikeout = 0
        scale_x = 100
        scale_y = 100
        spacing = style.word_spacing
        angle = 0
        border_style = 1
        outline_width = style.outline_width
        shadow_depth = int(style.shadow_offset[0]) if style.shadow_color else 0
        margin_l = 10
        margin_r = 10
        encoding = 1
        
        return (
            f"Style: {style.name},"
            f"{style.font_family},"
            f"{style.font_size},"
            f"{primary},"
            f"{secondary},"
            f"{outline},"
            f"{back},"
            f"{bold},"
            f"{italic},"
            f"{underline},"
            f"{strikeout},"
            f"{scale_x},"
            f"{scale_y},"
            f"{spacing},"
            f"{angle},"
            f"{border_style},"
            f"{outline_width},"
            f"{shadow_depth},"
            f"{alignment},"
            f"{margin_l},"
            f"{margin_r},"
            f"{margin_v},"
            f"{encoding}"
        )
    
    def generate_ass_header(self, style: CaptionStyle, video_width: int = 1080,
                             video_height: int = 1920) -> str:
        style_line = self.generate_ass_style(style, video_width, video_height)
        
        return f"""[Script Info]
Title: Frenzy Captions
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{style_line}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    
    def format_time_ass(self, seconds: float) -> str:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        centisecs = int((seconds % 1) * 100)
        return f"{hours}:{minutes:02d}:{secs:02d}.{centisecs:02d}"
    
    def generate_caption_line(self, style_name: str, start: float, end: float,
                               text: str, highlighted_word: Optional[str] = None) -> str:
        start_time = self.format_time_ass(start)
        end_time = self.format_time_ass(end)
        
        style = self.get_style(style_name) or self.styles["modern"]
        
        if highlighted_word and style.highlight_color:
            def hex_to_ass(hex_color: str) -> str:
                hex_color = hex_color.lstrip('#')
                r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
                return f"&H00{b:02X}{g:02X}{r:02X}"
            
            highlight = hex_to_ass(style.highlight_color)
            primary = hex_to_ass(style.primary_color)
            
            text = text.replace(
                highlighted_word,
                f"{{\\c{highlight}}}{highlighted_word}{{\\c{primary}}}"
            )
        
        return f"Dialogue: 0,{start_time},{end_time},{style_name},,0,0,0,,{text}"
    
    def to_dict(self, style: CaptionStyle) -> Dict:
        return asdict(style)
    
    def to_json(self, style: CaptionStyle) -> str:
        return json.dumps(self.to_dict(style), indent=2)


def get_style_preview_css(style: CaptionStyle) -> str:
    css = f"""
    .caption-preview-{style.name} {{
        font-family: '{style.font_family}', sans-serif;
        font-size: {style.font_size}px;
        font-weight: {style.font_weight.lower()};
        color: {style.primary_color};
        text-align: {style.alignment};
        text-transform: {style.text_transform};
        letter-spacing: {style.word_spacing}px;
        line-height: {style.line_height};
    """
    
    if style.outline_color and style.outline_width > 0:
        css += f"""
        -webkit-text-stroke: {style.outline_width}px {style.outline_color};
        text-stroke: {style.outline_width}px {style.outline_color};
        """
    
    if style.shadow_color and style.shadow_offset != (0, 0):
        css += f"""
        text-shadow: {style.shadow_offset[0]}px {style.shadow_offset[1]}px 0 {style.shadow_color};
        """
    
    if style.background_color:
        css += f"""
        background-color: {style.background_color};
        opacity: {style.background_opacity};
        padding: 8px 16px;
        border-radius: 4px;
        """
    
    css += "}"
    
    return css
