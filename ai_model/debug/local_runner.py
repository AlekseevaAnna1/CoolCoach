"""Local development runner. The production backend need not import this package."""
import sys
import time
import math
import cv2
from core.pose_detector import PoseDetector
from core.workout_session import WorkoutSession
from .camera import Camera
from .menu import choose_exercise
from .diagnostics import Diagnostics
from .overlay import draw_pose, draw_countdown, draw_annotations, draw_workout_overlay
from .summary import print_summary
from audio.voice_agent import VoiceCoach


def run_local():
    selected = choose_exercise()
    if selected is None:
        return None
    choice, ex_name, exercise = selected
    model_variant = "lite" if "--lite" in sys.argv else "full"
    diag = Diagnostics()
    session = WorkoutSession(choice, pushup_mode=getattr(exercise,"mode","classic"),
                             posture_enabled=getattr(exercise,"posture_enabled",True))
    # Use the exact instance configured by the menu, including version checks.
    session.exercise = exercise
    display_history = {}
    workout_started = False
    start_time = None
    countdown_duration = 3
    voice_failed = False
    with VoiceCoach(choice) as voice:
        with PoseDetector(model_variant) as detector, Camera() as camera:
            while True:
                frame = camera.read()
                if frame is None:
                    break
                pose = detector.detect(frame)
                detected = bool(pose.pose_landmarks)
                display_landmarks = pose.pose_landmarks[0] if detected else None
                visible_count = draw_pose(frame, display_landmarks, display_history)
                if not workout_started:
                    if start_time is None:
                        start_time = time.monotonic()
                        try:
                            voice.camera()
                        except Exception as exc:
                            voice_failed = True
                            print("[Voice] Отключено:", type(exc).__name__)
                    # Three seconds, monotonic clock; voice starts with countdown.
                    remaining = max(0, math.ceil(countdown_duration - (time.monotonic() - start_time)))
                    if remaining > 0:
                        draw_countdown(frame, remaining)
                    else:
                        workout_started = True
                        session.start()
                angle = None
                if workout_started:
                    h, w = frame.shape[:2]
                    update = session.process_pose(pose, aspect_ratio=w/h)
                    angle = update.angle
                    if not voice_failed:
                        try:
                            voice.observe(update, detected)
                        except Exception as exc:
                            voice_failed = True
                            print("[Voice] Отключено:", type(exc).__name__)
                    draw_annotations(frame, diag.inspect(frame, exercise, pose, update))
                draw_workout_overlay(frame, exercise, ex_name, workout_started, detected, display_landmarks,
                                     visible_count, model_variant, angle, diag.pushup_warning_until,
                                     diag.pushup_posture_warnings, diag.lunge_warning_until, diag.lunge_warnings,
                                     diag.bridge_warning_until, diag.bridge_warnings, diag.crunch_warning_until,
                                     diag.crunch_warnings, diag.posture_warning_until, diag.posture_warnings)
                cv2.imshow('CoolCoach AI', frame)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break
            # Finish before resource release; no countdown time counted.
            if not workout_started:
                session.start()
                result = session.finish(workout_time=0.0)
            else:
                result = session.finish()
        print_summary(exercise, ex_name, result, diag.legraise_printed)
        try:
            voice.finish(result)
        except Exception as exc:
            print("[Voice] Итоги не озвучены:", type(exc).__name__)
        return result
