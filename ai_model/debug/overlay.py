import cv2
import numpy as np
import time
from exercises import (
    Squat, PushUp, Lunge, GluteBridge, Crunch, Plank, SidePlank, ReverseLunge, CalfRaise, LateralRaise, LegRaise, Superman, DumbbellCurl
)
from archive.mountain_climber import MountainClimber
from archive.bicycle_crunch import BicycleCrunch

DRAW_VISIBILITY = 0.40
DISPLAY_CONNECTIONS = (
    (7, 0), (0, 8), (7, 11), (8, 12),
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (25, 27), (24, 26), (26, 28),
    (27, 29), (29, 31), (27, 31),
    (28, 30), (30, 32), (28, 32),
)
DISPLAY_POINTS = sorted({i for edge in DISPLAY_CONNECTIONS for i in edge})

def draw_pose(frame, landmarks, history):
    if not landmarks:
        history.clear()
        return 0
    h, w = frame.shape[:2]
    pixels = {}
    for i in DISPLAY_POINTS:
        p = landmarks[i]
        if not (np.isfinite(p.x) and np.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (p.visibility or 0.0) >= DRAW_VISIBILITY):
            history.pop(i, None)
            continue
        x, y = p.x, p.y
        if i in history:
            px, py = history[i]
            # Не тянем старые координаты за суставом при большом скачке.
            if np.hypot((px - x) * w, (py - y) * h) < 0.12 * h:
                x, y = 0.45 * px + 0.55 * x, 0.45 * py + 0.55 * y
        history[i] = (x, y)
        pixels[i] = (min(w - 1, int(x * w)), min(h - 1, int(y * h)))
    for a, b in DISPLAY_CONNECTIONS:
        if a in pixels and b in pixels:
            cv2.line(frame, pixels[a], pixels[b], (255, 0, 255), 2)
    for pixel in pixels.values():
        cv2.circle(frame, pixel, 4, (0, 255, 0), -1)
    return len(pixels)


def leg_visibility(landmarks, indices):
    return min((landmarks[i].visibility or 0.0) for i in indices)


def draw_workout_overlay(frame, exercise, ex_name, workout_started, detected, display_landmarks, visible_count, model_variant, angle, pushup_warning_until, pushup_posture_warnings, lunge_warning_until, lunge_warnings, bridge_warning_until, bridge_warnings, crunch_warning_until, crunch_warnings, posture_warning_until, posture_warnings):
    # Интерфейс (Счетчик)
    if workout_started:
        cv2.rectangle(frame, (0, 0), (min(frame.shape[1] - 1, 460 if isinstance(exercise, (Squat, PushUp, Lunge, GluteBridge, Crunch, ReverseLunge)) else 400), 80), (0, 0, 0), -1)
        if isinstance(exercise, (Squat, PushUp, Lunge, GluteBridge, Crunch, ReverseLunge)):
            # Стандартный шрифт OpenCV не поддерживает кириллицу.
            quality_label = "Height OK" if isinstance(exercise, (GluteBridge, Crunch)) else "Depth OK"
            cv2.putText(frame, f"Reps: {exercise.counter} | {quality_label}: {exercise.correct_counter}", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 0), 2)
            cv2.putText(frame, f"Good: {exercise.correct_reps} Bad: {exercise.incorrect_reps} "
                        f"N/A: {exercise.unassessed_reps} Err: {exercise.errors}", (10, 65),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 0), 2)
        elif isinstance(exercise, Plank):
            cv2.putText(frame, f"Hold: {exercise.hold_seconds:.1f}s | Err: {exercise.errors}", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.70, (0, 255, 0), 2)
            cv2.putText(frame, f"Good: {exercise.good_seconds:.1f} Bad: {exercise.bad_seconds:.1f} N/A: {exercise.unassessed_seconds:.1f}",
                        (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.49, (0, 255, 0), 2)
        elif isinstance(exercise, SidePlank):
            cv2.putText(frame, f"Hold: {exercise.hold_seconds:.1f}s | Err: {exercise.errors}", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.70, (0, 255, 0), 2)
            cv2.putText(frame, f"Good: {exercise.good_seconds:.1f} Bad: {exercise.bad_seconds:.1f} N/A: {exercise.unassessed_seconds:.1f}",
                        (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.49, (0, 255, 0), 2)
        elif isinstance(exercise, CalfRaise):
            cv2.putText(frame, f"Reps: {exercise.counter} | Height OK: {exercise.correct_counter} | Err: {exercise.errors}",
                        (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (0, 255, 0), 2)
            lift_text = "N/A" if exercise.current_lift is None else f"{exercise.current_lift * 100:.1f}%"
            cv2.putText(frame, f"Lift: {lift_text} | {exercise.stage}", (10, 70),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 0), 2)
        elif isinstance(exercise, LateralRaise):
            cv2.putText(frame, f"Reps: {exercise.counter} | Height OK: {exercise.correct_counter}",
                        (10, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.70, (0, 255, 0), 2)
            cv2.putText(frame, f"Bad: {exercise.incorrect_reps} N/A: {exercise.unassessed_reps} Err: {exercise.errors}",
                        (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 0), 2)
        elif isinstance(exercise, LegRaise):
            cv2.putText(frame, f"Reps: {exercise.counter} | Height OK: {exercise.correct_counter}",
                        (10, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.70, (0, 255, 0), 2)
            cv2.putText(frame, f"Bad: {exercise.incorrect_reps} N/A: {exercise.unassessed_reps} Err: {exercise.errors}",
                        (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 0), 2)
        elif isinstance(exercise, MountainClimber):
            cv2.putText(frame, f"Reps: {exercise.counter} | L: {exercise.side_counts['left']} R: {exercise.side_counts['right']}",
                        (10, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.70, (0, 255, 0), 2)
            cv2.putText(frame, f"Good: {exercise.correct_reps} Bad: {exercise.incorrect_reps} N/A: {exercise.unassessed_reps} Err: {exercise.errors}", (10, 65),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 0), 2)
        elif isinstance(exercise, Superman):
            cv2.putText(frame, f"Reps: {exercise.counter} | L arm: {exercise.side_counts['left']} R: {exercise.side_counts['right']}",
                        (10, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.60, (0, 255, 0), 2)
            cv2.putText(frame, f"Good: {exercise.correct_reps} Bad: {exercise.incorrect_reps} N/A: {exercise.unassessed_reps} Err: {exercise.errors}",
                        (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 0), 2)
        elif isinstance(exercise, DumbbellCurl):
            cv2.putText(frame, f"Reps: {exercise.counter} | Height OK: {exercise.correct_counter}", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)
            cv2.putText(frame, f"Good: {exercise.correct_reps} Bad: {exercise.incorrect_reps} N/A: {exercise.unassessed_reps} Err: {exercise.errors}", (10, 65),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 0), 2)
        elif isinstance(exercise, BicycleCrunch):
            cv2.putText(frame, f"Reps: {exercise.counter} | L: {exercise.side_counts['left']} R: {exercise.side_counts['right']}", (10, 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)
            cv2.putText(frame, f"Good: {exercise.correct_reps} Bad: {exercise.incorrect_reps} N/A: {exercise.unassessed_reps} Err: {exercise.errors}", (10, 65),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 0), 2)
        else:
            cv2.putText(frame, f"{ex_name}: {exercise.counter}", (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2)

    # Диагностика: обнаружение позы отдельно от оценки техники.
    height = frame.shape[0]
    status = f"Pose: {'OK' if detected else 'NOT FOUND'} | Draw: {visible_count}/{len(DISPLAY_POINTS)} | {model_variant}"
    cv2.putText(frame, status, (10, max(20, height - 90)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
    if detected and isinstance(exercise, Squat):
        left = leg_visibility(display_landmarks, (23, 25, 27))
        right = leg_visibility(display_landmarks, (24, 26, 28))
        cv2.putText(frame, f"Leg visibility L: {left:.2f} R: {right:.2f}",
                    (10, max(40, height - 60)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, (0, 255, 255), 2)

    if detected and isinstance(exercise, PushUp):
        left = leg_visibility(display_landmarks, (11, 13, 15))
        right = leg_visibility(display_landmarks, (12, 14, 16))
        cv2.putText(frame, f"Arm visibility L: {left:.2f} R: {right:.2f}",
                    (10, max(40, height - 60)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, (0, 255, 255), 2)
    if (isinstance(exercise, PushUp) and detected and angle is not None
            and exercise.stage == "up" and time.monotonic() < pushup_warning_until):
        for i, warning in enumerate(pushup_posture_warnings):
            cv2.putText(frame, "Last rep: " + warning, (10, max(20, height - 115 - 26 * i)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)

    if (isinstance(exercise, Lunge) and detected and angle is not None
            and exercise.stage == "up" and time.monotonic() < lunge_warning_until):
        for i, warning in enumerate(lunge_warnings):
            cv2.putText(frame, "Last rep: " + warning, (10, max(20, height - 115 - 26 * i)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)

    if (isinstance(exercise, GluteBridge) and detected and angle is not None
            and exercise.stage == "down" and time.monotonic() < bridge_warning_until):
        for i, warning in enumerate(bridge_warnings):
            cv2.putText(frame, "Last rep: " + warning, (10, max(20, height - 115 - 26 * i)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)

    if (isinstance(exercise, Crunch) and detected and angle is not None
            and exercise.stage == "down" and time.monotonic() < crunch_warning_until):
        for i, warning in enumerate(crunch_warnings):
            cv2.putText(frame, "Last rep: " + warning, (10, max(20, height - 115 - 26 * i)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)

    # Предупреждения о корпусе после завершения повторения.
    # Отдельно от предупреждения о глубине и от счетчика.
    if isinstance(exercise, Squat) and time.monotonic() < posture_warning_until:
        for i, warning in enumerate(posture_warnings):
            y = max(20, height - 115 - 26 * i)
            cv2.putText(frame, warning, (10, y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)



def draw_annotations(frame, annotations):
    for args in annotations:
        cv2.putText(frame, *args)


def draw_countdown(frame, remaining):
    h, w, _ = frame.shape
    text = str(remaining)
    font_scale = 5
    thickness = 10
    text_size = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)[0]
    text_x = (w - text_size[0]) // 2
    text_y = (h + text_size[1]) // 2

    cv2.putText(frame, text, (text_x, text_y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, (0, 255, 255), thickness)
    cv2.putText(frame, "Приготовьтесь", (w // 2 - 100, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
