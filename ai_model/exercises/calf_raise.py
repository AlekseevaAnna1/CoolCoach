import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class CalfRaise(BaseExercise):
    """Подъёмы на носки на ровном полу; фронтальный или боковой ракурс.

    Основной сигнал — вертикальный подъём лодыжки при подъёме тела.
    Пятка/носок — дополнительный сигнал, а не обязательное условие.
    Все расстояния нормируются на длину голени в исходной стойке.
    """
    VERSION = "calfraise-v11"
    LEAN_LIMIT = 12.0
    LEAN_MIN_FILTERED = 5
    LEAN_MIN_COVERAGE = 0.60
    LEAN_CONFIRM_FRAMES = 3
    SHOULDER_POINTS = {"left": 11, "right": 12}
    KNEE_LIMIT = 165.0
    KNEE_MIN_FILTERED = 5
    KNEE_MIN_COVERAGE = 0.60
    KNEE_CONFIRM_FRAMES = 3
    POINT_VISIBILITY = 0.40
    START_THRESHOLD = 0.025
    TARGET_THRESHOLD = 0.18
    HEIGHT_TOLERANCE_MIN = 0.16
    NEAR_FOOT_ANGLE = 20.0
    NEAR_ANKLE_ANGLE = 14.0
    # Экспериментальные пороги по журналам реальной камеры.
    FOOT_ANGLE_TARGET = 38.0
    ANKLE_ANGLE_TARGET = 30.0
    ANGLE_MIN_FILTERED = 5
    ANGLE_MIN_COVERAGE = 0.60
    RETURN_THRESHOLD = 0.018
    MIN_REP_DURATION = 0.25
    LOSS_GRACE = 0.65
    ACTIVE_LOSS_GRACE = 1.8
    RECOVERY_MIN_PEAK = 0.08
    CALIBRATION_SEC = 0.35
    MIN_CALIBRATION_FRAMES = 5
    CONFIRM_FRAMES = 2
    FOOT_POINTS = {"left": (23, 25, 27, 29, 31),
                   "right": (24, 26, 28, 30, 32)}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.last_rep_max = None
        self.last_rep_side = None
        self.last_debug_time = -1.0
        self.last_debug_state = None
        self.last_rep_diagnostics = {}
        self.last_height_check = None
        self.last_knee_check = None
        self.last_lean_check = None
        self._clear_tracking()

    def reset(self):
        self.__init__()

    def _clear_tracking(self):
        self.stage = "calibrating"
        self.status = "Stand flat - calibrating"
        self.baselines = {}
        self.samples = {s: deque(maxlen=30) for s in self.FOOT_POINTS}
        self.history = {s: deque(maxlen=3) for s in self.FOOT_POINTS}
        self.height_history = {s: deque(maxlen=3) for s in self.FOOT_POINTS}
        self.side_lifts = {s: None for s in self.FOOT_POINTS}
        self.details = {s: {} for s in self.FOOT_POINTS}
        self.side = None
        self.current_lift = None
        self.peak_lift = 0.0
        self.rep_start_time = None
        self.last_measurement_time = None
        self.invalid_since = None
        self.pending_side = None
        self.pending_frames = 0
        self.return_frames = 0
        self.rep_missing = False
        self.recovery_pending = False
        self._reset_diagnostics()
        self.current_errors = []

    DIAGNOSTIC_KEYS = ("ankle", "body", "heel", "relative", "foot_angle", "ankle_angle")

    def _reset_diagnostics(self):
        self._diag_frames = 0
        self._diag_history = {k: deque(maxlen=3) for k in self.DIAGNOSTIC_KEYS}
        self._diag_values = {k: [] for k in self.DIAGNOSTIC_KEYS}
        self._knee_history = deque(maxlen=3)
        self._knee_values = []
        self._knee_run = self._knee_max_run = 0
        self.current_knee_angle = None
        self._lean_history = deque(maxlen=3)
        self._lean_values = []
        self._lean_run = self._lean_max_run = 0
        self.current_lean_angle = None

    def _lean_gap(self):
        self._lean_history.clear()
        self._lean_run = 0
        self.current_lean_angle = None

    def _collect_lean(self, angle):
        if angle is None or not math.isfinite(angle):
            self._lean_gap()
            return
        self._lean_history.append(angle)
        if len(self._lean_history) < 3:
            self.current_lean_angle = None
            return
        self.current_lean_angle = median(self._lean_history)
        self._lean_values.append(self.current_lean_angle)
        self._lean_run = self._lean_run + 1 if self.current_lean_angle > self.LEAN_LIMIT else 0
        self._lean_max_run = max(self._lean_max_run, self._lean_run)
        if self._lean_run >= self.LEAN_CONFIRM_FRAMES:
            self.current_errors.append("Keep torso upright")

    def _lean_verdict(self):
        # Confirmed violation survives later gaps; coverage is required to clear a rep.
        n = len(self._lean_values)
        sufficient = (self._diag_frames > 0 and n >= self.LEAN_MIN_FILTERED
                      and n / self._diag_frames >= self.LEAN_MIN_COVERAGE)
        violation = self._lean_max_run >= self.LEAN_CONFIRM_FRAMES
        return {"maximum": max(self._lean_values) if n else None,
                "valid": n, "frames": self._diag_frames, "run": self._lean_max_run,
                "verdict": "incorrect" if violation else
                           "correct" if sufficient else "unassessed"}

    def _knee_gap(self):
        self._knee_history.clear()
        self._knee_run = 0
        self.current_knee_angle = None

    def _collect_knee(self, angle):
        if angle is None or not math.isfinite(angle):
            self._knee_gap()
            return
        self._knee_history.append(angle)
        if len(self._knee_history) < 3:
            self.current_knee_angle = None
            return
        self.current_knee_angle = median(self._knee_history)
        self._knee_values.append(self.current_knee_angle)
        self._knee_run = self._knee_run + 1 if self.current_knee_angle < self.KNEE_LIMIT else 0
        self._knee_max_run = max(self._knee_max_run, self._knee_run)
        if self._knee_run >= self.KNEE_CONFIRM_FRAMES:
            self.current_errors.append("Keep knees straight")

    def _knee_verdict(self):
        # Confirmed violation survives later gaps; coverage is required to clear a rep.
        n = len(self._knee_values)
        sufficient = (self._diag_frames > 0 and n >= self.KNEE_MIN_FILTERED
                      and n / self._diag_frames >= self.KNEE_MIN_COVERAGE)
        violation = self._knee_max_run >= self.KNEE_CONFIRM_FRAMES
        return {"minimum": min(self._knee_values) if n else None,
                "valid": n, "frames": self._diag_frames, "run": self._knee_max_run,
                "verdict": "incorrect" if violation else
                           "correct" if sufficient else "unassessed"}

    def _collect_diagnostics(self, side):
        # Измерения используются только для итоговой оценки, не для подсчёта.
        self._diag_frames += 1
        d = self.details.get(side, {})
        self._collect_knee(d.get("angle"))
        self._collect_lean(d.get("lean"))
        for key in self.DIAGNOSTIC_KEYS:
            value = d.get(key)
            h = self._diag_history[key]
            if value is None or not math.isfinite(value):
                h.clear()
                continue
            h.append(value)
            if len(h) == 3:
                self._diag_values[key].append(median(h))

    def _save_diagnostics(self):
        self.last_rep_diagnostics = {
            k: {"peak": max(v) if v else None, "valid": len(v), "frames": self._diag_frames}
            for k, v in self._diag_values.items()
        }

    @classmethod
    def _height_verdict(cls, peak_lift, diagnostics, rep_missing=False):
        """Основной порог 18%. Допуск от 16% при согласованных сигналах.
        При пропусках кадров допуск не применяется.
        """
        def reliable(key):
            d = diagnostics.get(key, {})
            v, n, frames = d.get("peak"), d.get("valid", 0), d.get("frames", 0)
            if (v is not None and math.isfinite(v) and frames > 0
                    and n >= cls.ANGLE_MIN_FILTERED
                    and n / frames >= cls.ANGLE_MIN_COVERAGE):
                return v
            return None
        foot = reliable("foot_angle")
        ankle = reliable("ankle_angle")
        use_angles = foot is not None and ankle is not None
        high = peak_lift >= cls.TARGET_THRESHOLD
        angles_low = use_angles and foot < cls.FOOT_ANGLE_TARGET and ankle < cls.ANKLE_ANGLE_TARGET
        ankle_lift = reliable("ankle")
        body_lift = reliable("body")
        heel_lift = reliable("heel")
        # Мягкий допуск только для почти полного подъёма, подтверждённого
        # независимыми измерениями тела, лодыжки, пятки и обоими углами.
        corroborated = (use_angles and foot >= cls.NEAR_FOOT_ANGLE
                        and ankle >= cls.NEAR_ANKLE_ANGLE
                        and ankle_lift is not None and ankle_lift >= .14
                        and body_lift is not None and body_lift >= .18
                        and heel_lift is not None and heel_lift >= .17)
        tolerance_used = (not high and not rep_missing and use_angles
                          and ((peak_lift >= .17 and not angles_low)
                               or (peak_lift >= cls.HEIGHT_TOLERANCE_MIN and corroborated)))
        # Углы в 2D зависят от ракурса. При достигнутой высоте и
        # согласованных дополнительных сигналах они не должны отменять
        # подтверждённый подъём. Для сомнительных данных проверку сохраняем.
        angle_override = high and angles_low and not rep_missing and corroborated
        good = (high and not angles_low) or tolerance_used or angle_override
        verdict = "correct" if good else ("unassessed" if rep_missing else "incorrect")
        return {"verdict": verdict, "mode": "height+angles" if use_angles else "height-only",
                "foot": foot, "ankle": ankle, "height_ok": high,
                "angles_low": angles_low, "missing": rep_missing,
                "tolerance_used": tolerance_used, "angle_override": angle_override}

    @staticmethod
    def _foot_angles(row, ref):
        # Угол подъёма пятки относительно носка в плоскости кадра.
        # При фронтальном ракурсе проекция стопы слишком короткая: N/A.
        heel, toe = row["heel"], row["toe"]
        h0, t0 = ref["heel"], ref["toe"]
        if any(p is None for p in (heel, toe, h0, t0)):
            return None, None
        dx0 = t0[0] - h0[0]
        dx = toe[0] - heel[0]
        if abs(dx0) < .08 * ref["shin"] or dx * dx0 <= 0 or abs(dx) < .035 * ref["shin"]:
            return None, None
        phi = math.degrees(math.atan2(toe[1] - heel[1], abs(dx)))
        phi0 = math.degrees(math.atan2(t0[1] - h0[1], abs(dx0)))
        # Увеличение угла колено-лодыжка-носок от исходного положения.
        try:
            ankle_angle = float(calculate_angle(row["knee"][:2], row["ankle"][:2], toe[:2]))
            baseline_angle = float(calculate_angle(ref["knee"], ref["ankle"], t0))
            delta = ankle_angle - baseline_angle
        except (ValueError, ZeroDivisionError):
            delta = None
        return phi - phi0, delta

    @classmethod
    def _point(cls, landmarks, i, aspect):
        if i >= len(landmarks):
            return None
        p = landmarks[i]
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= cls.POINT_VISIBILITY):
            return None
        return (p.x * aspect, p.y, p.visibility)

    def _measure(self, landmarks, side, aspect):
        hip, knee, ankle, heel, toe = [self._point(landmarks, i, aspect)
                                       for i in self.FOOT_POINTS[side]]
        if any(p is None for p in (hip, knee, ankle)):
            return None
        shin = math.dist(knee[:2], ankle[:2])
        thigh = math.dist(hip[:2], knee[:2])
        if min(shin, thigh) < .035 or not .3 <= thigh / shin <= 3:
            return None
        angle = float(calculate_angle(hip[:2], knee[:2], ankle[:2]))
        if not math.isfinite(angle):
            return None
        # Плечо необходимо только для оценки наклона, не для счётчика.
        shoulder = self._point(landmarks, self.SHOULDER_POINTS[side], aspect)
        lean = None
        if shoulder is not None:
            dx, dy = shoulder[0] - hip[0], hip[1] - shoulder[1]
            if math.hypot(dx, dy) >= .035:
                lean = math.degrees(math.atan2(abs(dx), dy))
        return {"lean": lean, "ankle": ankle, "knee": knee, "hip": hip, "heel": heel,
                "toe": toe, "shin": shin, "angle": angle,
                "confidence": min(p[2] for p in (hip, knee, ankle))}

    def _stable_reference(self, side, row, now):
        samples = self.samples[side]
        if row is None or row["angle"] < 150:
            samples.clear()
            return None
        if samples and now - samples[-1][0] > .18:
            samples.clear()
        samples.append((now, row))
        while samples and now - samples[0][0] > .65:
            samples.popleft()
        if len(samples) < self.MIN_CALIBRATION_FRAMES or now - samples[0][0] < self.CALIBRATION_SEC:
            return None
        rows = [r for _, r in samples]
        scale = median(r["shin"] for r in rows)
        for name in ("ankle", "hip", "knee"):
            for axis in (0, 1):
                values = [r[name][axis] for r in rows]
                if max(values) - min(values) > .045 * scale:
                    return None
        ref = {"shin": scale}
        for name in ("ankle", "hip", "knee", "heel", "toe"):
            points = [r[name] for r in rows if r[name] is not None]
            ref[name] = (tuple(median(p[i] for p in points) for i in (0, 1))
                         if len(points) >= self.MIN_CALIBRATION_FRAMES else None)
        return ref

    def _signals(self, row, ref):
        scale = ref["shin"]
        ankle = (ref["ankle"][1] - row["ankle"][1]) / scale
        knee = (ref["knee"][1] - row["knee"][1]) / scale
        hip = (ref["hip"][1] - row["hip"][1]) / scale
        body = max(knee, hip)
        heel = relative = toe = None
        if row["heel"] is not None and ref["heel"] is not None:
            heel = (ref["heel"][1] - row["heel"][1]) / scale
        if row["toe"] is not None and ref["toe"] is not None:
            toe = (ref["toe"][1] - row["toe"][1]) / scale
        if heel is not None and toe is not None:
            relative = heel - toe
        # Пятка может помочь только при согласованном подъёме тела,
        # лодыжки и неподвижном носке; ложная точка пятки не блокирует подсчёт.
        lift = ankle
        if (relative is not None and heel is not None and abs(toe) <= .035
                and ankle >= .012 and body >= .02):
            lift = max(ankle, min(relative, heel, body + .015))
        lift = min(lift, body + .015)
        shift = abs(row["ankle"][0] - ref["ankle"][0]) / scale
        foot_angle, ankle_angle = self._foot_angles(row, ref)
        return {"ankle": ankle, "body": body, "heel": heel, "relative": relative,
                "toe": toe, "lift": lift, "shift": shift, "angle": row["angle"],
                "foot_angle": foot_angle, "ankle_angle": ankle_angle, "lean": row["lean"]}

    @staticmethod
    def _anchored_foot(row, ref):
        # Не принимаем шаг или произвольный отрыв всей стопы за подъём на носки.
        if any(p is None for p in (row["heel"], row["toe"], ref["heel"], ref["toe"])):
            return False
        scale = ref["shin"]
        foot0 = math.dist(ref["heel"], ref["toe"])
        foot = math.dist(row["heel"][:2], row["toe"][:2])
        return (0.65 <= row["shin"] / scale <= 1.40
                and foot0 >= .08 * scale and .5 <= foot / foot0 <= 1.6
                and math.dist(row["toe"][:2], ref["toe"]) <= .12 * scale)

    def _motion_signal(self, row, ref, d, active_side=False):
        standard = d["shift"] <= .30 and row["angle"] >= 145
        # В верхней фазе допускаем небольшой дополнительный сдвиг лодыжки,
        # только если носок остаётся у исходной опоры.
        toe = row["toe"]
        toe0 = ref["toe"]
        stable_toe = (toe is not None and toe0 is not None
                      and math.dist(toe[:2], toe0) <= .12 * ref["shin"])
        if (active_side and row["angle"] >= 145 and d["shift"] <= .40
                and .75 <= row["shin"] / ref["shin"] <= 1.25
                and d["ankle"] >= .05 and d["body"] >= .05 and stable_toe):
            standard = True
        # Запасной сигнал при согнутых коленях или отклонении от основного фильтра.
        # Не ослабляем основной фильтр для обычных подъёмов.
        if (row["angle"] >= 100 and (row["angle"] < self.KNEE_LIMIT or not standard)
                and d["shift"] <= .55 and self._anchored_foot(row, ref)
                and d["ankle"] >= .012 and d["heel"] is not None
                and d["relative"] is not None and d["foot_angle"] is not None
                and d["foot_angle"] >= 7 and d["heel"] >= .035
                and d["relative"] >= .035):
            backup = min(d["ankle"], d["heel"], d["relative"])
            if not standard or (d["lift"] < self.START_THRESHOLD <= backup):
                return backup, "foot"
        if standard:
            return d["lift"], "normal"
        # Разрешаем подтвердить опускание пятки, даже если колени ещё согнуты.
        if (row["angle"] >= 100 and (row["angle"] < self.KNEE_LIMIT or not standard) and d["shift"] <= .55
                and self._anchored_foot(row, ref) and d["relative"] is not None
                and abs(d["relative"]) <= .025 and abs(d["heel"]) <= .04
                and abs(d["ankle"]) <= .035):
            return 0.0, "foot"
        return None, "rejected"

    def _posture_on_filtered_frame(self, d):
        # Сохраняем независимые измерения техники при фильтрации сигнала движения.
        self._diag_frames += 1
        self._collect_knee(d.get("angle"))
        self._collect_lean(d.get("lean"))
        for h in self._diag_history.values():
            h.clear()

    def tracking_missing(self, workout_time, reason="Pose missing", posture=None):
        self.current_errors = []
        self.current_lift = None
        self.side_lifts = {s: None for s in self.FOOT_POINTS}
        self.details = {s: {} for s in self.FOOT_POINTS}
        for history in (*self.history.values(), *self.height_history.values()):
            history.clear()
        for samples in self.samples.values():
            samples.clear()
        self.pending_side = None
        self.pending_frames = self.return_frames = 0
        if self.rep_start_time is not None:
            self.rep_missing = True
            self.recovery_pending = True
            self._posture_on_filtered_frame(posture or {})
        if self.invalid_since is None:
            self.invalid_since = workout_time
        grace = self.ACTIVE_LOSS_GRACE if self.rep_start_time is not None else self.LOSS_GRACE
        if (workout_time - self.invalid_since >= grace or
                (self.last_measurement_time is not None and
                 workout_time - self.last_measurement_time >= grace)):
            self._clear_tracking()
            self.invalid_since = workout_time
        self.status = reason + " - show legs"

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        now = workout_time
        self.current_errors = []
        grace = self.ACTIVE_LOSS_GRACE if self.rep_start_time is not None else self.LOSS_GRACE
        if ((self.last_measurement_time is not None
             and not 0 <= now - self.last_measurement_time < grace)
                or (self.invalid_since is not None and now - self.invalid_since >= grace)):
            self._clear_tracking()
        rows = {s: self._measure(landmarks, s, aspect_ratio) for s in self.FOOT_POINTS}
        self.details = {s: {} for s in rows}
        self.side_lifts = {s: None for s in rows}
        self.current_lift = None
        if self.stage == "calibrating":
            for s, row in rows.items():
                ref = self._stable_reference(s, row, now)
                if ref is not None:
                    self.baselines[s] = ref
            if self.baselines:
                self.stage = "down"
                self.last_measurement_time = now
                self.status = "Ready - raise heels"
            else:
                self.status = "Stand flat - hold still" if any(rows.values()) else "Show legs to camera"
            return None

        for s, row in rows.items():
            ref = self.baselines.get(s)
            if row is None or ref is None:
                self.history[s].clear()
                self.height_history[s].clear()
                continue
            d = self._signals(row, ref)
            self.details[s] = d
            motion, mode = self._motion_signal(
                row, ref, d, active_side=(self.rep_start_time is not None and s == self.side))
            d["motion"] = motion
            d["motion_mode"] = mode
            # Геометрическая проверка для диагностики не зависит от угла колена.
            d["posture_valid"] = (mode == "normal" or
                                   (d["shift"] <= .55 and self._anchored_foot(row, ref)))
            if motion is None:
                self.history[s].clear()
                self.height_history[s].clear()
                continue
            self.history[s].append(motion)
            self.height_history[s].append(d["lift"])
            if len(self.history[s]) == 3:
                self.side_lifts[s] = median(self.history[s])

        active = self.stage in ("going_up", "up")
        # В исходной стойке можно восстановить сдвинувшуюся вниз опору
        # или откалибровать вторую ногу. Во время повтора база неизменна.
        if not active:
            at_bottom = any(v is not None and abs(v) <= self.RETURN_THRESHOLD for v in self.side_lifts.values())
            for s, row in rows.items():
                d = self.details[s]
                ref = self.baselines.get(s)
                eligible = (ref is None and at_bottom or
                            ref is not None and bool(d) and
                            (d["ankle"] < -.035 or d["shift"] > .30)
                            and d.get("motion_mode") != "foot")
                if eligible:
                    new_ref = self._stable_reference(s, row, now)
                    if new_ref is not None:
                        self.baselines[s] = new_ref
                        self.history[s].clear()
                        self.height_history[s].clear()
                        self.samples[s].clear()
                        self.side_lifts[s] = None
                        self.status = "Reference updated - stand flat"
                else:
                    self.samples[s].clear()

        candidates = [s for s, v in self.side_lifts.items() if v is not None]
        # Ногу фиксируем до конца движения — смена стороны не создаёт скачок.
        if active:
            chosen = self.side
        elif (self.pending_side in candidates and
              self.side_lifts[self.pending_side] >= self.START_THRESHOLD and
              self.details[self.pending_side]["motion"] >= self.START_THRESHOLD):
            chosen = self.pending_side
        else:
            chosen = max(candidates, key=lambda s: (self.side_lifts[s], rows[s]["confidence"])) if candidates else None
        if chosen is None or chosen not in candidates:
            # Первые два кадра после пропуска нужны для медианного фильтра.
            # Не очищаем их, иначе фильтр никогда не наполнится.
            relevant = [self.side] if active else list(rows)
            available = any(s in self.baselines and rows.get(s) is not None
                            and self.details[s].get("motion") is not None for s in relevant)
            if available:
                self.status = "Collecting stable frames"
                if active:
                    d = self.details.get(self.side, {})
                    self._posture_on_filtered_frame(d if d.get("posture_valid") else {})
                self.last_measurement_time = now
                return None
            if not active and any(rows[s] is not None and s in self.baselines for s in rows):
                self.status = "Stand flat - checking stance"
                self.last_measurement_time = now
                self.pending_frames = 0
                return None
            d = self.details.get(self.side, {})
            self.tracking_missing(now, "Leg not reliable", d if d.get("posture_valid") else None)
            return None

        self.last_measurement_time = now
        self.invalid_since = None
        self.current_lift = lift = self.side_lifts[chosen]
        raw = self.details[chosen]["motion"]
        height = median(self.height_history[chosen])
        backup_used = self.details[chosen]["motion_mode"] == "foot"
        if not active:
            self.status = "Ready - raise heels"
            if lift >= self.START_THRESHOLD and raw >= self.START_THRESHOLD:
                self.pending_frames = self.pending_frames + 1 if self.pending_side == chosen else 1
                self.pending_side = chosen
                if self.pending_frames >= self.CONFIRM_FRAMES:
                    self.side = chosen
                    self.stage = "going_up"
                    self.rep_start_time = now
                    self._reset_diagnostics()
                    self._collect_diagnostics(chosen)
                    self.peak_lift = height
                    self.rep_missing = backup_used
                    self.recovery_pending = False
                    self.return_frames = 0
                    self.pending_frames = 0
                    self.status = "Raise heels higher"
            else:
                self.pending_side = None
                self.pending_frames = 0
        else:
            if self.recovery_pending:
                d = self.details[chosen]
                # После пропуска не считаем произвольное исчезновение/шаг
                # завершением: возвращение должно быть около исходной опоры.
                if lift <= self.RETURN_THRESHOLD and raw <= self.RETURN_THRESHOLD:
                    near_base = (abs(d["ankle"]) <= .045 and d["shift"] <= .12
                                 and abs(d["body"]) <= .08)
                    if not near_base or self.peak_lift < self.RECOVERY_MIN_PEAK:
                        self._clear_tracking()
                        self.status = "Interrupted movement - recalibrate"
                        return None
                    # Флаг оставляем до подтверждения второго кадра возврата.
                elif lift >= self.START_THRESHOLD and raw >= self.START_THRESHOLD:
                    self.recovery_pending = False
            self._collect_diagnostics(chosen)
            self.peak_lift = max(self.peak_lift, height)
            self.rep_missing = self.rep_missing or backup_used
            if self.peak_lift >= self.TARGET_THRESHOLD:
                self.stage = "up"
            self.status = "Lift reached - lower heels" if self.stage == "up" else "Raise heels higher"
            self.return_frames = self.return_frames + 1 if lift <= self.RETURN_THRESHOLD and raw <= self.RETURN_THRESHOLD else 0
            if self.return_frames >= self.CONFIRM_FRAMES:
                if now - self.rep_start_time >= self.MIN_REP_DURATION:
                    before = self.errors
                    self.counter += 1
                    self.last_rep_side = self.side
                    self.last_rep_max = 100 * self.peak_lift
                    self._save_diagnostics()
                    self.last_height_check = self._height_verdict(
                        self.peak_lift, self.last_rep_diagnostics, self.rep_missing)
                    verdict = self.last_height_check["verdict"]
                    if verdict == "correct":
                        self.correct_counter += 1
                        self.status = "Rep counted - height OK"
                    elif verdict == "incorrect":
                        self.log_error("calfraise_not_high_enough", now)
                        self.current_errors.append("Raise heels higher")
                        self.status = "Rep counted - raise higher"
                    else:
                        self.status = "Rep counted - height unknown"
                    self.last_knee_check = self._knee_verdict()
                    knee_verdict = self.last_knee_check["verdict"]
                    if knee_verdict == "incorrect":
                        self.log_error("calfraise_knees_bent", now)
                        if "Keep knees straight" not in self.current_errors:
                            self.current_errors.append("Keep knees straight")
                        if verdict == "correct":
                            self.status = "Rep counted - knees bent"
                    self.last_lean_check = self._lean_verdict()
                    lean_verdict = self.last_lean_check["verdict"]
                    if lean_verdict == "incorrect":
                        self.log_error("calfraise_excessive_lean", now)
                        if "Keep torso upright" not in self.current_errors:
                            self.current_errors.append("Keep torso upright")
                        if verdict == "correct" and knee_verdict != "incorrect":
                            self.status = "Rep counted - torso lean"
                    self._record_rep_quality(before, verdict != "unassessed" and knee_verdict != "unassessed"
                                             and lean_verdict != "unassessed")
                else:
                    self.status = "Movement too short - ignored"
                self.stage = "down"
                self.side = self.pending_side = None
                self.rep_start_time = None
                self.recovery_pending = False
                self.pending_frames = self.return_frames = 0
                self.peak_lift = 0.0
        return 100 * lift
