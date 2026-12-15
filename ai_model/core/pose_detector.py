"""MediaPipe adapter; accepts BGR frames, owns no camera or UI."""
import os
import time
import urllib.request
from pathlib import Path


class PoseDetector:
    def __init__(self, model_variant="full", models_dir=None):
        if model_variant not in ("full", "lite"):
            raise ValueError("model_variant must be full or lite")
        import mediapipe as mp
        self.mp = mp
        self.model_variant = model_variant
        models_dir = Path(models_dir) if models_dir is not None else Path(__file__).resolve().parent.parent / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        pose_model_path = str(models_dir / f"pose_landmarker_{model_variant}.task")
        if not os.path.exists(pose_model_path):
            print(f"Скачиваем MediaPipe Pose {model_variant} (один раз)...")
            urllib.request.urlretrieve(
                f"https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_{model_variant}/float16/1/pose_landmarker_{model_variant}.task",
                pose_model_path + ".part"
            )
            os.replace(pose_model_path + ".part", pose_model_path)

        BaseOptions = mp.tasks.BaseOptions
        VisionRunningMode = mp.tasks.vision.RunningMode
        PoseLandmarker = mp.tasks.vision.PoseLandmarker
        PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions

        options = PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=pose_model_path),
            running_mode=VisionRunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5
        )
        self.landmarker = PoseLandmarker.create_from_options(options)
        self.last_frame_timestamp_ms = -1

    def detect(self, frame):
        import cv2
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb_frame)
        frame_timestamp_ms = max(self.last_frame_timestamp_ms + 1, time.monotonic_ns() // 1_000_000)
        self.last_frame_timestamp_ms = frame_timestamp_ms
        return self.landmarker.detect_for_video(mp_image, frame_timestamp_ms)

    def close(self):
        self.landmarker.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
