"""
VFX Effects Service - Hollywood & Anime Style Visual Effects
Uses advanced FFmpeg filter chains for cinematic-quality effects.
No external API required - all effects run locally.
"""

import os
import subprocess
import uuid
import math
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field

from services.security_utils import safe_subprocess_run, run_ffmpeg


@dataclass
class VFXConfig:
    """Configuration for VFX effect."""
    intensity: float = 0.7
    duration: Optional[float] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None


VFX_CATEGORIES = {
    "lighting": "Lighting & Glow",
    "energy": "Energy & Impact",
    "motion": "Motion & Camera",
    "color": "Color Grading",
    "distortion": "Distortion",
    "anime": "Anime Style",
    "cinematic": "Cinematic"
}

VFX_PRESETS = {
    "bloom": {
        "name": "Bloom/Glow",
        "description": "Soft cinematic glow on highlights",
        "category": "lighting"
    },
    "light_leak": {
        "name": "Light Leak",
        "description": "Film-style light leaks and flares",
        "category": "lighting"
    },
    "flash_impact": {
        "name": "Flash Impact",
        "description": "White flash for impact moments",
        "category": "lighting"
    },
    "chromatic_aberration": {
        "name": "Chromatic Aberration",
        "description": "RGB color split like cinema lenses",
        "category": "distortion"
    },
    "camera_shake": {
        "name": "Camera Shake",
        "description": "Cinematic handheld shake effect",
        "category": "motion"
    },
    "ground_pound": {
        "name": "Ground Pound",
        "description": "Heavy vertical shake for impacts",
        "category": "motion"
    },
    "punch_zoom": {
        "name": "Punch Zoom",
        "description": "Quick zoom burst for emphasis",
        "category": "motion"
    },
    "motion_blur": {
        "name": "Motion Blur",
        "description": "Temporal blur for fast action",
        "category": "motion"
    },
    "speed_ramp": {
        "name": "Speed Ramp",
        "description": "Fast to slow dramatic effect",
        "category": "motion"
    },
    "teal_orange": {
        "name": "Teal & Orange",
        "description": "Hollywood blockbuster color grade",
        "category": "cinematic"
    },
    "cyberpunk": {
        "name": "Cyberpunk",
        "description": "Neon, bloom, grain, high contrast",
        "category": "cinematic"
    },
    "film_noir": {
        "name": "Film Noir",
        "description": "Dark cinematic with vignette",
        "category": "cinematic"
    },
    "vignette": {
        "name": "Dramatic Vignette",
        "description": "Dark edges for focus",
        "category": "cinematic"
    },
    "film_grain": {
        "name": "Film Grain",
        "description": "Cinematic film texture",
        "category": "cinematic"
    },
    "anamorphic_bars": {
        "name": "Anamorphic Bars",
        "description": "Cinematic letterbox with sharpening",
        "category": "cinematic"
    },
    "anime_cel": {
        "name": "Anime Cel",
        "description": "Bright, flat, punchy anime look",
        "category": "anime"
    },
    "anime_pastel": {
        "name": "Anime Pastel",
        "description": "Soft slice-of-life anime style",
        "category": "anime"
    },
    "anime_dark": {
        "name": "Anime Dark",
        "description": "Cyber noir anime style",
        "category": "anime"
    },
    "anime_impact_flash": {
        "name": "Anime Impact Flash",
        "description": "1-3 frame white flash for hits",
        "category": "anime"
    },
    "anime_shake": {
        "name": "Anime Shake",
        "description": "High frequency shake on impact",
        "category": "anime"
    },
    "anime_punch_zoom": {
        "name": "Anime Punch Zoom",
        "description": "Quick zoom on dramatic moments",
        "category": "anime"
    },
    "edge_pop": {
        "name": "Edge Pop",
        "description": "Illustrated edge emphasis",
        "category": "anime"
    },
    "energy_aura": {
        "name": "Energy Aura",
        "description": "Glowing energy around subject",
        "category": "energy"
    },
    "radial_blur": {
        "name": "Radial Blur",
        "description": "Focus blur from center",
        "category": "distortion"
    }
}


class VFXEffectsService:
    """
    Hollywood & Anime style visual effects using advanced FFmpeg.
    All effects run locally - no external API calls required.
    """
    
    def __init__(self):
        self.output_dir = "static/studio_media/vfx"
        os.makedirs(self.output_dir, exist_ok=True)
    
    def apply_effect(
        self,
        input_path: str,
        output_path: str,
        effect: str,
        config: Optional[VFXConfig] = None
    ) -> Dict[str, Any]:
        """
        Apply a single VFX effect to a video.
        """
        if not os.path.exists(input_path):
            return {"success": False, "error": "Input file not found"}
        
        if effect not in VFX_PRESETS:
            return {"success": False, "error": f"Unknown effect: {effect}"}
        
        config = config or VFXConfig()
        
        filter_chain = self._build_effect_filter(effect, config)
        
        if not filter_chain:
            return {"success": False, "error": "Could not build effect filter"}
        
        if "[" in filter_chain and "]" in filter_chain:
            cmd = [
                "ffmpeg", "-y",
                "-i", input_path,
                "-filter_complex", filter_chain,
                "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                output_path
            ]
        else:
            cmd = [
                "ffmpeg", "-y",
                "-i", input_path,
                "-vf", filter_chain,
                "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                "-c:a", "copy",
                "-movflags", "+faststart",
                output_path
            ]
        
        print(f"[VFX] Applying {effect}")
        print(f"[VFX] Filter: {filter_chain[:200]}...")
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context=f"vfx_{effect}")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return {
                    "success": True,
                    "effect": effect,
                    "preset": VFX_PRESETS[effect],
                    "output_path": output_path
                }
            else:
                error_msg = result.stderr[-800:] if result.stderr else "Unknown error"
                print(f"[VFX] FFmpeg error: {error_msg}")
                return {"success": False, "error": f"FFmpeg failed: {error_msg[:200]}"}
                
        except Exception as e:
            print(f"[VFX] Error: {e}")
            return {"success": False, "error": str(e)}
    
    def apply_effects_chain(
        self,
        input_path: str,
        output_path: str,
        effects: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Apply multiple VFX effects in sequence.
        """
        if not effects:
            return {"success": False, "error": "No effects specified"}
        
        if not os.path.exists(input_path):
            return {"success": False, "error": "Input file not found"}
        
        current_input = input_path
        temp_files = []
        
        try:
            for i, effect_config in enumerate(effects):
                effect_name = effect_config.get("effect")
                if effect_name not in VFX_PRESETS:
                    continue
                
                config = VFXConfig(
                    intensity=effect_config.get("intensity", 0.7),
                    start_time=effect_config.get("start_time"),
                    end_time=effect_config.get("end_time")
                )
                
                if i < len(effects) - 1:
                    temp_output = f"/tmp/vfx_temp_{uuid.uuid4().hex}.mp4"
                    temp_files.append(temp_output)
                else:
                    temp_output = output_path
                
                result = self.apply_effect(current_input, temp_output, effect_name, config)
                
                if not result.get("success"):
                    for tf in temp_files:
                        if os.path.exists(tf):
                            os.remove(tf)
                    return result
                
                current_input = temp_output
            
            for tf in temp_files[:-1] if temp_files else []:
                if os.path.exists(tf):
                    os.remove(tf)
            
            return {
                "success": True,
                "effects_applied": len(effects),
                "output_path": output_path
            }
            
        except Exception as e:
            for tf in temp_files:
                if os.path.exists(tf):
                    os.remove(tf)
            return {"success": False, "error": str(e)}
    
    def _build_effect_filter(self, effect: str, config: VFXConfig) -> Optional[str]:
        """Build FFmpeg filter chain for specific effect using Hollywood/Anime techniques."""
        intensity = config.intensity
        
        if effect == "bloom":
            sigma = int(8 + intensity * 12)
            opacity = 0.25 + intensity * 0.25
            return (
                f"split=2[a][b];"
                f"[b]gblur=sigma={sigma},eq=contrast=1.0:brightness=0.05:saturation=1.1[b2];"
                f"[a][b2]blend=all_mode=screen:all_opacity={opacity}"
            )
        
        elif effect == "light_leak":
            hue_shift = int(20 + intensity * 30)
            opacity = 0.15 + intensity * 0.25
            return (
                f"split=2[a][b];"
                f"[b]gblur=sigma=40,hue=h={hue_shift}:s=1.5,eq=brightness=0.1[leak];"
                f"[a][leak]blend=all_mode=screen:all_opacity={opacity}"
            )
        
        elif effect == "flash_impact":
            brightness = 0.3 + intensity * 0.4
            return f"eq=brightness={brightness}:saturation=0.8"
        
        elif effect == "chromatic_aberration":
            offset = int(2 + intensity * 6)
            return (
                f"split=3[r][g][b];"
                f"[r]lutrgb=r=val:g=0:b=0,geq=r='p(X+{offset},Y)':g='0':b='0'[rr];"
                f"[g]lutrgb=r=0:g=val:b=0[gg];"
                f"[b]lutrgb=r=0:g=0:b=val,geq=r='0':g='0':b='p(X-{offset},Y)'[bb];"
                f"[rr][gg]blend=all_mode=addition[rg];"
                f"[rg][bb]blend=all_mode=addition"
            )
        
        elif effect == "camera_shake":
            amp = 4 + intensity * 8
            freq1 = 8 + intensity * 4
            freq2 = 10 + intensity * 5
            return (
                f"crop=iw-24:ih-24:12+sin(2*PI*t*{freq1})*{amp}:12+cos(2*PI*t*{freq2})*{amp},"
                f"scale=iw+24:ih+24"
            )
        
        elif effect == "ground_pound":
            amp = 6 + intensity * 14
            freq = 15 + intensity * 10
            return (
                f"crop=iw:ih-40:0:20+sin(2*PI*t*{freq})*{amp},"
                f"scale=iw:ih+40"
            )
        
        elif effect == "punch_zoom":
            zoom = 1.0 + intensity * 0.15
            return (
                f"scale=iw*{zoom}:ih*{zoom},"
                f"crop=iw/{zoom}:ih/{zoom}"
            )
        
        elif effect == "motion_blur":
            return "tblend=all_mode=average,framestep=1"
        
        elif effect == "speed_ramp":
            return "setpts=if(lt(N,30),PTS/1.5,PTS)"
        
        elif effect == "teal_orange":
            contrast = 1.05 + intensity * 0.08
            saturation = 1.10 + intensity * 0.15
            return (
                f"eq=contrast={contrast}:saturation={saturation}:brightness=-0.02,"
                f"colorbalance=rs=-0.02:gs=0.00:bs=0.03:rm=0.02:gm=0.00:bm=-0.03"
            )
        
        elif effect == "cyberpunk":
            contrast = 1.08 + intensity * 0.10
            saturation = 1.20 + intensity * 0.20
            sigma = int(8 + intensity * 8)
            grain = int(4 + intensity * 6)
            return (
                f"eq=contrast={contrast}:saturation={saturation}:brightness=-0.02,"
                f"split=2[a][b];"
                f"[b]gblur=sigma={sigma},eq=brightness=0.06:saturation=1.2[b2];"
                f"[a][b2]blend=all_mode=screen:all_opacity=0.25,"
                f"vignette=PI/5,"
                f"noise=alls={grain}:allf=t+u"
            )
        
        elif effect == "film_noir":
            contrast = 1.15 + intensity * 0.15
            return (
                f"eq=contrast={contrast}:saturation=0.3:brightness=-0.05,"
                f"vignette=PI/4"
            )
        
        elif effect == "vignette":
            strength = 4 - intensity * 1.5
            return f"vignette=PI/{strength}"
        
        elif effect == "film_grain":
            grain = int(6 + intensity * 10)
            return f"noise=alls={grain}:allf=t+u"
        
        elif effect == "anamorphic_bars":
            bar_height = 0.10 + intensity * 0.05
            return (
                f"scale=1920:1080,"
                f"pad=1920:1080,"
                f"drawbox=y=0:color=black@1:w=iw:h=ih*{bar_height}:t=fill,"
                f"drawbox=y=ih-ih*{bar_height}:color=black@1:w=iw:h=ih*{bar_height}:t=fill,"
                f"unsharp=5:5:0.7:5:5:0.0"
            )
        
        elif effect == "anime_cel":
            contrast = 1.15 + intensity * 0.08
            saturation = 1.25 + intensity * 0.15
            return (
                f"eq=contrast={contrast}:saturation={saturation}:brightness=0.03,"
                f"gamma=1.05"
            )
        
        elif effect == "anime_pastel":
            saturation = 1.08 + intensity * 0.10
            return (
                f"eq=contrast=1.05:saturation={saturation}:brightness=0.06,"
                f"gamma=1.10"
            )
        
        elif effect == "anime_dark":
            contrast = 1.15 + intensity * 0.10
            saturation = 1.12 + intensity * 0.12
            return (
                f"eq=contrast={contrast}:saturation={saturation}:brightness=-0.05,"
                f"gamma=0.95,"
                f"vignette=PI/6"
            )
        
        elif effect == "anime_impact_flash":
            brightness = 0.35 + intensity * 0.30
            return f"eq=brightness={brightness}:contrast=1.2"
        
        elif effect == "anime_shake":
            amp = 8 + intensity * 12
            freq = 25 + intensity * 15
            return (
                f"crop=iw-40:ih-40:20+sin(2*PI*t*{freq})*{amp}:20+cos(2*PI*t*{freq+4})*{amp},"
                f"scale=iw+40:ih+40"
            )
        
        elif effect == "anime_punch_zoom":
            zoom = 1.08 + intensity * 0.12
            return (
                f"scale=iw*{zoom}:ih*{zoom},"
                f"crop=iw/{zoom}:ih/{zoom}"
            )
        
        elif effect == "edge_pop":
            return (
                f"split=2[a][b];"
                f"[a]eq=contrast=1.15,unsharp=5:5:1.2:5:5:0[sharp];"
                f"[b]edgedetect=low=0.04:high=0.15,negate[edges];"
                f"[sharp][edges]blend=all_mode=multiply:all_opacity=0.15"
            )
        
        elif effect == "energy_aura":
            sigma = int(12 + intensity * 15)
            brightness = 0.08 + intensity * 0.08
            opacity = 0.35 + intensity * 0.25
            return (
                f"split=2[a][b];"
                f"[b]gblur=sigma={sigma},eq=brightness={brightness}:saturation=1.8,"
                f"hue=h=15[glow];"
                f"[a][glow]blend=all_mode=lighten:all_opacity={opacity}"
            )
        
        elif effect == "radial_blur":
            sigma = int(15 + intensity * 20)
            return (
                f"split=2[a][b];"
                f"[a]gblur=sigma={sigma}[blur];"
                f"[b]vignette=PI/3,lutrgb=r=negval:g=negval:b=negval[mask];"
                f"[blur][mask]blend=all_mode=multiply,"
                f"[0:v]blend=all_mode=addition:all_opacity=0.5"
            )
        
        return None
    
    def apply_timed_effect(
        self,
        input_path: str,
        output_path: str,
        effect: str,
        start_time: float,
        end_time: float,
        config: Optional[VFXConfig] = None
    ) -> Dict[str, Any]:
        """
        Apply an effect only during a specific time range using between().
        Perfect for impact moments, hits, and dramatic beats.
        """
        if not os.path.exists(input_path):
            return {"success": False, "error": "Input file not found"}
        
        config = config or VFXConfig()
        intensity = config.intensity
        
        if effect == "flash_impact" or effect == "anime_impact_flash":
            brightness = 0.35 + intensity * 0.35
            filter_chain = f"eq=brightness='if(between(t,{start_time},{end_time}),{brightness},0)'"
        
        elif effect in ["camera_shake", "anime_shake"]:
            amp = 8 + intensity * 12
            freq = 25 + intensity * 15
            filter_chain = (
                f"crop=iw-40:ih-40:"
                f"20+if(between(t,{start_time},{end_time}),sin(2*PI*t*{freq})*{amp},0):"
                f"20+if(between(t,{start_time},{end_time}),cos(2*PI*t*{freq+4})*{amp},0),"
                f"scale=iw+40:ih+40"
            )
        
        elif effect in ["punch_zoom", "anime_punch_zoom"]:
            zoom_amount = 0.10 + intensity * 0.10
            filter_chain = (
                f"scale=iw*(1+{zoom_amount}*between(t,{start_time},{end_time})):"
                f"ih*(1+{zoom_amount}*between(t,{start_time},{end_time})),"
                f"crop=iw:ih"
            )
        
        else:
            return self.apply_effect(input_path, output_path, effect, config)
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        print(f"[VFX] Applying timed {effect} ({start_time:.2f}s - {end_time:.2f}s)")
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context=f"vfx_timed_{effect}")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return {
                    "success": True,
                    "effect": effect,
                    "timed": True,
                    "start": start_time,
                    "end": end_time,
                    "output_path": output_path
                }
            else:
                error_msg = result.stderr[-500:] if result.stderr else "Unknown"
                print(f"[VFX] FFmpeg error: {error_msg}")
                return {"success": False, "error": f"FFmpeg failed: {error_msg[:200]}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def apply_beat_synced_effect(
        self,
        input_path: str,
        output_path: str,
        effect: str,
        beat_times: List[float],
        effect_duration: float = 0.15,
        config: Optional[VFXConfig] = None
    ) -> Dict[str, Any]:
        """
        Apply an effect that triggers on beat times.
        Uses between() expressions for each beat.
        """
        if not os.path.exists(input_path):
            return {"success": False, "error": "Input file not found"}
        
        if not beat_times:
            return {"success": False, "error": "No beat times provided"}
        
        config = config or VFXConfig()
        intensity = config.intensity
        
        beats = beat_times[:40]
        
        if effect in ["flash_impact", "anime_impact_flash"]:
            brightness = 0.35 + intensity * 0.30
            parts = []
            for bt in beats:
                parts.append(f"between(t,{bt:.3f},{bt + effect_duration:.3f})")
            condition = "+".join(parts)
            filter_chain = f"eq=brightness='({condition})*{brightness}'"
        
        elif effect in ["camera_shake", "anime_shake"]:
            amp = 6 + intensity * 10
            freq = 30
            parts = []
            for bt in beats:
                parts.append(f"between(t,{bt:.3f},{bt + effect_duration:.3f})")
            condition = "+".join(parts)
            filter_chain = (
                f"crop=iw-40:ih-40:"
                f"20+({condition})*sin(2*PI*t*{freq})*{amp}:"
                f"20+({condition})*cos(2*PI*t*{freq+5})*{amp},"
                f"scale=iw+40:ih+40"
            )
        
        elif effect in ["punch_zoom", "anime_punch_zoom"]:
            zoom = 0.08 + intensity * 0.08
            parts = []
            for bt in beats:
                parts.append(f"between(t,{bt:.3f},{bt + effect_duration:.3f})")
            condition = "+".join(parts)
            filter_chain = (
                f"scale=iw*(1+({condition})*{zoom}):ih*(1+({condition})*{zoom}),"
                f"crop=iw:ih"
            )
        
        else:
            return self.apply_effect(input_path, output_path, effect, config)
        
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", filter_chain,
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-c:a", "copy",
            "-movflags", "+faststart",
            output_path
        ]
        
        print(f"[VFX] Applying beat-synced {effect} ({len(beats)} beats)")
        
        try:
            result = run_ffmpeg(cmd, timeout=300, context=f"vfx_beat_synced_{effect}")
            
            if result.returncode == 0 and os.path.exists(output_path):
                return {
                    "success": True,
                    "effect": effect,
                    "beats_triggered": len(beats),
                    "output_path": output_path
                }
            else:
                error_msg = result.stderr[-500:] if result.stderr else "Unknown"
                print(f"[VFX] FFmpeg error: {error_msg}")
                return {"success": False, "error": f"FFmpeg failed: {error_msg[:200]}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    @staticmethod
    def get_available_effects() -> Dict[str, Any]:
        """Return all available VFX effects grouped by category."""
        effects_by_category = {}
        
        for effect_id, effect_info in VFX_PRESETS.items():
            category = effect_info.get("category", "other")
            if category not in effects_by_category:
                effects_by_category[category] = {
                    "name": VFX_CATEGORIES.get(category, category),
                    "effects": []
                }
            
            effects_by_category[category]["effects"].append({
                "id": effect_id,
                "name": effect_info["name"],
                "description": effect_info["description"]
            })
        
        return effects_by_category


def get_vfx_presets() -> Dict[str, Any]:
    """Get all VFX presets for API response."""
    return VFX_PRESETS
