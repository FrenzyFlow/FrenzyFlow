"""
MediaPipe Face Tracking Module - Upgraded from Haar Cascade
Provides accurate face mesh detection, landmark tracking, and motion-aware reframing
"""

import cv2
import numpy as np
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict
import json


@dataclass
class FaceDetection:
    x: int
    y: int
    width: int
    height: int
    confidence: float
    center_x: int
    center_y: int
    landmarks: Optional[Dict] = None


@dataclass
class FrameAnalysis:
    frame_number: int
    timestamp: float
    faces: List[Dict]
    primary_face_center: Optional[Tuple[int, int]]
    face_count: int
    motion_vector: Optional[Tuple[float, float]]
    suggested_crop_center: Optional[int]


@dataclass
class SafeZone:
    left: float
    right: float
    top: float
    bottom: float


class MediaPipeFaceTracker:
    def __init__(self, min_detection_confidence: float = 0.5, min_tracking_confidence: float = 0.5):
        self.min_detection_confidence = min_detection_confidence
        self.min_tracking_confidence = min_tracking_confidence
        self._face_detection = None
        self._face_mesh = None
        self._initialized = False
        self._use_tasks_api = False
        
        self.safe_zone = SafeZone(left=0.15, right=0.85, top=0.1, bottom=0.9)
        
        self.motion_smoothing = 0.3
        self.last_crop_center = None
    
    def _init_mediapipe(self):
        if self._initialized:
            return
        
        try:
            import mediapipe as mp  # type: ignore
            self.mp = mp
            
            if hasattr(mp, 'solutions'):
                self.mp_face_detection = mp.solutions.face_detection  # type: ignore
                self.mp_face_mesh = mp.solutions.face_mesh  # type: ignore
                self.mp_drawing = mp.solutions.drawing_utils  # type: ignore
                
                self._face_detection = self.mp_face_detection.FaceDetection(
                    model_selection=1,
                    min_detection_confidence=self.min_detection_confidence
                )
                
                self._face_mesh = self.mp_face_mesh.FaceMesh(
                    static_image_mode=False,
                    max_num_faces=4,
                    refine_landmarks=True,
                    min_detection_confidence=self.min_detection_confidence,
                    min_tracking_confidence=self.min_tracking_confidence
                )
                
                self._initialized = True
                print("[MediaPipeFaceTracker] Initialized with solutions API")
            elif hasattr(mp, 'tasks'):
                from mediapipe.tasks import python as mp_tasks
                from mediapipe.tasks.python import vision
                import urllib.request
                import os
                
                detector_model_path = "/tmp/face_detector.tflite"
                landmarker_model_path = "/tmp/face_landmarker.task"
                
                if not os.path.exists(detector_model_path):
                    try:
                        url = "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite"
                        urllib.request.urlretrieve(url, detector_model_path)
                        print(f"[MediaPipeFaceTracker] Downloaded face detector model")
                    except Exception as e:
                        print(f"[MediaPipeFaceTracker] Could not download detector model: {e}")
                        raise ImportError("Could not initialize MediaPipe tasks API")
                
                if not os.path.exists(landmarker_model_path):
                    try:
                        url = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
                        urllib.request.urlretrieve(url, landmarker_model_path)
                        print(f"[MediaPipeFaceTracker] Downloaded face landmarker model")
                    except Exception as e:
                        print(f"[MediaPipeFaceTracker] Could not download landmarker model: {e}")
                
                base_options = mp_tasks.BaseOptions(model_asset_path=detector_model_path)
                options = vision.FaceDetectorOptions(
                    base_options=base_options,
                    min_detection_confidence=self.min_detection_confidence
                )
                self._face_detection = vision.FaceDetector.create_from_options(options)
                
                if os.path.exists(landmarker_model_path):
                    try:
                        landmarker_options = vision.FaceLandmarkerOptions(
                            base_options=mp_tasks.BaseOptions(model_asset_path=landmarker_model_path),
                            num_faces=4,
                            min_face_detection_confidence=self.min_detection_confidence,
                            min_tracking_confidence=self.min_tracking_confidence
                        )
                        self._face_mesh = vision.FaceLandmarker.create_from_options(landmarker_options)
                        print(f"[MediaPipeFaceTracker] Face landmarker initialized")
                    except Exception as e:
                        print(f"[MediaPipeFaceTracker] Face landmarker failed: {e}")
                        self._face_mesh = None
                
                self._use_tasks_api = True
                self._initialized = True
                print("[MediaPipeFaceTracker] Initialized with tasks API")
            else:
                raise ImportError("MediaPipe has neither solutions nor tasks API")
            
        except (ImportError, AttributeError, Exception) as e:
            print(f"[MediaPipeFaceTracker] MediaPipe initialization failed: {e}")
            raise
    
    def detect_faces(self, frame: np.ndarray, use_mesh: bool = False) -> List[FaceDetection]:
        self._init_mediapipe()
        
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        height, width = frame.shape[:2]
        
        faces = []
        
        if use_mesh and self._face_mesh:
            if self._use_tasks_api:
                import mediapipe as mp
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
                results = self._face_mesh.detect(mp_image)
                if results.face_landmarks:
                    for face_landmarks in results.face_landmarks:
                        x_coords = [lm.x * width for lm in face_landmarks]
                        y_coords = [lm.y * height for lm in face_landmarks]
                        
                        x_min = int(min(x_coords))
                        x_max = int(max(x_coords))
                        y_min = int(min(y_coords))
                        y_max = int(max(y_coords))
                        
                        padding = 20
                        x_min = max(0, x_min - padding)
                        y_min = max(0, y_min - padding)
                        x_max = min(width, x_max + padding)
                        y_max = min(height, y_max + padding)
                        
                        key_landmarks = {
                            'nose_tip': (int(face_landmarks[1].x * width), 
                                        int(face_landmarks[1].y * height)),
                            'left_eye': (int(face_landmarks[33].x * width),
                                        int(face_landmarks[33].y * height)),
                            'right_eye': (int(face_landmarks[263].x * width),
                                         int(face_landmarks[263].y * height)),
                            'mouth_center': (int(face_landmarks[13].x * width),
                                            int(face_landmarks[13].y * height))
                        }
                        
                        faces.append(FaceDetection(
                            x=x_min,
                            y=y_min,
                            width=x_max - x_min,
                            height=y_max - y_min,
                            confidence=0.9,
                            center_x=(x_min + x_max) // 2,
                            center_y=(y_min + y_max) // 2,
                            landmarks=key_landmarks
                        ))
            else:
                results = self._face_mesh.process(rgb_frame)
                if results.multi_face_landmarks:
                    for face_landmarks in results.multi_face_landmarks:
                        x_coords = [lm.x * width for lm in face_landmarks.landmark]
                        y_coords = [lm.y * height for lm in face_landmarks.landmark]
                        
                        x_min = int(min(x_coords))
                        x_max = int(max(x_coords))
                        y_min = int(min(y_coords))
                        y_max = int(max(y_coords))
                        
                        padding = 20
                        x_min = max(0, x_min - padding)
                        y_min = max(0, y_min - padding)
                        x_max = min(width, x_max + padding)
                        y_max = min(height, y_max + padding)
                        
                        key_landmarks = {
                            'nose_tip': (int(face_landmarks.landmark[1].x * width), 
                                        int(face_landmarks.landmark[1].y * height)),
                            'left_eye': (int(face_landmarks.landmark[33].x * width),
                                        int(face_landmarks.landmark[33].y * height)),
                            'right_eye': (int(face_landmarks.landmark[263].x * width),
                                         int(face_landmarks.landmark[263].y * height)),
                            'mouth_center': (int(face_landmarks.landmark[13].x * width),
                                            int(face_landmarks.landmark[13].y * height))
                        }
                        
                        faces.append(FaceDetection(
                            x=x_min,
                            y=y_min,
                            width=x_max - x_min,
                            height=y_max - y_min,
                            confidence=0.9,
                            center_x=(x_min + x_max) // 2,
                            center_y=(y_min + y_max) // 2,
                            landmarks=key_landmarks
                        ))
        else:
            if self._face_detection is None:
                return []
            
            if self._use_tasks_api:
                import mediapipe as mp
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
                results = self._face_detection.detect(mp_image)
                if results.detections:
                    for detection in results.detections:
                        bbox = detection.bounding_box
                        
                        x = bbox.origin_x
                        y = bbox.origin_y
                        w = bbox.width
                        h = bbox.height
                        
                        x = max(0, x)
                        y = max(0, y)
                        w = min(w, width - x)
                        h = min(h, height - y)
                        
                        confidence = detection.categories[0].score if detection.categories else 0.5
                        
                        faces.append(FaceDetection(
                            x=x,
                            y=y,
                            width=w,
                            height=h,
                            confidence=confidence,
                            center_x=x + w // 2,
                            center_y=y + h // 2,
                            landmarks=None
                        ))
                return faces
            
            results = self._face_detection.process(rgb_frame)
            if results.detections:
                for detection in results.detections:
                    bbox = detection.location_data.relative_bounding_box
                    
                    x = int(bbox.xmin * width)
                    y = int(bbox.ymin * height)
                    w = int(bbox.width * width)
                    h = int(bbox.height * height)
                    
                    x = max(0, x)
                    y = max(0, y)
                    w = min(w, width - x)
                    h = min(h, height - y)
                    
                    faces.append(FaceDetection(
                        x=x,
                        y=y,
                        width=w,
                        height=h,
                        confidence=detection.score[0] if detection.score else 0.5,
                        center_x=x + w // 2,
                        center_y=y + h // 2,
                        landmarks=None
                    ))
        
        return faces
    
    def get_primary_face(self, faces: List[FaceDetection]) -> Optional[FaceDetection]:
        if not faces:
            return None
        
        return max(faces, key=lambda f: f.width * f.height * f.confidence)
    
    def analyze_video(self, video_path: str, sample_interval: float = 0.5,
                      use_mesh: bool = False) -> List[FrameAnalysis]:
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return []
        
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_interval = max(1, int(fps * sample_interval))
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        
        analyses = []
        frame_count = 0
        prev_center = None
        
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            
            if frame_count % frame_interval == 0:
                try:
                    faces = self.detect_faces(frame, use_mesh=use_mesh)
                    primary_face = self.get_primary_face(faces)
                    
                    primary_center = None
                    motion_vector = None
                    
                    if primary_face:
                        primary_center = (primary_face.center_x, primary_face.center_y)
                        
                        if prev_center:
                            motion_vector = (
                                primary_center[0] - prev_center[0],
                                primary_center[1] - prev_center[1]
                            )
                        
                        prev_center = primary_center
                    
                    suggested_crop = self.calculate_smart_crop_center(
                        primary_center[0] if primary_center else width // 2,
                        width
                    )
                    
                    analyses.append(FrameAnalysis(
                        frame_number=frame_count,
                        timestamp=frame_count / fps,
                        faces=[asdict(f) for f in faces],
                        primary_face_center=primary_center,
                        face_count=len(faces),
                        motion_vector=motion_vector,
                        suggested_crop_center=suggested_crop
                    ))
                except Exception as e:
                    print(f"[MediaPipeFaceTracker] Frame {frame_count} error: {e}")
            
            frame_count += 1
        
        cap.release()
        return analyses
    
    def calculate_smart_crop_center(self, face_center_x: int, frame_width: int) -> int:
        safe_left = int(frame_width * self.safe_zone.left)
        safe_right = int(frame_width * self.safe_zone.right)
        
        target_center = max(safe_left, min(safe_right, face_center_x))
        
        if self.last_crop_center is not None:
            smoothed = int(
                self.last_crop_center * (1 - self.motion_smoothing) +
                target_center * self.motion_smoothing
            )
            self.last_crop_center = smoothed
            return smoothed
        else:
            self.last_crop_center = target_center
            return target_center
    
    def get_reframe_crop_box(self, face_center_x: int, frame_width: int, frame_height: int,
                              target_aspect: str = "9:16") -> Dict:
        aspect_ratios = {
            "9:16": 9 / 16,
            "1:1": 1.0,
            "4:5": 4 / 5,
            "16:9": 16 / 9
        }
        
        ratio = aspect_ratios.get(target_aspect, 9 / 16)
        
        if ratio < 1:
            crop_height = frame_height
            crop_width = int(crop_height * ratio)
        else:
            crop_width = frame_width
            crop_height = int(crop_width / ratio)
        
        crop_width = min(crop_width, frame_width)
        crop_height = min(crop_height, frame_height)
        
        center_x = self.calculate_smart_crop_center(face_center_x, frame_width)
        
        crop_x = center_x - crop_width // 2
        crop_x = max(0, min(crop_x, frame_width - crop_width))
        
        crop_y = (frame_height - crop_height) // 2
        
        return {
            'x': crop_x,
            'y': crop_y,
            'width': crop_width,
            'height': crop_height,
            'center_x': center_x,
            'target_aspect': target_aspect
        }
    
    def generate_reframe_keyframes(self, analyses: List[FrameAnalysis], 
                                    frame_width: int, frame_height: int,
                                    target_aspect: str = "9:16",
                                    keyframe_interval: float = 1.0) -> List[Dict]:
        keyframes = []
        last_keyframe_time = -keyframe_interval
        
        for analysis in analyses:
            if analysis.timestamp - last_keyframe_time >= keyframe_interval:
                if analysis.primary_face_center:
                    crop_box = self.get_reframe_crop_box(
                        analysis.primary_face_center[0],
                        frame_width,
                        frame_height,
                        target_aspect
                    )
                    
                    keyframes.append({
                        'time': analysis.timestamp,
                        'frame': analysis.frame_number,
                        'crop': crop_box,
                        'face_count': analysis.face_count,
                        'motion': analysis.motion_vector
                    })
                    
                    last_keyframe_time = analysis.timestamp
        
        return keyframes
    
    def cleanup(self):
        if self._face_detection:
            self._face_detection.close()
        if self._face_mesh:
            self._face_mesh.close()
        self._initialized = False
    
    def to_json(self, analyses: List[FrameAnalysis]) -> str:
        return json.dumps([asdict(a) for a in analyses], indent=2)
