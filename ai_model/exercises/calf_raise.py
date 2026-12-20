import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class CalfRaise(BaseExercise):
    """Подъёмы на носки на ровном полу; фронтальный или боковой ракурс.

    Основной сигнал — вертикальный подъём лодыжки при подъёме тела.
    Для подсчёта требуется подтверждение подъёма пятки относительно носка.
    Все расстояния нормируются на длину голени в исходной стойке.
    """
    VERSION = "calfraise-v20"  # Совместимость с проверкой версии в runner
    PATCH_VERSION = "calfraise-v24"
    PROFILE_BODY = .17
    PROFILE_RELATIVE = .13
    PROFILE_FOOT = 18.0
    PROFILE_ANKLE = 21.0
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
    TARGET_THRESHOLD = 0.14
    HEIGHT_TOLERANCE_MIN = 0.16
    # Дополнительный допуск для боковой проекции: пятка действительно
    # поднялась на целевую высоту, а остальные сигналы подтверждают движение.
    HEEL_SUPPORTED_MIN = 0.155
    HEEL_SUPPORTED_ANKLE = 0.145
    HEEL_SUPPORTED_BODY = 0.15
    HEEL_SUPPORTED_RELATIVE = 0.12
    HEEL_SUPPORTED_ANGLE = 20.0
    # Пограничный подъём при согласованных сигналах (боковой ракурс).
    # Основной порог остаётся главным; это узкий дополнительный допуск.
    BORDERLINE_MIN = .155
    BORDERLINE_ANKLE = .15
    BORDERLINE_BODY = .20
    BORDERLINE_HEEL = .175
    BORDERLINE_RELATIVE = .15
    BORDERLINE_FOOT_ANGLE = 20.0
    BORDERLINE_ANKLE_ANGLE = 16.0
    NEAR_FOOT_ANGLE = 20.0
    NEAR_ANKLE_ANGLE = 14.0
    # Экспериментальные пороги по журналам реальной камеры.
    FOOT_ANGLE_TARGET = 36.0
    ANKLE_ANGLE_TARGET = 28.0
    ANGLE_MIN_FILTERED = 5
    ANGLE_MIN_COVERAGE = 0.60
    RETURN_THRESHOLD = 0.018
    # Дополнительный возврат при небольшом остаточном смещении опоры.
    # Эти пороги относятся только к границе повторения, не к его качеству.
    SOFT_RETURN_LIMIT = 0.045
    SOFT_RETURN_MIN_PEAK = 0.06
    SOFT_RETURN_MIN_DROP = 0.04
    SOFT_RETURN_FRAMES = 3
    # Нижняя точка при смещении проекции лодыжки: отдельна от оценки высоты.
    SHIFTED_RETURN_LIMIT = .10
    SHIFTED_RETURN_FRAMES = 4
    MIN_CYCLE_RISE = .05
    ATTEMPT_HEEL = .035
    ATTEMPT_RELATIVE = .035
    ATTEMPT_FOOT_ANGLE = 7.0
    ATTEMPT_CONFIRM = 4
    ATTEMPT_WINDOW = 8
    # Короткий цикл при шаге из исходной стойки: лодыжка ниже базы,
    # а пятка ещё поднята и не вернулась вниз. Не считаем это подъёмом.
    SHORT_CYCLE_MAX = .12
    DEPARTURE_ANKLE_BELOW = .025
    DEPARTURE_HEEL_ABOVE = .045
    DEPARTURE_FOOT_DISAGREEMENT = .075
    DEPARTURE_HEEL_MIN_DROP = .025
    SETTLED_BOTTOM_SEC = .20
    SETTLED_BOTTOM_RANGE = .025
    REBASE_MIN_CHANGE = .018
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
        # Единственная рабочая сторона от калибровки до потери отслеживания.
        self.tracked_side = None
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
        self.soft_return_frames = 0
        self.peak_motion = 0.0
        self.pending_start_time = None
        self.rep_floor = 0.0
        self.shifted_bottom_rows = deque(maxlen=self.SHIFTED_RETURN_FRAMES)
        self.settled_bottom_rows = deque(maxlen=30)
        self.rebase_pending = False
        self.start_floor = {s: 0.0 for s in self.FOOT_POINTS}
        self.rep_missing = False
        self.recovery_pending = False
        self._reset_diagnostics()
        self.current_errors = []

    DIAGNOSTIC_KEYS = ("ankle", "body", "heel", "relative", "foot_angle", "ankle_angle")

    def _reset_diagnostics(self):
        self._attempt_run = 0
        self._geometry_rejected = 0
        self._angle_rejected = 0
        self._attempt_confirmed = False
        self._attempt_history = deque(maxlen=self.ATTEMPT_WINDOW)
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
        self._update_attempt(d)
        for key in self.DIAGNOSTIC_KEYS:
            value = d.get(key)
            h = self._diag_history[key]
            if value is None or not math.isfinite(value):
                h.clear()
                continue
            h.append(value)
            if len(h) == 3:
                self._diag_values[key].append(median(h))

    def _update_attempt(self, d):
        # Подтверждаем согласованную динамику, не увеличивая порог амплитуды.
        if self._attempt_confirmed:
            return
        if not d.get("geometry_ok", False):
            self._geometry_rejected += 1
            self._attempt_history.clear()
            self._attempt_run = 0
            return
        keys = ("heel", "relative", "hip_lift", "ankle", "toe_shift")
        if any(d.get(k) is None or not math.isfinite(d[k]) for k in keys):
            self._attempt_history.clear()
            self._attempt_run = 0
            return
        if self._attempt_history:
            prev = self._attempt_history[-1]
            # Одиночный скачок точки не должен подтверждать попытку.
            if any(abs(d[k] - prev[k]) > .12 for k in keys):
                self._attempt_history.clear()
                self._attempt_run = 0
        self._attempt_history.append(dict(d))
        evidence = self._heel_attempt(d)
        self._attempt_run = self._attempt_run + 1 if evidence else 0
        if self._attempt_run < self.ATTEMPT_CONFIRM:
            return
        rows = list(self._attempt_history)
        # Сравниваем ранние и поздние кадры: допускаем как подъём,
        # так и опускание, без обязательной задержки в верхней точке.
        for i in range(len(rows) - 3):
            for j in range(i + 2, len(rows)):
                a, b = rows[i], rows[j]
                for direction in (1, -1):
                    if (direction * (b["relative"] - a["relative"]) >= .012
                            and direction * (b["heel"] - a["heel"]) >= .010
                            and direction * (b["hip_lift"] - a["hip_lift"]) >= .008
                            and direction * (b["ankle"] - a["ankle"]) >= .006):
                        # Проверяем направление углов, а не минимальную амплитуду.
                        # Недоступный угол не заменяем вымышленным значением.
                        if any(a.get(k) is not None and b.get(k) is not None
                               and direction * (b[k] - a[k]) < -2.0
                               for k in ("foot_angle", "ankle_angle")):
                            self._angle_rejected += 1
                            continue
                        self._attempt_confirmed = True
                        print(f"[CalfRaise] V24 attempt confirmed: geometry_rejected={self._geometry_rejected}, angle_rejected={self._angle_rejected}, foot={b.get('foot_angle')}, ankle={b.get('ankle_angle')}")
                        return

    @classmethod
    def _heel_attempt(cls, d):
        heel, relative, toe = (d.get(k) for k in ("heel", "relative", "toe"))
        if any(v is None or not math.isfinite(v) for v in (heel, relative, toe)):
            return False
        if heel < cls.ATTEMPT_HEEL or relative < cls.ATTEMPT_RELATIVE or abs(toe) > .06:
            return False
        if d.get("toe_shift") is None or d["toe_shift"] > .08 or d.get("hip_lift", 0) < .025 or d.get("ankle", 0) < .025:
            return False
        foot = d.get("foot_angle")
        # Front view may not provide a usable foot angle. Require stronger
        # relative heel motion in that case rather than ankle motion alone.
        return (relative >= .055 if foot is None else
                math.isfinite(foot) and foot >= cls.ATTEMPT_FOOT_ANGLE)

    def _save_diagnostics(self):
        self.last_rep_diagnostics = {
            k: {"peak": max(v) if v else None, "valid": len(v), "frames": self._diag_frames}
            for k, v in self._diag_values.items()
        }

    @classmethod
    def _height_verdict(cls, peak_lift, diagnostics, rep_missing=False):
        """Основной порог 14%; условный допуск по надёжным сигналам пятки.
        При пропусках допускается только уже подтверждённая полная высота,
        а не пограничный подъём.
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
        relative_lift = reliable("relative")
        # Мягкий допуск только для почти полного подъёма, подтверждённого
        # независимыми измерениями тела, лодыжки, пятки и обоими углами.
        corroborated = (use_angles and foot >= cls.NEAR_FOOT_ANGLE
                        and ankle >= cls.NEAR_ANKLE_ANGLE
                        and ankle_lift is not None and ankle_lift >= .14
                        and body_lift is not None and body_lift >= .18
                        and heel_lift is not None and heel_lift >= .17)
        # Пятка может достигнуть цели, даже если совмещённый сигнал занижен
        # ограничением по телу. Не принимаем одну шумную координату: все
        # дополнительные измерения должны пройти существующую проверку покрытия.
        heel_supported = (use_angles and foot >= cls.HEEL_SUPPORTED_ANGLE
                          and ankle >= cls.HEEL_SUPPORTED_ANGLE
                          and ankle_lift is not None and ankle_lift >= cls.HEEL_SUPPORTED_ANKLE
                          and body_lift is not None and body_lift >= cls.HEEL_SUPPORTED_BODY
                          and heel_lift is not None and heel_lift >= cls.TARGET_THRESHOLD
                          and relative_lift is not None and relative_lift >= cls.HEEL_SUPPORTED_RELATIVE)
        heel_tolerance = (not high and not rep_missing
                          and peak_lift >= cls.HEEL_SUPPORTED_MIN and heel_supported)
        borderline_supported = (use_angles and foot >= cls.BORDERLINE_FOOT_ANGLE
                                and ankle >= cls.BORDERLINE_ANKLE_ANGLE
                                and ankle_lift is not None and ankle_lift >= cls.BORDERLINE_ANKLE
                                and body_lift is not None and body_lift >= cls.BORDERLINE_BODY
                                and heel_lift is not None and heel_lift >= cls.BORDERLINE_HEEL
                                and relative_lift is not None and relative_lift >= cls.BORDERLINE_RELATIVE)
        borderline_tolerance = (not high and not rep_missing
                                and peak_lift >= cls.BORDERLINE_MIN and borderline_supported)
        tolerance_used = (not high and not rep_missing and use_angles
                          and ((peak_lift >= cls.TARGET_THRESHOLD and not angles_low)
                               or (peak_lift >= cls.HEIGHT_TOLERANCE_MIN and corroborated)
                               or heel_tolerance or borderline_tolerance))
        # Углы в 2D зависят от ракурса. При достигнутой высоте и
        # согласованных дополнительных сигналах они не должны отменять
        # подтверждённый подъём. Для сомнительных данных проверку сохраняем.
        # Краткий пропуск не отменяет уже подтверждённую полную высоту,
        # если достоверных данных по всем сигналам всё ещё достаточно.
        projection_supported = (not rep_missing and use_angles and foot >= 15.0
                                and ankle >= 25.0 and ankle_lift is not None and ankle_lift >= .14
                                and body_lift is not None and body_lift >= .14
                                and heel_lift is not None and heel_lift >= .13
                                and relative_lift is not None and relative_lift >= .11)
        angle_override = high and angles_low and (corroborated or heel_supported or projection_supported) and (
            not rep_missing or heel_supported)
        # Альтернативная оценка при заниженной проекции лодыжки.
        profile_supported = (not rep_missing and use_angles
                             and body_lift is not None and body_lift >= cls.PROFILE_BODY
                             and relative_lift is not None and relative_lift >= cls.PROFILE_RELATIVE
                             and foot >= cls.PROFILE_FOOT and ankle >= cls.PROFILE_ANKLE)
        good = (high and not angles_low) or tolerance_used or angle_override or profile_supported
        verdict = "correct" if good else ("unassessed" if rep_missing else "incorrect")
        return {"verdict": verdict, "mode": "height+angles" if use_angles else "height-only",
                "foot": foot, "ankle": ankle, "height_ok": high,
                "angles_low": angles_low, "missing": rep_missing,
                "tolerance_used": tolerance_used or profile_supported, "angle_override": angle_override,
                 "profile_supported": profile_supported,
                "heel_supported_tolerance": heel_tolerance,
                "borderline_tolerance": borderline_tolerance}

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
        # Сравниваем длины в плоскости кадра с локальной базой.
        # Допуск широкий: перспектива и поворот стопы меняют проекцию.
        geometry_ok = True
        for a, b, tolerance in (("knee", "ankle", .22), ("heel", "toe", .30),
                                ("ankle", "toe", .35), ("ankle", "heel", .40)):
            if any(p is None for p in (row[a], row[b], ref[a], ref[b])):
                geometry_ok = False
                break
            base_length = math.dist(ref[a][:2], ref[b][:2])
            current_length = math.dist(row[a][:2], row[b][:2])
            # Короткая проекция не даёт надёжного отношения длин.
            if base_length >= .10 * scale and abs(current_length - base_length) > max(.035 * scale, tolerance * base_length):
                geometry_ok = False
                break
        return {"geometry_ok": geometry_ok, "ankle": ankle, "body": body, "heel": heel, "relative": relative,
                "toe": toe, "hip_lift": hip,
                "toe_shift": (math.dist(row["toe"][:2], ref["toe"]) / scale
                              if row["toe"] is not None and ref["toe"] is not None else None),
                "lift": lift, "shift": shift, "angle": row["angle"],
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
        self._attempt_run = 0
        self._attempt_history.clear()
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
        self.pending_frames = self.return_frames = self.soft_return_frames = 0
        self.pending_start_time = None
        self.shifted_bottom_rows.clear()
        self.settled_bottom_rows.clear()
        self.rebase_pending = False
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

    def _soft_bottom_geometry(self, side):
        d = self.details.get(side, {})
        lift = self.side_lifts.get(side)
        raw = d.get("motion")
        return (lift is not None and raw is not None
                and d.get("motion_mode") == "normal"
                and abs(lift) <= self.SOFT_RETURN_LIMIT
                and abs(raw) <= self.SOFT_RETURN_LIMIT
                and abs(d["ankle"]) <= .05 and abs(d["body"]) <= .055
                and d["shift"] <= .12)

    def _shifted_bottom(self, side):
        """Подтверждаем спуск по независимым сигналам тела и пятки.

        Остаточный сигнал лодыжки сам по себе не означает подъём.
        Без достоверной стопы этот дополнительный путь не применяется.
        """
        d = self.details.get(side, {})
        lift = self.side_lifts.get(side)
        raw = d.get("motion")
        heel, toe = d.get("heel"), d.get("toe")
        if (lift is None or raw is None or heel is None or toe is None
                or d.get("motion_mode") != "normal"
                or max(abs(lift), abs(raw)) > self.SHIFTED_RETURN_LIMIT
                or abs(d["body"]) > .085 or abs(heel) > .085
                or abs(d["ankle"]) > .20 or abs(toe) > .10
                or d["shift"] > .18):
            return False
        b = self._diag_values["body"]
        h = self._diag_values["heel"]
        # Не делим неподвижную позу, верхнее удержание или слабый шум.
        excursion = self.peak_motion - self.rep_floor
        # Для низкого подъёма тоже нужен подтверждённый полный цикл;
        # не требуем от ошибочного повтора амплитуду правильного.
        motion_drop = max(.025, min(.05, .55 * excursion))
        body_drop = max(.025, min(.07, .55 * excursion))
        heel_drop = max(.025, min(.06, .55 * excursion))
        return (excursion >= self.MIN_CYCLE_RISE
                and (not self.recovery_pending or self.peak_motion >= self.RECOVERY_MIN_PEAK)
                and self.peak_motion - max(lift, raw) >= motion_drop
                and bool(b) and max(b) - d["body"] >= body_drop
                and bool(h) and max(h) - heel >= heel_drop)

    def _bottom_reference(self, side, samples):
        """Локальная база только после подтверждённого возврата.

        Сохраняем прежний масштаб и не меняем базу в середине повтора.
        """
        ref = self.baselines[side]
        if len(samples) < self.SHIFTED_RETURN_FRAMES:
            return None
        if any(r is None or r.get("angle", 0) < self.KNEE_LIMIT
               or not all(r.get(k) is not None for k in ("ankle", "hip", "knee", "heel", "toe"))
               or not .75 <= r.get("shin", 0) / ref["shin"] <= 1.25
               for r in samples):
            return None
        scale = ref["shin"]
        new = {"shin": scale}
        for key in ("ankle", "hip", "knee", "heel", "toe"):
            for axis in (0, 1):
                values = [r[key][axis] for r in samples]
                if max(values) - min(values) > .045 * scale:
                    return None
            new[key] = tuple(median(r[key][i] for r in samples) for i in (0, 1))
        return new

    def _settled_reference(self, side, row, now):
        """Refresh only during a stable bottom pause; never while descending.

        The reference keeps the old scale. Upward refresh is allowed only
        after a confirmed shifted return, with a nearly flat anchored foot.
        """
        ref = self.baselines.get(side, {})
        d = self.details.get(side, {})
        samples = self.settled_bottom_rows
        required = ("ankle", "hip", "knee", "heel", "toe")
        if (not ref.get("shin") or row is None or not d
                or not all(row.get(k) is not None and ref.get(k) is not None for k in required)
                or row.get("angle", 0) < self.KNEE_LIMIT
                or d.get("motion_mode") != "normal"
                or not self._anchored_foot(row, ref)
                or d.get("relative") is None or abs(d["relative"]) > .065
                or d.get("foot_angle") is None or abs(d["foot_angle"]) > 8
                or abs(d["body"]) > .10 or abs(d["heel"]) > .10
                or abs(d["ankle"]) > .20 or d["shift"] > .18):
            samples.clear()
            return None
        # Allow downward corrections, or a residual offset after a completed rep.
        down_offset = (d["ankle"] <= -self.REBASE_MIN_CHANGE
                       and (d["heel"] <= -.01 or d["body"] <= -.01))
        shifted_offset = (self.rebase_pending and self.start_floor[side] > self.RETURN_THRESHOLD
                          and self.side_lifts.get(side) is not None
                          and abs(self.side_lifts[side] - self.start_floor[side]) <= .035)
        if not (down_offset or shifted_offset):
            samples.clear()
            return None
        if samples and now - samples[-1][0] > .12:
            samples.clear()
        samples.append((now, row))
        while samples and now - samples[0][0] > .40:
            samples.popleft()
        if len(samples) < 5 or now - samples[0][0] < self.SETTLED_BOTTOM_SEC:
            return None
        rows = [r for _, r in samples]
        scale = ref["shin"]
        if any(max(r[k][i] for r in rows) - min(r[k][i] for r in rows)
               > self.SETTLED_BOTTOM_RANGE * scale for k in required for i in (0, 1)):
            return None
        new = self._bottom_reference(side, rows)
        if new is None or max(abs(new[k][1] - ref[k][1]) for k in required) < self.REBASE_MIN_CHANGE * scale:
            return None
        return new

    def _start_level(self, side):
        return self.START_THRESHOLD + self.start_floor[side]

    @staticmethod
    def _side_quality(row):
        """Надёжность опорных точек, а не величина подъёма.

        Пятка, носок и плечо желательны для диагностики, но их отсутствие
        не запрещает подсчёт по надёжным бедру, колену и лодыжке.
        """
        core = float(row.get("confidence", 0.0))
        foot = sum(float(row[k][2]) for k in ("heel", "toe")
                   if row.get(k) is not None and len(row[k]) >= 3) / 2.0
        return .80 * core + .15 * foot + .05 * (row.get("lean") is not None)

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        now = workout_time
        self.current_errors = []
        grace = self.ACTIVE_LOSS_GRACE if self.rep_start_time is not None else self.LOSS_GRACE
        if ((self.last_measurement_time is not None
             and not 0 <= now - self.last_measurement_time < grace)
                or (self.invalid_since is not None and now - self.invalid_since >= grace)):
            self._clear_tracking()
        # При калибровке сравниваем обе стороны. После выбора даже не
        # измеряем дальнюю ногу: её исчезновение, скачки и ошибки не влияют
        # на текущий повтор или оценку техники.
        if self.stage != "calibrating" and self.tracked_side is None:
            # Совместимость с уже подготовленной единственной базой.
            if len(self.baselines) == 1:
                self.tracked_side = next(iter(self.baselines))
            else:
                self._clear_tracking()
        rows = {s: (self._measure(landmarks, s, aspect_ratio)
                    if self.tracked_side is None or s == self.tracked_side
                    else None) for s in self.FOOT_POINTS}
        self.details = {s: {} for s in rows}
        self.side_lifts = {s: None for s in rows}
        self.current_lift = None
        if self.stage == "calibrating":
            ready = {}
            for s, row in rows.items():
                ref = self._stable_reference(s, row, now)
                if ref is not None:
                    ready[s] = ref
            if ready:
                chosen = max(ready, key=lambda s: median(
                    self._side_quality(r) for _, r in self.samples[s]))
                self.tracked_side = chosen
                self.baselines = {chosen: ready[chosen]}
                for s in self.FOOT_POINTS:
                    self.samples[s].clear()
                self.stage = "down"
                self.last_measurement_time = now
                self.status = "Ready - raise heels"
                print(f"[CalfRaise] Tracking visible side: {chosen}")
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
        # выбранной ноги. Вторую сторону не калибруем до потери рабочей.
        # Во время повтора база неизменна.
        if not active:
            for s, row in rows.items():
                d = self.details[s]
                ref = self.baselines.get(s)
                eligible = (s == self.tracked_side and ref is not None and bool(d) and
                            (d["shift"] > .30 or (d["ankle"] < -.10 and d["body"] < -.08))
                            and d.get("motion_mode") != "foot")
                if eligible:
                    new_ref = self._stable_reference(s, row, now)
                else:
                    self.samples[s].clear()
                    new_ref = self._settled_reference(s, row, now) if s == self.tracked_side else None
                if new_ref is not None:
                    self.baselines[s] = new_ref
                    self.history[s].clear()
                    self.height_history[s].clear()
                    self.samples[s].clear()
                    self.settled_bottom_rows.clear()
                    self.rebase_pending = False
                    self.side_lifts[s] = None
                    self.start_floor[s] = 0.0
                    self.pending_frames = 0
                    self.pending_start_time = None
                    self.pending_side = None
                    self.status = "Reference updated - stand flat"
                    print("[CalfRaise] Settled bottom reference updated")

        candidates = [s for s, v in self.side_lifts.items() if v is not None]
        if not active:
            # После мягкого возврата нужен новый подъём относительно локального
            # нижнего уровня. Неподвижная стопа не запускает следующий повтор.
            for s in candidates:
                if self._soft_bottom_geometry(s):
                    bottom = max(0.0, self.side_lifts[s], self.details[s]["motion"])
                    if bottom <= self.RETURN_THRESHOLD:
                        self.start_floor[s] = 0.0
                    elif self.start_floor[s] > 0:
                        self.start_floor[s] = min(self.start_floor[s], bottom)
            rising = [s for s in candidates
                      if self.side_lifts[s] >= self._start_level(s)
                      and self.details[s]["motion"] >= self._start_level(s)]
            if rising:
                candidates = rising
        # Ногу фиксируем до конца движения — смена стороны не создаёт скачок.
        if active:
            chosen = self.side
        elif (self.pending_side in candidates and
              self.side_lifts[self.pending_side] >= self._start_level(self.pending_side) and
              self.details[self.pending_side]["motion"] >= self._start_level(self.pending_side)):
            chosen = self.pending_side
        else:
            chosen = self.tracked_side if self.tracked_side in candidates else None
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
                    self.soft_return_frames = self.return_frames = 0
                    self.shifted_bottom_rows.clear()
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
            if lift >= self._start_level(chosen) and raw >= self._start_level(chosen):
                if self.pending_side != chosen or self.pending_frames == 0:
                    self.pending_start_time = now
                self.pending_frames = self.pending_frames + 1 if self.pending_side == chosen else 1
                self.pending_side = chosen
                if self.pending_frames >= self.CONFIRM_FRAMES:
                    self.side = chosen
                    self.stage = "going_up"
                    self.rep_start_time = (self.pending_start_time
                                           if self.pending_start_time is not None else now)
                    self.rep_floor = self.start_floor[chosen]
                    self.rebase_pending = False
                    self.settled_bottom_rows.clear()
                    self.shifted_bottom_rows.clear()
                    self._reset_diagnostics()
                    self._collect_diagnostics(chosen)
                    self.peak_lift = max(0.0, height)
                    self.peak_motion = max(lift, raw)
                    self.soft_return_frames = 0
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
                elif (lift >= self.START_THRESHOLD and raw >= self.START_THRESHOLD
                      and not self._soft_bottom_geometry(chosen)):
                    self.recovery_pending = False
            self._collect_diagnostics(chosen)
            self.peak_lift = max(self.peak_lift, height)
            self.peak_motion = max(self.peak_motion, lift)
            self.rep_missing = self.rep_missing or backup_used
            live_diagnostics = {
                k: {"peak": max(v) if v else None, "valid": len(v), "frames": self._diag_frames}
                for k, v in self._diag_values.items()
            }
            live_height = self._height_verdict(self.peak_lift, live_diagnostics, self.rep_missing)
            if self.peak_lift >= self.TARGET_THRESHOLD or (
                    self._attempt_confirmed and live_height["profile_supported"]):
                self.stage = "up"
            self.status = "Lift reached - lower heels" if self.stage == "up" else "Raise heels higher"
            self.return_frames = self.return_frames + 1 if lift <= self.RETURN_THRESHOLD and raw <= self.RETURN_THRESHOLD else 0
            soft_bottom = (not self.recovery_pending
                           and self._soft_bottom_geometry(chosen)
                           and self.peak_motion >= self.SOFT_RETURN_MIN_PEAK
                           and self.peak_motion - max(lift, raw) >= self.SOFT_RETURN_MIN_DROP)
            self.soft_return_frames = self.soft_return_frames + 1 if soft_bottom else 0
            strict_return = self.return_frames >= self.CONFIRM_FRAMES
            soft_return = self.soft_return_frames >= self.SOFT_RETURN_FRAMES
            if self._shifted_bottom(chosen):
                self.shifted_bottom_rows.append(rows[chosen])
            else:
                self.shifted_bottom_rows.clear()
            shifted_return = len(self.shifted_bottom_rows) >= self.SHIFTED_RETURN_FRAMES
            if strict_return or soft_return or shifted_return:
                # A negative signal alone is not proof of returning to the floor.
                d = self.details[chosen]
                # При уходе из кадра лодыжка может резко уйти вниз и вбок,
                # хотя пятка ещё поднята. Такой кадр не доказывает возврат.
                departure = (min(lift, raw) < -.045 and d["ankle"] < -.06
                             and d["shift"] > .08)
                # При небольшом движении человек может начать шаг прямо
                # вперёд/назад почти без бокового сдвига. Даже два кадра
                # низкого сигнала лодыжки тогда не подтверждают спуск пятки.
                heel = d.get("heel")
                heel_values = self._diag_values["heel"]
                short_departure = (
                    self.peak_motion - self.rep_floor <= self.SHORT_CYCLE_MAX
                    and raw <= self.RETURN_THRESHOLD
                    and d["ankle"] <= -self.DEPARTURE_ANKLE_BELOW
                    and heel is not None and heel >= self.DEPARTURE_HEEL_ABOVE
                    and heel - d["ankle"] >= self.DEPARTURE_FOOT_DISAGREEMENT
                    and bool(heel_values)
                    and max(heel_values) - heel < self.DEPARTURE_HEEL_MIN_DROP)
                departure = departure or short_departure
                plausible_return = (not departure and abs(d["ankle"]) <= .20
                                    and d["shift"] <= .18 and abs(d["body"]) <= .10)
                if departure:
                    self._clear_tracking()
                    self.status = "Interrupted movement - recalibrate"
                    return None
                self.rebase_pending = shifted_return or soft_return
                self.settled_bottom_rows.clear()
                if shifted_return and not strict_return and not soft_return:
                    self.start_floor[chosen] = max(0.0, lift, raw)
                    print(f"[CalfRaise] Shifted return: lift={lift:.1%}, peak={self.peak_motion:.1%}")
                elif soft_return and not strict_return:
                    for s in candidates:
                        if self._soft_bottom_geometry(s):
                            self.start_floor[s] = max(0.0, self.side_lifts[s], self.details[s]["motion"])
                    print(f"[CalfRaise] Soft return: lift={lift:.1%}, peak={self.peak_motion:.1%}")
                else:
                    self.start_floor[chosen] = 0.0
                # Амплитуда цикла отделена от порога качества 14%.
                if (plausible_return and now - self.rep_start_time >= self.MIN_REP_DURATION
                        and self.peak_motion - self.rep_floor >= self.MIN_CYCLE_RISE
                        and self._attempt_confirmed):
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
                    self.status = ("Heel lift not confirmed - ignored" if not self._attempt_confirmed
                                   else "Movement too short - ignored" if plausible_return
                                   else "Interrupted movement - ignored")
                    if not self._attempt_confirmed:
                        self.current_errors = []
                        print(f"[CalfRaise] V24 ignored: heel lift not confirmed; geometry_rejected={self._geometry_rejected}, angle_rejected={self._angle_rejected}")
                self.stage = "down"
                self.side = self.pending_side = None
                self.rep_start_time = None
                self.recovery_pending = False
                self.pending_frames = self.return_frames = self.soft_return_frames = 0
                self.peak_lift = self.peak_motion = 0.0
                self.pending_start_time = None
                self.shifted_bottom_rows.clear()
        if self.rep_start_time is not None and not self._attempt_confirmed:
            self.current_errors = []
        return 100 * lift
