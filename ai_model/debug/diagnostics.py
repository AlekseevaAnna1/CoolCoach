"""Local diagnostics and exercise annotations, not technique decisions."""
import cv2
import numpy as np
import time
from exercises import (
    Squat, PushUp, Lunge, GluteBridge, Crunch, Plank, SidePlank, ReverseLunge, CalfRaise, LateralRaise, LegRaise, Superman, DumbbellCurl
)
from archive.mountain_climber import MountainClimber
from archive.bicycle_crunch import BicycleCrunch

REP_QUALITY_LABELS = {
    "correct": "без зарегистрированных ошибок (все проверки доступны)",
    "incorrect": "с ошибками",
    "unassessed": "недостаточно данных",
    None: "нет завершенного повторения",
}

def print_legraise_quality(exercise):
    d = exercise.last_finalized
    if d is None:
        return
    for key, label, limit, factor, unit in (
            ("knee", "Оценка коленей", exercise.KNEE_LIMIT, 1, "°"),
            ("pelvis", "Оценка подъёма таза (косвенно поясница)", exercise.PELVIS_RISE, 100, "%")):
        s = d["checks"][key]
        val = "N/A" if s["extreme"] is None else f"{s['extreme']*factor:.1f}{unit}"
        print(f"[{label} {d['number']}] value={val} limit={limit*factor:.1f}{unit} "
              f"valid={s['filtered']}/{s['frames']} run={s['longest']} "
              f"calibrated={d['calibrated']} rejects={s.get('rejects', {})} verdict={s['verdict']}", flush=True)
    print(f"Повторение {d['number']}: итоговая оценка: {REP_QUALITY_LABELS[d['quality']]}", flush=True)

def print_posture(exercise):
    if exercise.last_posture is None:
        return
    parts = []
    for name in ("Lean", "Align"):
        stats = exercise.last_posture[name]
        value = stats["value"]
        result = f"{value:.1f}°" if value is not None else "N/A"
        parts.append(f"{name}={result} ({stats['valid']}/{stats['frames']} кадров; фильтр: {stats['filtered']})")
    print(f"[Корпус, повторение {exercise.counter}] " + " | ".join(parts), flush=True)
    for code, name, value in exercise.posture_events:
        print(f"[Ошибка корпуса] {code}: {name}={value:.1f}°", flush=True)


def reverse_lunge_diagnostic(exercise, landmarks, aspect):
    """Только вывод измерений; не меняет состояние и статистику упражнения."""
    def point(i):
        p = landmarks[i] if i < len(landmarks) else None
        if p is None or not (np.isfinite(p.x) and np.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= exercise.MIN_VISIBILITY):
            return None
        return np.array([p.x * aspect, p.y], dtype=float)

    def fmt(v):
        return "N/A" if v is None else f"{v:.1f}"

    legs, directions = {}, []
    rejected = {}
    for side, indices in exercise.SIDES.items():
        hip, knee, ankle, shoulder, heel, toe = map(point, indices)
        if heel is not None and toe is not None and abs(toe[0] - heel[0]) >= .012:
            directions.append(1 if toe[0] > heel[0] else -1)
        if any(p is None for p in (hip, knee, ankle)):
            rejected[side] = "missing:" + ",".join(name for name, p in (("hip", hip), ("knee", knee), ("ankle", ankle)) if p is None)
            continue
        a, b = hip - knee, ankle - knee
        thigh, shin = np.linalg.norm(a), np.linalg.norm(b)
        if min(thigh, shin) < .015 or not .25 <= thigh / shin <= 4:
            rejected[side] = "leg_geometry"
            continue
        angle = np.degrees(np.arccos(np.clip(np.dot(a, b) / (thigh * shin), -1, 1)))
        lean = None if shoulder is None or np.linalg.norm(shoulder - hip) < .03 else np.degrees(
            np.arctan2(abs(shoulder[0] - hip[0]), hip[1] - shoulder[1]))
        legs[side] = (angle, ankle[0], thigh + shin, lean)
    raw_direction = directions[0] if directions and len(set(directions)) == 1 else None
    direction = exercise.facing
    spread = None
    steps = {"left": None, "right": None}
    if len(legs) == 2:
        scale = max(v[2] for v in legs.values())
        spread = 100 * abs(legs["left"][1] - legs["right"][1]) / scale
        if direction is not None and exercise.base_feet is not None:
            steps = {side: 100 * (v[1] - exercise.base_feet[side]) * direction / scale
                     for side, v in legs.items()}
    knee_text = "/".join(fmt(legs[side][0] if side in legs else None) for side in ("left", "right"))
    lean_text = "/".join(fmt(legs[side][3] if side in legs else None) for side in ("left", "right"))
    # Read-only snapshot of the gates after process(); no exercise state is changed.
    gates = []
    if len(legs) != 2:
        gates.extend(f"{side}:{reason}" for side, reason in rejected.items())
    else:
        together = spread <= 20.0
        straight = all(v[0] >= exercise.FINISH_ANGLE for v in legs.values())
        if exercise.stage == "waiting":
            if not together: gates.append("feet_apart")
            if not straight: gates.append("knees_not_straight")
            if direction is None: gates.append("facing_unconfirmed")
            if not gates: gates.append("standing_confirmation")
        elif exercise.stage == "up":
            if together and straight:
                gates.append("ready")
            elif direction is None or exercise.base_feet is None:
                gates.append("no_reference")
            elif spread < 30.0:
                gates.append("spread_below_30")
            else:
                front = "left" if (legs["left"][1] - legs["right"][1]) * direction > 0 else "right"
                back = "right" if front == "left" else "left"
                if steps[back] > -18.0: gates.append("rear_step_below_18")
                if -steps[back] < abs(steps[front]) + 8.0: gates.append("rear_step_not_dominant")
                if not gates: gates.append("start_confirmation" if min(legs[front][0], legs[back][0]) < exercise.START_ANGLE else "knees_not_bent")
        else:
            if not together: gates.append("feet_apart")
            if not straight: gates.append("knees_not_straight")
            if exercise.angle_history and float(np.median(exercise.angle_history)) < exercise.FINISH_ANGLE:
                gates.append("filtered_front_not_straight")
            if not gates: gates.append("finish_confirmation")
    filtered = float(np.median(exercise.angle_history)) if exercise.angle_history else None
    pending = f"{exercise.pending_stage or '-'}:{exercise.pending_frames}"
    return (f"KneeL/R={knee_text} LeanL/R={lean_text} Spread={fmt(spread)}% "
            f"StepL/R={fmt(steps['left'])}/{fmt(steps['right'])}% "
            f"Facing={direction if direction is not None else 'N/A'} "
            f"RawFacing={raw_direction if raw_direction is not None else 'N/A'} "
            f"Gap={exercise.invalid_since is not None} "
            f"Gate={','.join(gates) or 'OK'} Stand={exercise.standing_frames} "
            f"Pending={pending} FrontFilt={fmt(filtered)} [diag-v2]")


class Diagnostics:
    def __init__(self):
        squat_warning_until = 0.0
        last_reported_rep = 0
        bridge_warning_until = 0.0
        bridge_warnings = []
        legraise_last_state = None
        legraise_last_debug = -2.0
        legraise_printed = 0
        bicycle_warning_until = 0.0
        bicycle_warnings = []
        curl_warning_until = 0.0
        curl_warnings = []
        superman_last_state = None
        superman_last_debug = -2.0
        superman_warning_until = 0.0
        superman_warnings = []
        mountain_last_state = None
        mountain_last_debug = -2.0
        lateral_last_state = None
        lateral_last_debug = -2.0
        reverse_last_state = None
        reverse_last_debug = -1.0
        crunch_last_stage = None
        crunch_last_debug = -2.0
        crunch_warning_until = 0.0
        crunch_warnings = []
        pushup_warning_until = 0.0
        pushup_posture_warnings = []
        lunge_warning_until = 0.0
        lunge_warnings = []
        PUSHUP_POSTURE_LABELS = {
            "pushup_hips_too_high": "Hips too high",
            "pushup_hips_sagging": "Hips sagging",
            "pushup_head_alignment": "Head alignment",
        }
        posture_warning_until = 0.0
        posture_warnings = []
        POSTURE_LABELS = {
            "squat_excessive_lean": "Reduce torso lean",
            "squat_upper_body_alignment": "Keep head aligned",
        }
        self.squat_warning_until = squat_warning_until
        self.last_reported_rep = last_reported_rep
        self.bridge_warning_until = bridge_warning_until
        self.bridge_warnings = bridge_warnings
        self.legraise_last_state = legraise_last_state
        self.legraise_last_debug = legraise_last_debug
        self.legraise_printed = legraise_printed
        self.bicycle_warning_until = bicycle_warning_until
        self.bicycle_warnings = bicycle_warnings
        self.curl_warning_until = curl_warning_until
        self.curl_warnings = curl_warnings
        self.superman_last_state = superman_last_state
        self.superman_last_debug = superman_last_debug
        self.superman_warning_until = superman_warning_until
        self.superman_warnings = superman_warnings
        self.mountain_last_state = mountain_last_state
        self.mountain_last_debug = mountain_last_debug
        self.lateral_last_state = lateral_last_state
        self.lateral_last_debug = lateral_last_debug
        self.reverse_last_state = reverse_last_state
        self.reverse_last_debug = reverse_last_debug
        self.crunch_last_stage = crunch_last_stage
        self.crunch_last_debug = crunch_last_debug
        self.crunch_warning_until = crunch_warning_until
        self.crunch_warnings = crunch_warnings
        self.pushup_warning_until = pushup_warning_until
        self.pushup_posture_warnings = pushup_posture_warnings
        self.lunge_warning_until = lunge_warning_until
        self.lunge_warnings = lunge_warnings
        self.PUSHUP_POSTURE_LABELS = PUSHUP_POSTURE_LABELS
        self.posture_warning_until = posture_warning_until
        self.posture_warnings = posture_warnings
        self.POSTURE_LABELS = POSTURE_LABELS

    def inspect(self, frame, exercise, pose, update):
        """Return text drawing commands; print the old detailed diagnostics."""
        annotations = []
        def annotate(*args):
            annotations.append(args)
        result = pose
        workout_started = True
        current_workout_time = update.workout_time
        angle = update.angle
        h, w = frame.shape[:2]
        squat_warning_until = self.squat_warning_until
        last_reported_rep = self.last_reported_rep
        bridge_warning_until = self.bridge_warning_until
        bridge_warnings = self.bridge_warnings
        legraise_last_state = self.legraise_last_state
        legraise_last_debug = self.legraise_last_debug
        legraise_printed = self.legraise_printed
        bicycle_warning_until = self.bicycle_warning_until
        bicycle_warnings = self.bicycle_warnings
        curl_warning_until = self.curl_warning_until
        curl_warnings = self.curl_warnings
        superman_last_state = self.superman_last_state
        superman_last_debug = self.superman_last_debug
        superman_warning_until = self.superman_warning_until
        superman_warnings = self.superman_warnings
        mountain_last_state = self.mountain_last_state
        mountain_last_debug = self.mountain_last_debug
        lateral_last_state = self.lateral_last_state
        lateral_last_debug = self.lateral_last_debug
        reverse_last_state = self.reverse_last_state
        reverse_last_debug = self.reverse_last_debug
        crunch_last_stage = self.crunch_last_stage
        crunch_last_debug = self.crunch_last_debug
        crunch_warning_until = self.crunch_warning_until
        crunch_warnings = self.crunch_warnings
        pushup_warning_until = self.pushup_warning_until
        pushup_posture_warnings = self.pushup_posture_warnings
        lunge_warning_until = self.lunge_warning_until
        lunge_warnings = self.lunge_warnings
        PUSHUP_POSTURE_LABELS = self.PUSHUP_POSTURE_LABELS
        posture_warning_until = self.posture_warning_until
        posture_warnings = self.posture_warnings
        POSTURE_LABELS = self.POSTURE_LABELS
        if workout_started and not result.pose_landmarks:
            if isinstance(exercise, Squat):
                pass
                pass
                annotate( "Tracking lost - stand up", (10, 110),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
            elif isinstance(exercise, Plank):
                pass
                pass
                annotate( exercise.status, (10, 110),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, SidePlank):
                pass
                pass
                annotate( exercise.status, (10, 110),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, LateralRaise):
                debug_time = current_workout_time
                pass
                pass
                annotate( exercise.status, (10, 145),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != lateral_last_state or debug_time - lateral_last_debug >= 1.0:
                    print(f"[Разведение гантелей] t={debug_time:.1f} stage={exercise.stage} "
                          f"Pose=N/A count={exercise.counter} status={exercise.status}", flush=True)
                    lateral_last_state, lateral_last_debug = state, debug_time
            elif isinstance(exercise, LegRaise):
                debug_time = current_workout_time
                pass
                pass
                annotate( exercise.status, (10, 145),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != legraise_last_state or debug_time - legraise_last_debug >= 1.0:
                    print(f"[Подъёмы ног] t={debug_time:.1f} stage={exercise.stage} "
                          f"Pose=N/A count={exercise.counter} status={exercise.status}", flush=True)
                    legraise_last_state, legraise_last_debug = state, debug_time
                if exercise.finalized_counter > legraise_printed:
                    print_legraise_quality(exercise)
                    legraise_printed = exercise.finalized_counter
            elif isinstance(exercise, MountainClimber):
                debug_time = current_workout_time
                pass
                pass
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != mountain_last_state or debug_time - mountain_last_debug >= 1.0:
                    print(f"[Скалолаз] t={debug_time:.1f} stage={exercise.stage} Pose=N/A "
                          f"count={exercise.counter} status={exercise.status}", flush=True)
                    mountain_last_state, mountain_last_debug = state, debug_time
                annotate( exercise.status, (10, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, Superman):
                debug_time = current_workout_time
                pass
                pass
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != superman_last_state or debug_time - superman_last_debug >= 1.0:
                    print(f"[Супермен] t={debug_time:.1f} stage={exercise.stage} Pose=N/A count={exercise.counter} status={exercise.status}", flush=True)
                    superman_last_state, superman_last_debug = state, debug_time
                annotate( exercise.status, (10, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, DumbbellCurl):
                debug_time = current_workout_time
                pass
                pass
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != exercise.last_debug_state or debug_time - exercise.last_debug_time >= 1.0:
                    print(f"[Сгибание рук] t={debug_time:.1f} stage={exercise.stage} Pose=N/A count={exercise.counter} status={exercise.status}", flush=True)
                    exercise.last_debug_state, exercise.last_debug_time = state, debug_time
                annotate( exercise.status, (10, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, BicycleCrunch):
                debug_time = current_workout_time
                pass
                pass
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != exercise.last_debug_state or debug_time - exercise.last_debug_time >= 1.0:
                    print(f"[Велосипед] t={debug_time:.1f} stage={exercise.stage} Pose=N/A count={exercise.counter} status={exercise.status}", flush=True)
                    exercise.last_debug_state, exercise.last_debug_time = state, debug_time
                annotate( exercise.status, (10, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, (PushUp, Lunge, GluteBridge, Crunch, ReverseLunge, CalfRaise)):
                pass
                pass
                annotate( exercise.status, (10, 110),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)
                if isinstance(exercise, ReverseLunge):
                    debug_time = current_workout_time
                    reverse_state = (exercise.stage, exercise.status, exercise.back_side)
                    if reverse_state != reverse_last_state or debug_time - reverse_last_debug >= 1.0:
                        print(f"[Обратные выпады] t={debug_time:.1f} stage={exercise.stage} "
                              f"front={exercise.side} back={exercise.back_side} Pose=N/A "
                              f"count={exercise.counter} status={exercise.status}", flush=True)
                        reverse_last_state = reverse_state
                        reverse_last_debug = debug_time
        if workout_started and result.pose_landmarks:
            raw_landmarks = result.pose_landmarks[0]
            # Передаем landmarks и время в логику
            if isinstance(exercise, Squat):
                h, w = frame.shape[:2]
                reps_before = update.reps_before
                angle = update.angle
                if exercise.counter > reps_before:
                    print_posture(exercise)
                    posture_warnings = [POSTURE_LABELS[code] for code, _, _ in exercise.posture_events]
                    posture_warning_until = time.monotonic() + 2.0
                if angle is None:
                    pass
            elif isinstance(exercise, PushUp):
                h, w = frame.shape[:2]
                angle = update.angle
                if angle is None:
                    pass
                angle_text = f"Elbow: {angle:.1f}" if angle is not None else "Elbow: N/A"
                for y, text in ((110, angle_text),
                                (145, f"Stage: {exercise.stage} | {exercise.mode}"),
                                (180, f"Side: {exercise.side or '-'}"),
                                (215, exercise.status)):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX,
                                0.65, (0, 255, 255), 2)
                if exercise.raw_angle is not None:
                    active_rep = exercise.stage in ("going_down", "down")
                    min_value = exercise.min_angle if active_rep else exercise.last_rep_min
                    low = "-" if min_value is None else f"{min_value:.0f}"
                    min_label = "Min" if active_rep else "Last min"
                    annotate( f"Raw: {exercise.raw_angle:.0f} | {min_label}: {low}",
                                (10, 245), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                if exercise.stage != "up":
                    pushup_warning_until = 0.0
                    pushup_posture_warnings = []
                if exercise.counter != last_reported_rep:
                    pushup_warning_until = 0.0
                    pushup_posture_warnings = [PUSHUP_POSTURE_LABELS[code] for code, _, _ in exercise.posture_events]
                    if "Опуститесь ниже" in exercise.current_errors or pushup_posture_warnings:
                        pushup_warning_until = time.monotonic() + 2.0
                    if "Опуститесь ниже" in exercise.current_errors:
                        pushup_posture_warnings.insert(0, "Too shallow")
                if exercise.counter != last_reported_rep:
                    last_reported_rep = exercise.counter
                    parts = []
                    for name, stats in exercise.last_posture.items():
                        value = stats["value"]
                        unit = "°" if name.startswith("Align") else "%"
                        label = "N/A" if value is None else f"{value:+.1f}{unit}" if unit == "%" else f"{value:.1f}{unit}"
                        parts.append(f"{name}={label} ({stats['valid']}/{stats['frames']} кадров; фильтр: {stats['filtered']})")
                    print(f"[Корпус, повторение {exercise.counter}] " + " | ".join(parts), flush=True)
                    for code, value, limit in exercise.posture_events:
                        unit = "°" if code == "pushup_head_alignment" else "%"
                        print(f"[Ошибка корпуса] {code}: {value:.1f}{unit} (порог {limit:g}{unit})", flush=True)
                    print(f"Повторение {exercise.counter}: "
                          f"минимальный угол локтя {exercise.last_rep_min:.1f}° "
                          f"(raw {exercise.last_rep_raw_min:.1f}°), "
                          f"порог {exercise.DEPTH_ANGLE}°, "
                          f"глубина ОК: {exercise.correct_counter}, "
                          f"ошибок: {exercise.errors}; "
                          f"оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True)
            elif isinstance(exercise, Lunge):
                h, w = frame.shape[:2]
                angle = update.angle
                angle_text = f"Front knee: {angle:.1f}" if angle is not None else "Front knee: N/A"
                for y, text in ((110, angle_text), (145, f"Stage: {exercise.stage}"),
                                (180, f"Front: {exercise.side or '-'}"), (215, exercise.status),
                                (245, f"L: {exercise.side_counts['left']} | R: {exercise.side_counts['right']}")):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
                if exercise.stage != "up":
                    lunge_warning_until = 0.0
                    lunge_warnings = []
                if exercise.counter != last_reported_rep:
                    last_reported_rep = exercise.counter
                    lunge_warnings = list(exercise.current_errors)
                    lunge_warning_until = time.monotonic() + 2.0
                    for name, stats in exercise.last_posture.items():
                        value = "N/A" if stats["value"] is None else f"{stats['value']:.1f}°"
                        print(f"[Техника, повторение {exercise.counter}] {name}={value} "
                              f"({stats['valid']}/{stats['frames']} кадров; фильтр: {stats['filtered']})", flush=True)
                    for code, value, limit in exercise.posture_events:
                        print(f"[Ошибка техники] {code}: {value:.1f}° (порог {limit:g}°)", flush=True)
                    back = "N/A" if exercise.last_back_angle is None else f"{exercise.last_back_angle:.1f}°"
                    lean = "N/A" if exercise.last_lean is None else f"{exercise.last_lean:.1f}°"
                    print(f"Повторение {exercise.counter}: передняя нога {exercise.last_rep_side}, "
                          f"минимальный угол {exercise.last_rep_min:.1f}° (raw {exercise.last_rep_raw_min:.1f}°), "
                          f"порог {exercise.DEPTH_ANGLE}°, заднее колено {back}, наклон корпуса {lean}, "
                          f"глубина ОК: {exercise.correct_counter}, ошибок: {exercise.errors}; "
                          f"оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True)
            elif isinstance(exercise, ReverseLunge):
                h, w = frame.shape[:2]
                angle = update.angle
                reverse_state = (exercise.stage, exercise.status, exercise.back_side)
                if reverse_state != reverse_last_state or current_workout_time - reverse_last_debug >= 1.0:
                    diagnostics = reverse_lunge_diagnostic(exercise, raw_landmarks, w / h)
                    print(f"[Обратные выпады] t={current_workout_time:.1f} stage={exercise.stage} "
                          f"front={exercise.side} back={exercise.back_side} {diagnostics} "
                          f"count={exercise.counter} status={exercise.status}", flush=True)
                    reverse_last_state = reverse_state
                    reverse_last_debug = current_workout_time
                angle_text = f"Front knee: {angle:.1f}" if angle is not None else "Front knee: N/A"
                for y, text in ((110, angle_text), (145, f"Stage: {exercise.stage}"),
                                (180, f"Step back: {exercise.back_side or '-'}"), (215, exercise.status),
                                (245, f"L: {exercise.side_counts['left']} | R: {exercise.side_counts['right']}")):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
                if exercise.counter != last_reported_rep:
                    last_reported_rep = exercise.counter
                    for name, stats in exercise.last_posture.items():
                        value = "N/A" if stats["value"] is None else f"{stats['value']:.1f}°"
                        print(f"[Техника, повторение {exercise.counter}] {name}={value} "
                              f"({stats['valid']}/{stats['frames']} кадров; фильтр: {stats['filtered']}; "
                              f"coverage={stats['coverage']:.0%}; run={stats['violation_run']}; "
                              f"verdict={stats['verdict']})", flush=True)
                    for code, value, limit in exercise.posture_events:
                        print(f"[Ошибка техники] {code}: {value:.1f}° (порог {limit:g}°)", flush=True)
                    back = "N/A" if exercise.last_back_angle is None else f"{exercise.last_back_angle:.1f}°"
                    lean = "N/A" if exercise.last_lean is None else f"{exercise.last_lean:.1f}°"
                    print(f"Повторение {exercise.counter}: шаг назад {exercise.last_rep_side}, передняя нога {exercise.last_rep_front}, "
                          f"минимальный угол {exercise.last_rep_min:.1f}° (raw {exercise.last_rep_raw_min:.1f}°), "
                          f"порог {exercise.DEPTH_ANGLE}°, заднее колено {back}, наклон корпуса {lean}, "
                          f"глубина ОК: {exercise.correct_counter}, ошибок: {exercise.errors}; "
                          f"оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True)
            elif isinstance(exercise, GluteBridge):
                h, w = frame.shape[:2]
                angle = update.angle
                angle_text = f"Hip angle: {angle:.1f}" if angle is not None else "Hip angle: N/A"
                base = "-" if exercise.baseline is None else f"{exercise.baseline:.0f}"
                for y, text in ((110, angle_text), (145, f"Stage: {exercise.stage}"),
                                (180, f"Side: {exercise.side or '-'} | Base: {base}"),
                                (215, exercise.status)):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX,
                                0.6, (0, 255, 255), 2)
                if exercise.stage != "down":
                    bridge_warnings = []
                    bridge_warning_until = 0.0
                if exercise.counter != last_reported_rep:
                    bridge_warnings = list(exercise.current_errors)
                    bridge_warning_until = time.monotonic() + 2.0
                    last_reported_rep = exercise.counter
                    for name, stats in exercise.last_posture.items():
                        unit = "%" if name.startswith("Hip") else "°"
                        value = "N/A" if stats["value"] is None else f"{stats['value']:.1f}{unit}"
                        print(f"[Техника, повторение {exercise.counter}] {name}={value} "
                              f"({stats['valid']}/{stats['frames']} кадров; фильтр: {stats['filtered']})", flush=True)
                    for code, value, unit, limit in exercise.posture_events:
                        print(f"[Ошибка техники] {code}: {value:.1f}{unit} (граница {limit})", flush=True)
                    print(f"Повторение {exercise.counter}: максимальный угол таза {exercise.last_rep_max:.1f}° "
                          f"(raw {exercise.last_rep_raw_max:.1f}°), порог {exercise.HEIGHT_ANGLE}°, "
                          f"высота ОК: {exercise.correct_counter}, ошибок: {exercise.errors}; "
                          f"оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True)
            elif isinstance(exercise, Crunch):
                h, w = frame.shape[:2]
                angle = update.angle
                tilt = "N/A" if angle is None else f"{angle:.1f}"
                rise = "N/A" if exercise.rise is None else f"{exercise.rise:+.1f}"
                base = "N/A" if exercise.baseline is None else f"{exercise.baseline:.1f}"
                hip_angle = "N/A" if exercise.hip_angle is None else f"{exercise.hip_angle:.1f}"
                knee_angle = "N/A" if exercise.knee_angle is None else f"{exercise.knee_angle:.1f}"
                for y, text in ((110, f"Torso tilt: {tilt} | Rise: {rise}"),
                                (145, f"Stage: {exercise.stage} | Base: {base}"),
                                (180, f"Hip: {hip_angle} | Knee: {knee_angle}"), (215, exercise.status)):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
                if exercise.stage != crunch_last_stage or current_workout_time - crunch_last_debug >= 2.0:
                    print(f"[Пресс] t={current_workout_time:.1f} stage={exercise.stage} side={exercise.side} "
                          f"tilt={tilt} rise={rise} base={base} hip={hip_angle} knee={knee_angle} target={exercise.target_rise:.1f} status={exercise.status}", flush=True)
                    crunch_last_stage = exercise.stage
                    crunch_last_debug = current_workout_time
                if exercise.stage != "down":
                    crunch_warnings = []
                    crunch_warning_until = 0.0
                if exercise.counter != last_reported_rep:
                    last_reported_rep = exercise.counter
                    crunch_warnings = list(exercise.current_errors)
                    crunch_warning_until = time.monotonic() + 2.0
                    head_ref = exercise.tech_reference.get("head")
                    head_ref_text = "N/A" if head_ref is None else f"{head_ref:.1f}°"
                    print(f"[Пресс, повторение {exercise.counter}] Head ref={head_ref_text} "
                          f"({exercise.head_reference_status})", flush=True)
                    for name, stats in exercise.last_posture.items():
                        unit = "%" if name in ("Hip shift", "Hip lift", "Foot shift") + exercise.HAND_NAMES else "°"
                        value = "N/A" if stats["value"] is None else f"{stats['value']:.1f}{unit}"
                        print(f"[Техника, повторение {exercise.counter}] {name}={value} "
                              f"({stats['valid']}/{stats['frames']} кадров; фильтр: {stats['filtered']})", flush=True)
                    print(f"Повторение {exercise.counter}: максимальный подъем корпуса {exercise.last_rep_max:.1f}° "
                          f"(raw {exercise.last_rep_raw_max:.1f}°), порог {exercise.target_rise:.1f}°, "
                          f"высота ОК: {exercise.correct_counter}, ошибок: {exercise.errors}; "
                          f"оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True)
            elif isinstance(exercise, Plank):
                h, w = frame.shape[:2]
                angle = update.angle
                hip = "N/A" if exercise.hip_offset is None else f"{exercise.hip_offset:+.1f}%"
                head = "N/A" if exercise.head_align is None else f"{exercise.head_align:.1f}"
                for y, text in ((110, f"Hip offset: {hip} | Head: {head}"),
                                (145, f"Stage: {exercise.stage} | Side: {exercise.side or '-'}"),
                                (180, exercise.status)):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX,
                                0.58, (0, 255, 255), 2)
                for code in exercise.events:
                    print(f"[Ошибка планки] t={current_workout_time:.1f} {code} | Hip={hip} | Head={head}", flush=True)
            elif isinstance(exercise, SidePlank):
                h, w = frame.shape[:2]
                angle = update.angle
                hip = "N/A" if exercise.hip_offset is None else f"{exercise.hip_offset:+.1f}%"
                head = "N/A" if exercise.head_align is None else f"{exercise.head_align:.1f}"
                elbow = "N/A" if exercise.elbow_shift is None else f"{exercise.elbow_shift:.1f}%"
                floor = "N/A" if exercise.floor_clearance is None else f"{exercise.floor_clearance:+.1f}%"
                low = "N/A" if exercise.hip_near_floor is None else str(int(exercise.hip_near_floor))
                ref_value = exercise.floor_reference.get(exercise.side)
                ref = "N/A" if ref_value is None else f"{ref_value:.1f}%"
                drop = "N/A" if exercise.floor_drop is None else f"{exercise.floor_drop:+.1f}pp"
                rel = "N/A" if exercise.relative_sag is None else str(int(exercise.relative_sag))
                for y, text in ((110, f"Hip: {hip} | Head: {head} | Elbow: {elbow}"),
                                (145, f"Stage: {exercise.stage} | Support: {exercise.side or '-'}"),
                                (180, exercise.status),
                                (215, f"L: {exercise.side_seconds['left']:.1f}s | R: {exercise.side_seconds['right']:.1f}s")):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                for code in exercise.events:
                    print(f"[Ошибка боковой планки] t={current_workout_time:.1f} {code} | Hip={hip} | Head={head} | Elbow={elbow} | Floor={floor} | Low={low} | Ref={ref} | Drop={drop} | Rel={rel}", flush=True)
            elif isinstance(exercise, CalfRaise):
                reps_before = update.reps_before
                h, w = frame.shape[:2]
                angle = update.angle
                left = "N/A" if exercise.side_lifts["left"] is None else f"{exercise.side_lifts['left'] * 100:+.1f}%"
                right = "N/A" if exercise.side_lifts["right"] is None else f"{exercise.side_lifts['right'] * 100:+.1f}%"
                lift = "N/A" if exercise.current_lift is None else f"{exercise.current_lift * 100:+.1f}%"
                peak = f"{exercise.peak_lift * 100:.1f}%"
                knee = exercise.current_knee_angle if exercise.stage in ("going_up", "up") else None
                knee_text = "N/A" if knee is None else f"{knee:.1f}"
                lean = exercise.current_lean_angle if exercise.stage in ("going_up", "up") else None
                lean_text = "N/A" if lean is None else f"{lean:.1f}"
                annotate( f"Knee: {knee_text} | Lean: {lean_text}",
                            (10, 215), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (0, 255, 255), 2)
                for y, text in ((110, f"Lift: {lift} | L: {left} | R: {right}"),
                                (145, f"Stage: {exercise.stage} | Peak: {peak}"),
                                (180, exercise.status)):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX,
                                0.58, (0, 255, 255), 2)
                debug_state = (exercise.stage, exercise.status)
                if (debug_state != exercise.last_debug_state
                        or current_workout_time - exercise.last_debug_time >= 1.0):
                    def calf_fmt(v):
                        return "N/A" if v is None else f"{v * 100:+.1f}%"
                    diagnostics = " ".join(
                        f"{s[0].upper()}(ankle={calf_fmt(d.get('ankle'))},body={calf_fmt(d.get('body'))},"
                        f"heel={calf_fmt(d.get('relative'))},shift={calf_fmt(d.get('shift'))},mode={d.get('motion_mode', '-')})"
                        for s, d in exercise.details.items())
                    print(f"[Подъёмы на носки] t={current_workout_time:.1f} "
                          f"stage={exercise.stage} L={left} R={right} "
                          f"lift={lift} peak={peak} target={exercise.TARGET_THRESHOLD * 100:.1f}% "
                          f"side={exercise.side or '-'} refs={','.join(exercise.baselines) or '-'} "
                          f"{diagnostics} knee={knee_text} lean={lean_text} count={exercise.counter} status={exercise.status}", flush=True)
                    exercise.last_debug_state = debug_state
                    exercise.last_debug_time = current_workout_time
                if exercise.counter > reps_before:
                    summary = []
                    for name, stats in exercise.last_rep_diagnostics.items():
                        value = stats["peak"]
                        is_angle = name in ("foot_angle", "ankle_angle")
                        formatted = ("N/A" if value is None else
                                     f"{value:.1f}°" if is_angle else f"{100*value:.1f}%")
                        summary.append(f"{name}={formatted} ({stats['valid']}/{stats['frames']})")
                    print(f"[Амплитуда {exercise.counter}] side={exercise.last_rep_side} " + "; ".join(summary), flush=True)
                    check = exercise.last_height_check
                    print(f"[Оценка высоты {exercise.counter}] mode={check['mode']} "
                          f"height_ok={check['height_ok']} angles_low={check['angles_low']} "
                          f"tolerance_used={check['tolerance_used']} "
                          f"foot_target={exercise.FOOT_ANGLE_TARGET:.1f}° "
                          f"ankle_target={exercise.ANKLE_ANGLE_TARGET:.1f}° "
                          f"missing={check['missing']} verdict={check['verdict']}", flush=True)
                    knee_check = exercise.last_knee_check
                    knee_min = "N/A" if knee_check["minimum"] is None else f"{knee_check['minimum']:.1f}°"
                    print(f"[Оценка коленей {exercise.counter}] min={knee_min} "
                          f"limit={exercise.KNEE_LIMIT:.1f}° valid={knee_check['valid']}/{knee_check['frames']} "
                          f"run={knee_check['run']} verdict={knee_check['verdict']}", flush=True)
                    lean_check = exercise.last_lean_check
                    lean_max = "N/A" if lean_check["maximum"] is None else f"{lean_check['maximum']:.1f}°"
                    print(f"[Оценка наклона {exercise.counter}] max={lean_max} "
                          f"limit={exercise.LEAN_LIMIT:.1f}° valid={lean_check['valid']}/{lean_check['frames']} "
                          f"run={lean_check['run']} verdict={lean_check['verdict']}", flush=True)
                    print(f"Повторение {exercise.counter}: максимальный подъём={exercise.last_rep_max:.1f}% "
                          f"(порог {exercise.TARGET_THRESHOLD * 100:.1f}%), "
                          f"высота ОК: {exercise.correct_counter}; ошибок: {exercise.errors}; "
                          f"оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True)
            elif isinstance(exercise, LateralRaise):
                before = update.reps_before
                h, w = frame.shape[:2]
                world = getattr(result, "pose_world_landmarks", None)
                angle = update.angle
                if angle is None:
                    pass
                def lateral_text(side):
                    row = exercise.details.get(side)
                    return "N/A" if row is None else f"{row[0]:.1f} / wrist={row[1]*100:+.1f}% / elbow={row[2]:.1f} F={row[3]:+.2f} S={row[4]:+.2f}"
                left, right = lateral_text("left"), lateral_text("right")
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != lateral_last_state or current_workout_time - lateral_last_debug >= 1.0:
                    print(f"[Разведение гантелей] t={current_workout_time:.1f} stage={exercise.stage} "
                          f"L={left} R={right} count={exercise.counter} status={exercise.status}", flush=True)
                    lateral_last_state, lateral_last_debug = state, current_workout_time
                for y, text in ((110, f"L: {left}"), (145, f"R: {right}"), (180, exercise.status)):
                    annotate( text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                if exercise.counter > before:
                    d = exercise.last_rep
                    print(f"[Фазы {exercise.counter}] front={d['front_seen']} side={d['side_seen']} "
                          f"front_height={d['front_height']} side_height={d['side_height']} "
                          f"side_before_front={d['side_before_front']} transition_low={d['transition_low']}", flush=True)
                    print(f"[Оценка высоты {exercise.counter}] maxL={d['peak']['left']:.1f}° "
                          f"maxR={d['peak']['right']:.1f}° target={exercise.TARGET_ANGLE:.1f}° "
                          f"wristL={d['wrist']['left']*100:+.1f}% wristR={d['wrist']['right']*100:+.1f}% "
                          f"elbowMinL={d['elbow']['left']:.1f}° elbowMinR={d['elbow']['right']:.1f}° "
                          f"valid={d['valid']}/{d['frames']} missing={d['missing']} "
                          f"duration={d['duration']:.2f}s verdict={d['phase_verdict']}", flush=True)
                    def tech_value(key, scale=1, unit="°"):
                        value = d[key]
                        return "N/A" if value is None else f"{value * scale:.1f}{unit}"
                    asym = d["technique"]["asymmetry"]
                    high = d["technique"]["too_high"]
                    print(f"[Оценка асимметрии {exercise.counter}] diff={tech_value('angle_diff')} "
                          f"wrist_diff={tech_value('wrist_diff', 100, '%')} "
                          f"limit={exercise.ASYMMETRY_LIMIT:.1f}° wrist_limit={exercise.WRIST_DIFF_LIMIT*100:.1f}% "
                          f"active={d['tech_valid']} valid={d['valid']}/{d['frames']} run={asym['run']} verdict={asym['verdict']}", flush=True)
                    print(f"[Оценка чрезмерной высоты {exercise.counter}] max={tech_value('high_angle')} "
                          f"wrist_above={tech_value('wrist_above', 100, '%')} "
                          f"limit={exercise.HIGH_LIMIT:.1f}° wrist_limit={exercise.WRIST_HIGH_LIMIT*100:.1f}% "
                          f"active={d['tech_valid']} valid={d['valid']}/{d['frames']} run={high['run']} verdict={high['verdict']}", flush=True)
                    for key, label in (("elbows_bent", "Оценка локтей"), ("shoulders_raised", "Оценка плеч")):
                        check = d["technique"][key]
                        def extra_text(side):
                            x = check["sides"][side]
                            def fmt(v, scale, unit):
                                return "N/A" if v is None else f"{v*scale:.1f}{unit}"
                            if key == "elbows_bent":
                                value = "min=" + fmt(x["extreme"], 1, "°")
                            else:
                                value = "gap_drop=" + fmt(x["extreme"], 100, "%") + " rise=" + fmt(x["rise"], 100, "%")
                            return f"{value} valid={x['valid']}/{x['eligible']} run={x['longest']}"
                        limits = (f"gap_limit={exercise.SHRUG_GAP_DROP*100:.1f}% rise_limit={exercise.SHRUG_SHOULDER_RISE*100:.1f}% "
                                  if key == "shoulders_raised" else "")
                        print(f"[{label} {exercise.counter}] L({extra_text('left')}) R({extra_text('right')}) "
                              f"{limits}refs={','.join(exercise.shrug_reference) or '-'} verdict={check['verdict']}", flush=True)
                    print(f"Повторение {exercise.counter}: высота ОК: {exercise.correct_counter}; "
                          f"ошибок: {exercise.errors}; оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True)
            elif isinstance(exercise, LegRaise):
                before = update.reps_before
                h, w = frame.shape[:2]
                angle = update.angle
                if angle is None:
                    pass
                def leg_value(v):
                    return "N/A" if v is None else f"{v:.1f}"
                def leg_side_text(side):
                    row = exercise.details.get(side)
                    return "N/A" if row is None else f"{row['angle']:.1f}/knee={leg_value(row['knee'])}/tilt={row['tilt']:.1f}"
                left, right = leg_side_text("left"), leg_side_text("right")
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != legraise_last_state or current_workout_time - legraise_last_debug >= 1.0:
                    print(f"[Подъёмы ног] t={current_workout_time:.1f} stage={exercise.stage} "
                          f"side={exercise.side} angle={leg_value(angle)} L={left} R={right} "
                          f"count={exercise.counter} status={exercise.status}", flush=True)
                    legraise_last_state, legraise_last_debug = state, current_workout_time
                annotate( "Pelvis ref: OK" if exercise.reference is not None else "Pelvis ref: N/A - calibrate at start", (10, 180),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.53, (0, 255, 255), 2)
                annotate( f"Leg: {leg_value(angle)} | Side: {exercise.side or '-'}", (10, 110),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.60, (0, 255, 255), 2)
                annotate( exercise.status, (10, 145),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                if exercise.finalized_counter > legraise_printed:
                    print_legraise_quality(exercise)
                    legraise_printed = exercise.finalized_counter
                if exercise.counter > before:
                    d = exercise.last_rep
                    print(f"[Оценка высоты ног {exercise.counter}] side={d['side']} max={d['peak']:.1f}° "
                          f"raw_max={d['raw_peak']:.1f}° target={exercise.TARGET_ANGLE:.1f}° "
                          f"knee_min={leg_value(d['knee_min'])} valid={d['valid']}/{d['frames']} "
                          f"missing={d['missing']} duration={d['duration']:.2f}s verdict={d['verdict']}", flush=True)
                    print(f"Повторение {exercise.counter}: высота ОК: {exercise.correct_counter}; "
                          f"ошибок на данный момент: {exercise.errors}; нижняя точка ещё оценивается", flush=True)
            elif isinstance(exercise, MountainClimber):
                h, w = frame.shape[:2]
                world = getattr(result, "pose_world_landmarks", None)
                angle = update.angle
                def mc_side(side):
                    row = exercise.details.get(side)
                    if row is None:
                        return "N/A(" + exercise.rejects.get(side,"unknown") + ")"
                    c = row['cross']
                    cross = "3D=N/A(" + exercise.world_rejects.get(side,"unknown") + ")" if c is None else f"opp={c['opposite']:.2f} own={c['same']:.2f} cross={c['cross']:+.2f}"
                    advance = row.get("advance")
                    adv = "N/A" if advance is None else f"{advance:.2f}"
                    knee = "N/A" if row["knee"] is None else f"{row['knee']:.1f}"
                    mode = "hip-only" if row["knee"] is None else "full"
                    filtered_hip = row.get("filtered_hip")
                    fh = "N/A" if filtered_hip is None else f"{filtered_hip:.1f}"
                    return f"mode={mode} hip={row['hip']:.1f} knee={knee} tilt={row['tilt']:.1f} forward={row['forward']:+.2f} advance={adv} ref={exercise.legs[side]['reference_source']} filtered_hip={fh} return_ready={row.get('return_ready')} return_run={row.get('return_run', 0)} rescue={row.get('return_rescue',False)} {cross}"
                left, right = mc_side('left'), mc_side('right')
                state = (exercise.stage, exercise.status, exercise.counter,
                         tuple(d['stage'] for d in exercise.legs.values()))
                if state != mountain_last_state or current_workout_time - mountain_last_debug >= 1.0:
                    print(f"[Скалолаз] t={current_workout_time:.1f} stage={exercise.stage} "
                          f"active={exercise.active_side} L={left} R={right} count={exercise.counter} status={exercise.status}", flush=True)
                    mountain_last_state, mountain_last_debug = state, current_workout_time
                annotate( exercise.status, (10, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                for d in exercise.completed:
                    b = d['best']
                    closest = "N/A" if b is None else f"opp={b['opposite']:.3f} own={b['same']:.3f} cross={b['cross']:+.3f}"
                    cross_max = "N/A" if d['cross_max'] is None else f"{d['cross_max']:+.3f}"
                    knee = "N/A" if d["knee_min"] is None else f"{d['knee_min']:.1f}"
                    print(f"[Повторение скалолаза {d['number']}] side={d['side']} "
                          f"hip_min={d['hip_min']:.1f} knee_min={knee} hip_only_frames={d['partial_frames']} "
                          f"duration={d['duration']:.2f}s valid={d['valid']}/{d['frames']} "
                          f"missing={d['missing']} world_valid={d['world_valid']}/{d['frames']} "
                          f"advance_max={d['advance_max']:.3f} ref={d['reference_source']} closest: {closest} cross_max={cross_max} same_side={d['same_side']}", flush=True)
                    names = {"depth":"Глубина подтягивания", "cross":"Перекрёстное движение", "high":"Высокий таз", "low":"Провисание таза"}
                    for key, check in d["technique"].items():
                        info = f"valid={check['valid']}/{check['frames']}"
                        if key == "cross":
                            info += f" good_run={check['good_run']} bad_run={check['bad_run']}"
                        else:
                            info += f" run={check['run']}"
                        if key in ("high","low"):
                            value = check["value"]
                            info += " offset=N/A" if value is None else f" offset={value*100:+.1f}%"
                        print(f"[Скалолаз {d['number']} — {names[key]}] {info} verdict={check['verdict']}", flush=True)
                    print(f"Повторение {d['number']}: оценка: {REP_QUALITY_LABELS[d['quality']]}", flush=True)
            elif isinstance(exercise, Superman):
                h, w = frame.shape[:2]
                before = update.reps_before
                world = getattr(result, "pose_world_landmarks", None)
                angle = update.angle
                def sd_fmt(value):
                    return "N/A" if value is None else f"{value:.1f}"
                def sd_limb(kind, side):
                    row = exercise.details.get((kind, side))
                    if row is None:
                        return "N/A"
                    return f"motion={sd_fmt(row['motion'])}/signed_height={sd_fmt(row['height'])}/prox={sd_fmt(row['proximal_height'])}/end={sd_fmt(row['endpoint_height'])}/{row['mode']}"
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != superman_last_state or current_workout_time - superman_last_debug >= 1.0:
                    print(f"[Супермен] t={current_workout_time:.1f} stage={exercise.stage} "
                          + " ".join(f"{kind}_{side}={sd_limb(kind,side)}" for kind,side in exercise._keys())
                          + f" count={exercise.counter} status={exercise.status}", flush=True)
                    superman_last_state, superman_last_debug = state, current_workout_time
                annotate( exercise.status, (10, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                if exercise.counter > before:
                    d = exercise.last_rep
                    print(f"[Повторение супермена {d['number']}] arm={d['arm']} leg={d['leg']} duration={d['duration']:.2f}s votes={d['votes']}", flush=True)
                    for key, check in d['checks'].items():
                        print(f"[Супермен {d['number']} — {key}] {check}", flush=True)
                    print(f"Повторение {d['number']}: оценка: {REP_QUALITY_LABELS[d['quality']]}", flush=True)
                    superman_warnings = list(exercise.current_errors)
                    superman_warning_until = time.monotonic() + 2.0
                if time.monotonic() < superman_warning_until and not exercise.current_errors:
                    for i, warning in enumerate(superman_warnings):
                        annotate( warning, (10, max(20, h - 115 - 26*i)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, DumbbellCurl):
                h, w = frame.shape[:2]
                before = update.reps_before
                world = getattr(result, "pose_world_landmarks", None)
                angle = update.angle
                def curl_fmt(v):
                    return "N/A" if v is None else f"{v:.1f}"
                def curl_side(side):
                    d = exercise.details.get(side, {})
                    hist = exercise.history[side]
                    filt = float(np.median(hist)) if len(hist)==3 else None
                    return f"2D={curl_fmt(d.get('angle'))}/filtered={curl_fmt(filt)}/3D={curl_fmt(d.get('angle3d'))}/ref3D={curl_fmt(exercise.world_reference[side])}/upper={curl_fmt(d.get('elbow'))}"
                left, right = curl_side("left"), curl_side("right")
                state = (exercise.stage, exercise.status, exercise.counter)
                if state != exercise.last_debug_state or current_workout_time - exercise.last_debug_time >= 1.0:
                    print(f"[Сгибание рук] t={current_workout_time:.1f} stage={exercise.stage} L={left} R={right} tilt={curl_fmt(exercise.torso_tilt)} ref={curl_fmt(exercise.torso_reference)} count={exercise.counter} status={exercise.status}", flush=True)
                    exercise.last_debug_state, exercise.last_debug_time = state, current_workout_time
                for y, label in ((110, f"L: {left}"), (145, f"R: {right}"), (180, exercise.status)):
                    annotate( label, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
                if exercise.counter > before:
                    d = exercise.last_rep
                    print(f"[Сгибание рук {d['number']}] duration={d['duration']:.2f}s missing={d['missing']} owner={d['owner']}", flush=True)
                    for key, check in d['checks'].items():
                        print(f"[Сгибание рук {d['number']} — {key}] {check}", flush=True)
                    print(f"Повторение {d['number']}: оценка: {REP_QUALITY_LABELS[d['quality']]}", flush=True)
                    curl_warnings = list(exercise.current_errors)
                    curl_warning_until = time.monotonic() + 2.0
                if not exercise.current_errors and time.monotonic() < curl_warning_until:
                    for i, warning in enumerate(curl_warnings):
                        annotate( warning, (10, max(20, h-115-26*i)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            elif isinstance(exercise, BicycleCrunch):
                h, w = frame.shape[:2]
                before = update.reps_before
                world = getattr(result, "pose_world_landmarks", None)
                angle = update.angle
                def bike_fmt(side):
                    def pair(v):
                        return "N/A" if v is None else "/".join("N/A" if x is None else f"{x:.1f}" for x in v)
                    d = exercise.details.get(side, {})
                    return f"2D={pair(d.get('2D'))} 3D={pair(d.get('3D'))}"
                left, right = bike_fmt("left"), bike_fmt("right")
                state = (exercise.stage, exercise.status, exercise.counter, exercise.owner)
                if state != exercise.last_debug_state or current_workout_time - exercise.last_debug_time >= 1.0:
                    print(f"[Велосипед] t={current_workout_time:.1f} stage={exercise.stage} owner={exercise.owner} source={exercise.source} L={left} R={right} count={exercise.counter} status={exercise.status}", flush=True)
                    exercise.last_debug_state, exercise.last_debug_time = state, current_workout_time
                for y, label in ((110, f"L hip/knee: {left}"), (145, f"R hip/knee: {right}"), (180, exercise.status)):
                    annotate( label, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
                if exercise.counter > before:
                    d = exercise.last_rep
                    print(f"[Велосипед {d['number']}] side={d['side']} source={d['source']} duration={d['duration']:.2f}s min_hip={d['min_hip']:.1f} missing={d['missing']}", flush=True)
                    for key, check in d['checks'].items():
                        print(f"[Велосипед {d['number']} — {key}] {check}", flush=True)
                    print(f"Повторение {d['number']}: оценка: {REP_QUALITY_LABELS[d['quality']]}", flush=True)
                    bicycle_warnings = list(exercise.current_errors)
                    bicycle_warning_until = time.monotonic() + 2.0
                if not exercise.current_errors and time.monotonic() < bicycle_warning_until:
                    for i, warning in enumerate(bicycle_warnings):
                        annotate( warning, (10, max(20, h-115-26*i)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
            else:
                angle = update.angle

            # Отладка: фактический угол и стадия приседания.
            if isinstance(exercise, Squat):
                angle_text = f"Angle: {angle:.1f}" if angle is not None else "Angle: N/A"
                annotate( angle_text, (10, 110),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
                annotate( f"Stage: {exercise.stage}", (10, 145),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
                annotate( f"Side: {exercise.side or '-'}", (10, 180),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
                annotate( exercise.status, (10, 215),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                if exercise.raw_angle is not None:
                    low = "-" if exercise.min_angle is None else f"{exercise.min_angle:.0f}"
                    annotate( f"Raw: {exercise.raw_angle:.0f} | Min: {low}", (10, 245),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
                if "Сядьте глубже" in exercise.current_errors:
                    squat_warning_until = time.monotonic() + 2.0
                if exercise.counter != last_reported_rep:
                    last_reported_rep = exercise.counter
                    print(
                        f"Повторение {exercise.counter}: "
                        f"минимальный угол {exercise.last_rep_min:.1f}° "
                        f"(raw {exercise.last_rep_raw_min:.1f}°), "
                        f"порог {exercise.DEPTH_ANGLE}°, "
                        f"глубина ОК: {exercise.correct_counter}, "
                        f"ошибок: {exercise.errors}; "
                        f"оценка: {REP_QUALITY_LABELS[exercise.last_rep_quality]}", flush=True
                    )
                if time.monotonic() < squat_warning_until:
                    annotate( "Squat deeper", (10, h - 30),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

            # Ошибки
            if exercise.current_errors and not isinstance(exercise, (Squat, PushUp, Lunge, GluteBridge, Crunch)):
                y_offset = 30
                for err in exercise.current_errors:
                    annotate( err, (10, frame.shape[0] - y_offset), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
                    y_offset += 30

                # LLM и озвучку вернем после проверки упражнений.

        self.squat_warning_until = squat_warning_until
        self.last_reported_rep = last_reported_rep
        self.bridge_warning_until = bridge_warning_until
        self.bridge_warnings = bridge_warnings
        self.legraise_last_state = legraise_last_state
        self.legraise_last_debug = legraise_last_debug
        self.legraise_printed = legraise_printed
        self.bicycle_warning_until = bicycle_warning_until
        self.bicycle_warnings = bicycle_warnings
        self.curl_warning_until = curl_warning_until
        self.curl_warnings = curl_warnings
        self.superman_last_state = superman_last_state
        self.superman_last_debug = superman_last_debug
        self.superman_warning_until = superman_warning_until
        self.superman_warnings = superman_warnings
        self.mountain_last_state = mountain_last_state
        self.mountain_last_debug = mountain_last_debug
        self.lateral_last_state = lateral_last_state
        self.lateral_last_debug = lateral_last_debug
        self.reverse_last_state = reverse_last_state
        self.reverse_last_debug = reverse_last_debug
        self.crunch_last_stage = crunch_last_stage
        self.crunch_last_debug = crunch_last_debug
        self.crunch_warning_until = crunch_warning_until
        self.crunch_warnings = crunch_warnings
        self.pushup_warning_until = pushup_warning_until
        self.pushup_posture_warnings = pushup_posture_warnings
        self.lunge_warning_until = lunge_warning_until
        self.lunge_warnings = lunge_warnings
        self.PUSHUP_POSTURE_LABELS = PUSHUP_POSTURE_LABELS
        self.posture_warning_until = posture_warning_until
        self.posture_warnings = posture_warnings
        self.POSTURE_LABELS = POSTURE_LABELS
        return annotations
