import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class GluteBridge(BaseExercise):
    # Экспериментальные пороги для бокового ракурса.
    HEIGHT_ANGLE = 160
    # Предварительные геометрические границы, не спортивные нормативы.
    HIP_HIGH_LIMIT = 8.0
    KNEE_MIN = 55.0
    KNEE_MAX = 115.0
    POSTURE_MIN_FILTERED = 5
    POSTURE_MIN_COVERAGE = 0.60
    POSTURE_MIN_VIOLATIONS = 3
    CALIBRATION_MAX = 155
    CALIBRATION_TILT = 22
    START_DELTA = 12
    RETURN_DELTA = 8
    MIN_VISIBILITY = 0.45
    LOSS_GRACE = 0.65
    MAX_GAP = 1.5
    MIN_MOVEMENT_TIME = 0.30
    # Защита от вставания: плечо служит опорой, а таз должен реально подняться.
    # Доли длины корпуса, не нормативы техники.
    SHOULDER_RISE_LIMIT = 0.30
    SHOULDER_SHIFT_LIMIT = 0.65
    EXIT_CONFIRM_FRAMES = 2
    MIN_HIP_LIFT = 0.06
    ADAPT_MIN_DROP = 18.0
    ADAPT_DROP_FRACTION = 0.45
    ADAPT_MAX_BOTTOM = 150.0
    ADAPT_MAX_TILT = 30.0
    ADAPT_STABLE_SEC = 0.15
    ADAPT_STABLE_RANGE = 5.0
    ADAPT_REVERSAL = 5.0
    SIDES = {"left": (11, 23, 25, 27), "right": (12, 24, 26, 28)}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0  # Достаточная высота подъема.
        self.last_rep_max = None
        self.last_rep_raw_max = None
        self.last_posture = {}
        self.posture_events = []
        self.tracking_lost()

    def reset(self):
        self.__init__()

    def tracking_lost(self):
        self.stage = "waiting"
        self.side = None
        self.status = "Lie flat - keep hips down"
        self.baseline = None
        self.start_angle = None
        self.return_angle = None
        self.calibration = deque(maxlen=5)
        self.anchor_samples = deque(maxlen=5)
        self.shoulder_anchor = None
        self.torso_scale = None
        self.bottom_hip_level = None
        self.hip_lift_confirmed = False
        self.peak_hip_level = None
        self.lift_frames = 0
        self.exit_frames = 0
        self.angle_history = deque(maxlen=3)
        self.raw_angle = None
        self.last_time = None
        self.invalid_since = None
        self.pending_frames = 0
        self.bottom_window = deque()
        self.bottom_min = None
        self.bottom_count = 0
        self.torso_tilt = None
        self.adaptive_return = None
        self.rep_started = None
        self.max_angle = None
        self.raw_max_angle = None
        self.samples = []
        self.tech_history = {"Hip offset": deque(maxlen=3), "Knee": deque(maxlen=3)}
        self.current_errors = []

    def tracking_missing(self, workout_time, reason="Pose missing"):
        self.current_errors = []
        self.raw_angle = None
        self.angle_history.clear()
        self.calibration.clear()
        self.anchor_samples.clear()
        self.exit_frames = 0
        self.lift_frames = 0
        self.pending_frames = 0
        self._clear_bottom()
        self.torso_tilt = None
        self.adaptive_return = None
        for history in self.tech_history.values():
            history.clear()
        if self.stage == "going_up":
            self.samples.append((None, {}))
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE or
                (self.last_time is not None and workout_time - self.last_time > self.MAX_GAP)):
            self.tracking_lost()
            self.invalid_since = workout_time
            self.status = reason + " - recalibrate"
        else:
            self.status = reason + " - paused"

    @staticmethod
    def _point(landmarks, i, aspect):
        if i >= len(landmarks):
            return None
        p = landmarks[i]
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= GluteBridge.MIN_VISIBILITY):
            return None
        return (p.x * aspect, p.y)

    def _candidates(self, landmarks, aspect):
        candidates = {}
        for side, (s, h, k, a) in self.SIDES.items():
            shoulder, hip, knee = [self._point(landmarks, i, aspect) for i in (s, h, k)]
            if any(p is None for p in (shoulder, hip, knee)):
                continue
            torso, thigh = math.dist(shoulder, hip), math.dist(hip, knee)
            if min(torso, thigh) < 0.015 or not 0.25 <= torso / thigh <= 4:
                continue
            # В положении лежа корпус не должен быть почти вертикальным.
            if abs(shoulder[0] - hip[0]) < 0.45 * torso:
                continue
            angle = float(calculate_angle(shoulder, hip, knee))
            if not math.isfinite(angle):
                continue
            candidates[side] = (min(landmarks[i].visibility for i in (s, h, k)), angle,
                                shoulder, hip, knee, self._point(landmarks, a, aspect))
        return candidates

    @staticmethod
    def _torso_tilt(candidate):
        shoulder, hip = candidate[2], candidate[3]
        return math.degrees(math.atan2(abs(hip[1] - shoulder[1]),
                                       abs(hip[0] - shoulder[0])))

    @staticmethod
    def _hip_level(candidate):
        # Чем выше таз относительно плеча, тем больше значение.
        return candidate[2][1] - candidate[3][1]

    def _outside_support(self, candidate):
        if self.shoulder_anchor is None or not self.torso_scale:
            return False
        shoulder = candidate[2]
        rise = (self.shoulder_anchor[1] - shoulder[1]) / self.torso_scale
        shift = abs(shoulder[0] - self.shoulder_anchor[0]) / self.torso_scale
        return rise > self.SHOULDER_RISE_LIMIT or shift > self.SHOULDER_SHIFT_LIMIT

    def _observe_lift(self, candidate):
        if self.bottom_hip_level is None or not self.torso_scale:
            return
        level = self._hip_level(candidate)
        self.peak_hip_level = level if self.peak_hip_level is None else max(self.peak_hip_level, level)
        lift = (level - self.bottom_hip_level) / self.torso_scale
        self.lift_frames = self.lift_frames + 1 if lift >= self.MIN_HIP_LIFT else 0
        if self.lift_frames >= 2:
            self.hip_lift_confirmed = True

    def _cancel_rep(self, reason):
        print(f"[Ягодичный мостик] Сброс: {reason}")
        self.tracking_lost()
        self.status = "Lie flat - recalibrate"

    def _set_baseline(self, value, adapted=False):
        self.baseline = value
        delta = 9 if adapted or value > 145 else self.START_DELTA
        self.start_angle = value + delta
        self.return_angle = value + min(self.RETURN_DELTA, delta - 4)

    def _clear_bottom(self):
        self.bottom_window.clear()
        self.bottom_min = None
        self.bottom_count = 0

    def _adaptive_bottom(self, angle, workout_time):
        """Подтверждаем нижнюю точку по спаду и остановке/развороту.
        Это оценка амплитуды, а не доказательство контакта таза с полом.
        """
        drop = max(self.ADAPT_MIN_DROP,
                   self.ADAPT_DROP_FRACTION * (self.max_angle - self.baseline))
        self.adaptive_return = min(self.ADAPT_MAX_BOTTOM, self.max_angle - drop)
        near_bottom = (self.torso_tilt <= self.ADAPT_MAX_TILT and
                       abs(self.raw_angle - angle) <= 8)
        eligible = near_bottom and angle <= self.adaptive_return
        if eligible:
            self.bottom_count += 1
            self.bottom_min = angle if self.bottom_min is None else min(self.bottom_min, angle)
            self.bottom_window.append((workout_time, angle))
            while (len(self.bottom_window) > 1 and
                   self.bottom_window[1][0] <= workout_time - self.ADAPT_STABLE_SEC):
                self.bottom_window.popleft()
            vals = [a for _, a in self.bottom_window]
            stable = (len(vals) >= 5 and
                      workout_time - self.bottom_window[0][0] >= self.ADAPT_STABLE_SEC and
                      max(vals) - min(vals) <= self.ADAPT_STABLE_RANGE)
            if stable:
                return median(vals)
        # Если в нижней точке не было паузы, подтверждаем смену направления.
        if (near_bottom and self.bottom_min is not None and self.bottom_count >= 3
                and angle >= self.bottom_min + self.ADAPT_REVERSAL
                and self.raw_angle >= self.bottom_min + self.ADAPT_REVERSAL):
            return self.bottom_min
        if not eligible:
            self._clear_bottom()
        return None

    def _sample(self, angle, candidate):
        _, _, shoulder, hip, knee, ankle = candidate
        dx, dy = knee[0] - shoulder[0], knee[1] - shoulder[1]
        length = math.hypot(dx, dy)
        values = {"Hip offset": None, "Knee": None}
        if length >= 0.03 and abs(dx) >= 0.5 * length:
            # Положительное значение: таз выше линии плечо–колено.
            cross = dx * (hip[1] - shoulder[1]) - dy * (hip[0] - shoulder[0])
            values["Hip offset"] = -math.copysign(1, dx) * cross / length**2 * 100
        if ankle is not None and math.dist(knee, ankle) >= 0.015:
            value = float(calculate_angle(hip, knee, ankle))
            if math.isfinite(value):
                values["Knee"] = value
        filtered = {}
        for key, value in values.items():
            history = self.tech_history[key]
            if value is None:
                history.clear()
            else:
                history.append(value)
            filtered[key] = (value, median(history) if len(history) == 3 else None)
        self.samples.append((angle, filtered))

    def _summarize(self):
        # Только кадры около максимального угла подъема (не нижняя фаза).
        top = [stats for angle, stats in self.samples
               if angle is not None and angle >= self.max_angle - 10]
        result = {}
        for key in self.tech_history:
            pairs = [stats.get(key, (None, None)) for stats in top]
            vals = [f for _, f in pairs if f is not None]
            result[key] = {"value": median(vals) if vals else None,
                           "frames": len(top), "valid": sum(v is not None for v, _ in pairs),
                           "filtered": len(vals)}
        return result

    def _evaluate_posture(self, workout_time):
        """Оценка после завершения движения; не меняет автомат стадий."""
        self.posture_events = []
        # При переразгибании угол снова уменьшается. Поэтому для высокого
        # таза проверяем всю активную фазу, а не только окрестность max_angle.
        hip_pairs = [stats.get("Hip offset", (None, None)) for _, stats in self.samples]
        hip_values = [f for _, f in hip_pairs if f is not None]
        high_stats = {"value": max(hip_values) if hip_values else None,
                      "frames": len(hip_pairs),
                      "valid": sum(v is not None for v, _ in hip_pairs),
                      "filtered": len(hip_values)}
        self.last_posture["Hip high"] = high_stats
        hip_ok = self._measurement_sufficient(high_stats, self.POSTURE_MIN_FILTERED,
                                               self.POSTURE_MIN_COVERAGE)
        high_count = sum(v > self.HIP_HIGH_LIMIT for v in hip_values)
        if hip_ok and high_count >= self.POSTURE_MIN_VIOLATIONS:
            self.log_error("bridge_hips_too_high", workout_time)
            self.current_errors.append("Hips too high")
            self.posture_events.append(("bridge_hips_too_high", high_stats["value"], "%", f"> {self.HIP_HIGH_LIMIT:g}%"))
        # При неполном подъеме угол колена зависит от фазы движения.
        # Не штрафуем положение стоп по такому измерению.
        if self.max_angle < self.HEIGHT_ANGLE:
            return False
        top = [stats for angle, stats in self.samples
               if angle is not None and angle >= self.max_angle - 10]
        knee_values = [f for stats in top for _, f in [stats.get("Knee", (None, None))]
                       if f is not None]
        knee_stats = self.last_posture["Knee"]
        # Пропуски могут приходиться на верхнюю точку: учитываем их
        # консервативно при оценке полноты, не меняя старый вывод измерений.
        coverage_stats = dict(knee_stats, frames=knee_stats["frames"] +
                              sum(angle is None for angle, _ in self.samples))
        knee_ok = self._measurement_sufficient(coverage_stats, self.POSTURE_MIN_FILTERED,
                                                self.POSTURE_MIN_COVERAGE)
        if knee_ok:
            value = knee_stats["value"]
            low = value < self.KNEE_MIN and sum(v < self.KNEE_MIN for v in knee_values) >= self.POSTURE_MIN_VIOLATIONS
            high = value > self.KNEE_MAX and sum(v > self.KNEE_MAX for v in knee_values) >= self.POSTURE_MIN_VIOLATIONS
            if low or high:
                self.log_error("bridge_knee_position", workout_time)
                self.current_errors.append("Adjust foot position")
                self.posture_events.append(("bridge_knee_position", value, "°", f"{self.KNEE_MIN:g}–{self.KNEE_MAX:g}°"))
        return hip_ok and knee_ok

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        self.current_errors = []
        if (self.last_time is not None and
                (workout_time < self.last_time or workout_time - self.last_time > self.MAX_GAP)) or (
                self.invalid_since is not None and workout_time - self.invalid_since >= self.LOSS_GRACE):
            self.tracking_lost()
        candidates = self._candidates(landmarks, aspect_ratio)
        if self.stage == "waiting" and candidates:
            # Не сбрасываем калибровку при каждом небольшом изменении visibility.
            eligible = {s: c for s, c in candidates.items()
                        if c[1] <= self.CALIBRATION_MAX and self._torso_tilt(c) <= self.CALIBRATION_TILT}
            pool = eligible or candidates
            if self.side not in pool:
                self.side = max(pool, key=lambda s: pool[s][0])
                self.angle_history.clear()
                self.calibration.clear()
                self.anchor_samples.clear()
        # После калибровки не меняем сторону посреди движения.
        if self.side not in candidates:
            self.tracking_missing(workout_time, "Body not reliable")
            return None
        candidate = candidates[self.side]
        self.last_time = workout_time
        self.invalid_since = None
        self.raw_angle = candidate[1]
        self.angle_history.append(self.raw_angle)
        angle = median(self.angle_history)
        self.torso_tilt = self._torso_tilt(candidate)
        if self.stage != "waiting":
            # Не допускаем завершения повторения в кадре, где плечо
            # уже покинуло опору. Два кадра подтверждают выход из позы.
            if self._outside_support(candidate):
                self.exit_frames += 1
                self.pending_frames = 0
                self.lift_frames = 0
                self._clear_bottom()
                self.angle_history.clear()
                for history in self.tech_history.values():
                    history.clear()
                if self.stage == "going_up":
                    self.samples.append((None, {}))
                if self.exit_frames >= self.EXIT_CONFIRM_FRAMES:
                    self._cancel_rep("выход из положения лежа")
                else:
                    self.status = "Keep shoulders on floor"
                return angle
            self.exit_frames = 0
        if self.stage == "waiting":
            tilt = self.torso_tilt
            if (angle <= self.CALIBRATION_MAX and self.raw_angle <= self.CALIBRATION_MAX
                    and tilt <= self.CALIBRATION_TILT):
                self.calibration.append(angle)
                self.anchor_samples.append((candidate[2][0], candidate[2][1],
                                            math.dist(candidate[2], candidate[3]),
                                            self._hip_level(candidate)))
                self.status = f"Calibrating bottom {len(self.calibration)}/5"
                if len(self.calibration) == 5 and max(self.calibration) - min(self.calibration) <= 8:
                    self._set_baseline(median(self.calibration))
                    self.shoulder_anchor = tuple(median(row[i] for row in self.anchor_samples)
                                                 for i in (0, 1))
                    self.torso_scale = median(row[2] for row in self.anchor_samples)
                    self.bottom_hip_level = median(row[3] for row in self.anchor_samples)
                    self.stage = "down"
                    print("[Ягодичный мостик] Исходное положение подтверждено")
                    self.status = "Ready - lift hips"
            else:
                self.calibration.clear()
                self.anchor_samples.clear()
                self.status = f"Lie flat - angle {angle:.0f}, tilt {tilt:.0f}"
            return angle
        if self.stage == "down":
            # Если после адаптивного завершения таз продолжил опускаться,
            # уточняем базу вниз; вверх без завершенного цикла ее не двигаем.
            if (self.torso_tilt <= self.ADAPT_MAX_TILT and
                    len(self.angle_history) == 3 and
                    max(self.angle_history) <= self.baseline - 3 and
                    max(self.angle_history) - min(self.angle_history) <= 5):
                self._set_baseline(angle, adapted=True)
                self.bottom_hip_level = self._hip_level(candidate)
            # Учитываем реальный подъем уже с первых кадров движения.
            if angle < self.start_angle and self.raw_angle < self.start_angle:
                if angle <= self.return_angle:
                    self.bottom_hip_level = min(self.bottom_hip_level, self._hip_level(candidate))
                self.lift_frames = 0
                self.hip_lift_confirmed = False
                self.peak_hip_level = None
            self.status = f"Ready - lift hips (start {self.start_angle:.0f})"
            if angle >= self.start_angle and self.raw_angle >= self.start_angle:
                self.pending_frames += 1
                if self.pending_frames < 2:
                    self._observe_lift(candidate)
                if self.pending_frames >= 2:
                    self.stage = "going_up"
                    self.rep_started = workout_time
                    self.max_angle = angle
                    self.raw_max_angle = self.raw_angle
                    self.pending_frames = 0
                    self.samples = []
                    self._clear_bottom()
                    self.adaptive_return = None
                    for history in self.tech_history.values():
                        history.clear()
            else:
                self.pending_frames = 0
        if self.stage == "going_up":
            self._observe_lift(candidate)
            self.max_angle = max(self.max_angle, angle)
            self.raw_max_angle = max(self.raw_max_angle, self.raw_angle)
            self._sample(angle, candidate)
            self.status = (f"Height OK - lower to {self.return_angle:.0f}"
                           if self.max_angle >= self.HEIGHT_ANGLE
                           else f"Lift hips - target {self.HEIGHT_ANGLE:g} deg")
            finish = self.return_angle
            # Угол может уменьшиться и при переразгибании. Для завершения
            # нужен спад высоты таза, а не только уменьшение угла.
            # Движение без подъема не блокируем здесь: оно будет явно
            # отклонено ниже при попытке завершения.
            lowered = (not self.hip_lift_confirmed or
                       self.peak_hip_level - self._hip_level(candidate) >=
                       self.MIN_HIP_LIFT * self.torso_scale)
            if (lowered and self.torso_tilt <= self.ADAPT_MAX_TILT
                    and angle <= finish and self.raw_angle <= finish):
                self.pending_frames += 1
            else:
                self.pending_frames = 0
            if lowered:
                adapted_bottom = self._adaptive_bottom(angle, workout_time)
            else:
                self._clear_bottom()
                adapted_bottom = None
            if self.pending_frames >= 2 or adapted_bottom is not None:
                if not self.hip_lift_confirmed:
                    self._cancel_rep("нет подтвержденного подъема таза")
                    return angle
                if workout_time - self.rep_started >= self.MIN_MOVEMENT_TIME:
                    print(f"[Ягодичный мостик] Длительность повторения: {workout_time - self.rep_started:.2f} с")
                    errors_before = self.errors
                    self.counter += 1
                    self.last_rep_max = self.max_angle
                    self.last_rep_raw_max = self.raw_max_angle
                    self.last_posture = self._summarize()
                    checks_complete = self._evaluate_posture(workout_time)
                    if self.max_angle >= self.HEIGHT_ANGLE:
                        self.correct_counter += 1
                        self.status = "Rep counted - height OK"
                    elif any(code == "bridge_hips_too_high" for code, *_ in self.posture_events):
                        # Беззнаковый угол не отличает чрезмерный подъем от недоподъема.
                        self.status = "Rep counted - hips too high"
                    else:
                        self.log_error("bridge_not_high_enough", workout_time)
                        self.current_errors.insert(0, "Hips not high enough")
                        self.status = "Rep counted - lift hips higher"
                    self._record_rep_quality(errors_before, checks_complete)
                else:
                    self.status = "Movement too short - ignored"
                if adapted_bottom is not None and self.pending_frames < 2:
                    self._set_baseline(adapted_bottom, adapted=True)
                    self.status += " (adaptive bottom)"
                self.stage = "down"
                self.bottom_hip_level = self._hip_level(candidate)
                self.hip_lift_confirmed = False
                self.peak_hip_level = None
                self.lift_frames = 0
                self.pending_frames = 0
                self.rep_started = None
                self.samples = []
                self._clear_bottom()
                self.adaptive_return = None
        return angle
