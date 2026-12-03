import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle

class BaseExercise:
    def __init__(self):
        self.counter = 0
        self.stage = "up"
        self.errors = 0
        self.current_errors = []
        
        # НОВОЕ: Словарь для статистики ошибок для БД
        # Формат: { "error_type": {"count": 1, "first_sec": 12.5} }
        self.error_stats = {}
        self._reset_rep_quality()
        
    def reset(self):
        self.counter = 0
        self.stage = "up"
        self.errors = 0
        self.current_errors = []
        self.error_stats = {}
        self._reset_rep_quality()

    def _reset_rep_quality(self):
        # Используется только упражнениями, подключенными к оценке повторений.
        self.correct_reps = 0
        self.incorrect_reps = 0
        self.unassessed_reps = 0
        self.last_rep_quality = None

    @staticmethod
    def _measurement_sufficient(stats, min_filtered, min_coverage=0.60):
        frames = stats.get("frames", 0)
        filtered = stats.get("filtered", 0)
        return (frames > 0 and filtered >= min_filtered
                and filtered / frames >= min_coverage)

    def _record_rep_quality(self, errors_before, checks_complete):
        """Один вызов на завершенное повторение, после регистрации всех ошибок."""
        if self.errors > errors_before:
            self.incorrect_reps += 1
            self.last_rep_quality = "incorrect"
        elif checks_complete:
            self.correct_reps += 1
            self.last_rep_quality = "correct"
        else:
            self.unassessed_reps += 1
            self.last_rep_quality = "unassessed"

    # НОВЫЙ МЕТОД: Централизованная запись ошибки
    def log_error(self, error_type, workout_time):
        self.errors += 1
        if error_type not in self.error_stats:
            self.error_stats[error_type] = {
                "count": 1,
                "first_sec": round(workout_time, 1)
            }
        else:
            self.error_stats[error_type]["count"] += 1

class _SquatPosture:
    SIDES = ((7, 11, 23), (8, 12, 24))
    ACTIVE = ("going_down", "down")
    VISIBILITY = 0.45
    LEAN_LIMIT = 35.0
    ALIGN_LIMIT = 135.0
    MIN_FILTERED = 5
    MIN_COVERAGE = 0.60
    MIN_VIOLATIONS = 3

    def __init__(self):
        self.clear()

    def clear(self):
        self.history = {name: [deque(maxlen=3), deque(maxlen=3)]
                        for name in ("Lean", "Align")}
        self.values = {"Lean": [], "Align": []}
        self.frames = 0
        self.valid = {"Lean": 0, "Align": 0}

    def measure(self, landmarks, aspect):
        self.frames += 1

        def point(i):
            p = landmarks[i]
            if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                    and 0 <= p.x <= 1 and 0 <= p.y <= 1
                    and (p.visibility or 0) >= self.VISIBILITY):
                return None
            return (p.x * aspect, p.y, p.visibility)

        candidates = {"Lean": [], "Align": []}
        for side, (ear_i, shoulder_i, hip_i) in enumerate(self.SIDES):
            ear, sh, hip = map(point, (ear_i, shoulder_i, hip_i))
            if sh is None or hip is None:
                continue
            dx, dy = sh[0] - hip[0], sh[1] - hip[1]
            length = math.hypot(dx, dy)
            if length < 0.03:
                continue
            lean = math.degrees(math.atan2(abs(dx), -dy))
            candidates["Lean"].append((min(sh[2], hip[2]), side, lean))
            if ear is None:
                continue
            ex, ey = ear[0] - sh[0], ear[1] - sh[1]
            elen = math.hypot(ex, ey)
            if elen < 0.015:
                continue
            cosine = max(-1.0, min(1.0, (-dx*ex - dy*ey)/(length*elen)))
            align = math.degrees(math.acos(cosine))
            candidates["Align"].append((min(ear[2], sh[2], hip[2]), side, align))
        for name, options in candidates.items():
            present = {side for _, side, _ in options}
            for side in range(2):
                if side not in present:
                    self.history[name][side].clear()
            if not options:
                continue
            self.valid[name] += 1
            for _, side, value in options:
                self.history[name][side].append(value)
            _, side, _ = max(options, key=lambda row: row[0])
            history = self.history[name][side]
            if len(history) == 3:
                self.values[name].append(median(history))

    def missing(self):
        for histories in self.history.values():
            for history in histories:
                history.clear()

    def snapshot(self):
        """Данные для отладки последнего завершенного повторения."""
        return {
            name: {
                "value": aggregate(self.values[name]) if self.values[name] else None,
                "valid": self.valid[name],
                "frames": self.frames,
                "filtered": len(self.values[name]),
            }
            for name, aggregate in (("Lean", max), ("Align", min))
        }

    def register_errors(self, exercise, workout_time):
        """Вызывается ровно один раз после увеличения счетчика.

        Не меняет состояние, углы, счетчик и фильтры упражнения.
        Порог применяется к уже медианно отфильтрованным измерениям.
        """
        warnings = []
        checks = (
            ("Lean", max, lambda value: value > self.LEAN_LIMIT,
             "squat_excessive_lean", "Не наклоняйте корпус слишком сильно"),
            ("Align", min, lambda value: value < self.ALIGN_LIMIT,
             "squat_upper_body_alignment", "Держите голову и корпус на одной линии"),
        )
        for name, aggregate, violates, code, message in checks:
            vals = self.values[name]
            if not exercise._measurement_sufficient(
                    {"frames": self.frames, "filtered": len(vals)},
                    self.MIN_FILTERED, self.MIN_COVERAGE):
                continue
            value = aggregate(vals)
            if sum(violates(v) for v in vals) >= self.MIN_VIOLATIONS:
                exercise.log_error(code, workout_time)
                exercise.current_errors.append(message)
                warnings.append((code, name, value))
        return warnings


class Squat(BaseExercise):
    # Экспериментальные пороги для бокового ракурса.
    START_ANGLE = 145
    DEPTH_ANGLE = 105
    FINISH_ANGLE = 155
    MIN_VISIBILITY = 0.45
    STANDING_FRAMES = 3
    CONFIRM_FRAMES = 2
    MAX_GAP = 1.5
    LOSS_GRACE = 0.65
    MIN_MOVEMENT_TIME = 0.25

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.posture_enabled = True
        self._posture = _SquatPosture()
        self.last_posture = None
        self.posture_events = []
        self.last_rep_min = None
        self.last_rep_raw_min = None
        self.tracking_lost()

    def reset(self):
        self.__init__()

    def tracking_lost(self):
        # Сбрасываем только незавершенное движение, не статистику.
        self.stage = "waiting"
        self.standing_frames = 0
        self.side = None
        self.current_errors = []
        self.angle_history = deque(maxlen=3)
        self.pending_stage = None
        self.pending_frames = 0
        self.last_time = None
        self.rep_started = None
        self.min_angle = None
        self.raw_min_angle = None
        self.raw_angle = None
        self.status = "Stand up to calibrate"
        self.invalid_since = None

    def tracking_missing(self, workout_time, reason="Pose missing"):
        if self.stage in self._posture.ACTIVE:
            self._posture.frames += 1
        self.current_errors = []
        self.pending_stage = None
        self.pending_frames = 0
        self.standing_frames = 0
        self.raw_angle = None
        self.angle_history.clear()
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE or
                (self.last_time is not None and
                 workout_time - self.last_time > self.MAX_GAP)):
            self.tracking_lost()
            self.invalid_since = workout_time
            self.status = reason + " - stand up"
        else:
            self.status = reason + " - paused"
        self._posture.missing()
        if self.stage not in self._posture.ACTIVE:
            self._posture.clear()

    def _confirmed(self, target):
        if target is None:
            self.pending_stage = None
            self.pending_frames = 0
            return False
        if self.pending_stage != target:
            self.pending_stage = target
            self.pending_frames = 1
        else:
            self.pending_frames += 1
        if self.pending_frames < self.CONFIRM_FRAMES:
            return False
        self.pending_stage = None
        self.pending_frames = 0
        return True

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        """Сначала неизмененный подсчет, затем независимая оценка корпуса."""
        stage_before = self.stage
        reps_before = self.counter
        errors_before = self.errors
        self.posture_events = []
        angle = self._process_repetition(landmarks, workout_time, aspect_ratio)
        posture = self._posture
        if stage_before not in posture.ACTIVE:
            posture.clear()
        if angle is None:
            posture.missing()
        elif self.stage in posture.ACTIVE or self.counter > reps_before:
            posture.measure(landmarks, aspect_ratio)
        if self.counter > reps_before:
            self.last_posture = posture.snapshot()
            if self.posture_enabled:
                self.posture_events = posture.register_errors(self, workout_time)
            checks_complete = self.posture_enabled and all(
                self._measurement_sufficient(self.last_posture[name], posture.MIN_FILTERED, posture.MIN_COVERAGE)
                for name in ("Lean", "Align")
            )
            self._record_rep_quality(errors_before, checks_complete)
            posture.clear()
        elif self.stage not in posture.ACTIVE:
            posture.clear()
        return angle

    def _process_repetition(self, landmarks, workout_time, aspect_ratio=1.0):
        self.current_errors = []
        if self.last_time is not None and (
            workout_time - self.last_time > self.MAX_GAP
            or workout_time < self.last_time
        ):
            self.tracking_lost()
        if (self.invalid_since is not None and
                workout_time - self.invalid_since >= self.LOSS_GRACE):
            self.tracking_lost()

        candidates = {}
        for side, indices in {"left": (23, 25, 27), "right": (24, 26, 28)}.items():
            points = [landmarks[i] for i in indices]
            if any(pt is None for pt in points):
                continue
            if any(not (math.isfinite(pt.x) and math.isfinite(pt.y)
                        and 0 <= pt.x <= 1 and 0 <= pt.y <= 1
                        and (getattr(pt, "visibility", 0) or 0) >= self.MIN_VISIBILITY)
                   for pt in points):
                continue
            hip, knee, ankle = [(pt.x * aspect_ratio, pt.y) for pt in points]
            thigh, shin = math.dist(hip, knee), math.dist(knee, ankle)
            if min(thigh, shin) < 0.015 or not 0.25 <= thigh / shin <= 4.0:
                continue
            angle = float(calculate_angle(hip, knee, ankle))
            if math.isfinite(angle):
                candidates[side] = (min(pt.visibility for pt in points), angle)

        if not candidates:
            self.tracking_missing(workout_time, "Leg not reliable")
            return None

        # Рабочую ногу не переключаем посреди повторения: это может
        # породить искусственный скачок угла. В исходной позе смена допустима.
        if self.side is None or (self.side not in candidates and self.stage in ("waiting", "up")):
            if self.side is not None:
                self.tracking_lost()
            self.side = max(candidates, key=lambda s: candidates[s][0])
        if self.side not in candidates:
            self.tracking_missing(workout_time, "Working leg hidden")
            return None

        self.last_time = workout_time
        self.invalid_since = None
        self.raw_angle = candidates[self.side][1]
        self.angle_history.append(self.raw_angle)
        angle = median(self.angle_history)

        if self.stage == "waiting":
            self.status = "Stand up to calibrate"
            if self.raw_angle >= self.FINISH_ANGLE and angle >= self.FINISH_ANGLE:
                self.standing_frames += 1
            else:
                self.standing_frames = 0
            if self.standing_frames >= self.STANDING_FRAMES:
                self.stage = "up"
                self.status = "Ready - squat"
            return angle

        if self.stage == "up":
            self.status = "Ready - squat"
            if self._confirmed("going_down" if angle < self.START_ANGLE and self.raw_angle < self.START_ANGLE else None):
                self.stage = "going_down"
                self.rep_started = workout_time
                self.min_angle = angle
                self.raw_min_angle = self.raw_angle
                self.status = "Go deeper"
        if self.stage in ("going_down", "down"):
            self.min_angle = min(self.min_angle, angle)
            self.raw_min_angle = min(self.raw_min_angle, self.raw_angle)
            self.status = "Depth OK - stand up" if self.stage == "down" else "Go deeper"
            # Медиана трех кадров уже подтверждает глубину; не добавляем
            # еще два кадра ожидания в самой нижней точке.
            if self.stage == "going_down" and angle <= self.DEPTH_ANGLE:
                self.stage = "down"
                self.pending_stage = None
                self.pending_frames = 0
                self.status = "Depth OK - stand up"
            if self._confirmed("up" if angle >= self.FINISH_ANGLE and self.raw_angle >= self.FINISH_ANGLE else None):
                if workout_time - self.rep_started >= self.MIN_MOVEMENT_TIME:
                    # Любое завершенное движение считается повторением.
                    # Достаточная глубина и ошибки учитываются отдельно.
                    self.counter += 1
                    self.last_rep_min = self.min_angle
                    self.last_rep_raw_min = self.raw_min_angle
                    if self.stage == "down":
                        self.correct_counter += 1
                        self.status = "Rep counted - depth OK"
                    else:
                        self.current_errors.append("Сядьте глубже")
                        self.log_error("squat_not_deep_enough", workout_time)
                        self.status = "Squat too shallow"
                self.stage = "up"
                self.rep_started = None
        return angle


class PushUp(BaseExercise):
    """Отжимания сбоку: classic (с носков) или knees (с колен)."""
    START_ANGLE = 150
    DEPTH_ANGLE = 100
    FINISH_ANGLE = 160
    MIN_VISIBILITY = 0.45
    STANDING_FRAMES = 3  # калибровка в верхнем положении
    CONFIRM_FRAMES = 2
    MAX_GAP = 1.5
    LOSS_GRACE = 0.65
    MIN_MOVEMENT_TIME = 0.25
    SIDE_SWITCH_MARGIN = 0.15  # экспериментальный запас видимости
    SIDE_SWITCH_FRAMES = 3
    # Предварительные пороги, требуют проверки на реальных видео обоих режимов.
    HIP_HIGH_LIMIT = -10.0
    HIP_SAG_LIMIT = 12.0
    HEAD_ALIGN_LIMIT = 140.0
    POSTURE_MIN_FILTERED = 5
    POSTURE_MIN_COVERAGE = 0.60
    POSTURE_MIN_VIOLATIONS = 3

    def __init__(self, mode="classic"):
        if mode not in ("classic", "knees"):
            raise ValueError("PushUp mode must be classic or knees")
        super().__init__()
        self.mode = mode
        # Экспериментальный порог глубины для выбранного варианта.
        self.DEPTH_ANGLE = 110 if mode == "knees" else 100
        self.correct_counter = 0
        self.last_rep_min = None
        self.last_rep_raw_min = None
        self.last_posture = {}
        self.posture_events = []
        self.tracking_lost()

    def reset(self):
        self.__init__(mode=self.mode)

    def tracking_lost(self):
        # Сбрасываем только незавершенное движение, не статистику.
        self.stage = "waiting"
        self.standing_frames = 0
        self.side = None
        self.preferred_side = None
        self.preferred_frames = 0
        self.current_errors = []
        self.angle_history = deque(maxlen=3)
        self.pending_stage = None
        self.pending_frames = 0
        self.last_time = None
        self.rep_started = None
        self.min_angle = None
        self.raw_min_angle = None
        self.raw_angle = None
        self.status = "Straighten arms to calibrate"
        self.invalid_since = None
        self._clear_posture()

    def tracking_missing(self, workout_time, reason="Pose missing"):
        self.current_errors = []
        self.preferred_side = None
        self.preferred_frames = 0
        self.pending_stage = None
        self.pending_frames = 0
        self.standing_frames = 0
        self.raw_angle = None
        self.angle_history.clear()
        if self.stage in ("going_down", "down"):
            self._posture_frames += 1
        self._posture_missing()
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE or
                (self.last_time is not None and
                 workout_time - self.last_time > self.MAX_GAP)):
            self.tracking_lost()
            self.invalid_since = workout_time
            self.status = reason + " - straighten arms"
        else:
            self.status = reason + " - paused"

    def _confirmed(self, target):
        if target is None:
            self.pending_stage = None
            self.pending_frames = 0
            return False
        if self.pending_stage != target:
            self.pending_stage = target
            self.pending_frames = 1
        else:
            self.pending_frames += 1
        if self.pending_frames < self.CONFIRM_FRAMES:
            return False
        self.pending_stage = None
        self.pending_frames = 0
        return True

    def _process_reps(self, landmarks, workout_time, aspect_ratio=1.0):
        self.current_errors = []
        if self.last_time is not None and (
            workout_time - self.last_time > self.MAX_GAP
            or workout_time < self.last_time
        ):
            self.tracking_lost()
        if (self.invalid_since is not None and
                workout_time - self.invalid_since >= self.LOSS_GRACE):
            self.tracking_lost()

        candidates = {}
        for side, indices in {"left": (11, 13, 15), "right": (12, 14, 16)}.items():
            points = [landmarks[i] for i in indices]
            if any(pt is None for pt in points):
                continue
            if any(not (math.isfinite(pt.x) and math.isfinite(pt.y)
                        and 0 <= pt.x <= 1 and 0 <= pt.y <= 1
                        and (getattr(pt, "visibility", 0) or 0) >= self.MIN_VISIBILITY)
                   for pt in points):
                continue
            shoulder, elbow, wrist = [(pt.x * aspect_ratio, pt.y) for pt in points]
            upper, forearm = math.dist(shoulder, elbow), math.dist(elbow, wrist)
            if min(upper, forearm) < 0.015 or not 0.25 <= upper / forearm <= 4.0:
                continue
            angle = float(calculate_angle(shoulder, elbow, wrist))
            if math.isfinite(angle):
                candidates[side] = (min(pt.visibility for pt in points), angle)

        if not candidates:
            self.tracking_missing(workout_time, "Arm not reliable")
            return None

        # Рабочую руку не переключаем посреди повторения: это может
        # породить искусственный скачок угла. В исходной позе смена допустима.
        if self.side is None or (self.side not in candidates and self.stage in ("waiting", "up")):
            if self.side is not None:
                self.tracking_lost()
            self.side = max(candidates, key=lambda s: candidates[s][0])
        if self.side not in candidates:
            self.tracking_missing(workout_time, "Working arm hidden")
            return None

        # Пока обе руки выпрямлены, можно заранее выбрать лучше видимую.
        # В процессе повторения сторона фиксирована; случайное отличие
        # видимости одного кадра не вызывает переключение.
        best = max(candidates, key=lambda s: candidates[s][0])
        if (self.stage in ("waiting", "up") and best != self.side
                and candidates[best][0] >= candidates[self.side][0] + self.SIDE_SWITCH_MARGIN
                and candidates[best][1] >= self.FINISH_ANGLE
                and candidates[self.side][1] >= self.FINISH_ANGLE):
            if self.preferred_side == best:
                self.preferred_frames += 1
            else:
                self.preferred_side = best
                self.preferred_frames = 1
            if self.preferred_frames >= self.SIDE_SWITCH_FRAMES:
                previous_stage = self.stage
                self.tracking_lost()
                self.side = best
                # Три кадра обеих выпрямленных рук уже подтверждены.
                if previous_stage == "up":
                    self.stage = "up"
        else:
            self.preferred_side = None
            self.preferred_frames = 0

        self.last_time = workout_time
        self.invalid_since = None
        self.raw_angle = candidates[self.side][1]
        self.angle_history.append(self.raw_angle)
        angle = median(self.angle_history)

        if self.stage == "waiting":
            self.status = "Straighten arms to calibrate"
            if self.raw_angle >= self.FINISH_ANGLE and angle >= self.FINISH_ANGLE:
                self.standing_frames += 1
            else:
                self.standing_frames = 0
            if self.standing_frames >= self.STANDING_FRAMES:
                self.stage = "up"
                self.status = "Ready - push up"
            return angle

        if self.stage == "up":
            self.status = "Ready - push up"
            if self._confirmed("going_down" if angle < self.START_ANGLE and self.raw_angle < self.START_ANGLE else None):
                self.stage = "going_down"
                self.rep_started = workout_time
                self.min_angle = angle
                self.raw_min_angle = self.raw_angle
                self.status = f"Lowering - target {self.DEPTH_ANGLE} deg"
        if self.stage in ("going_down", "down"):
            self.min_angle = min(self.min_angle, angle)
            self.raw_min_angle = min(self.raw_min_angle, self.raw_angle)
            self.status = "Depth OK - push up" if self.stage == "down" else f"Lowering - target {self.DEPTH_ANGLE} deg"
            # Медиана трех кадров уже подтверждает глубину; не добавляем
            # еще два кадра ожидания в самой нижней точке.
            if self.stage == "going_down" and angle <= self.DEPTH_ANGLE:
                self.stage = "down"
                self.pending_stage = None
                self.pending_frames = 0
                self.status = "Depth OK - push up"
            if self._confirmed("up" if angle >= self.FINISH_ANGLE and self.raw_angle >= self.FINISH_ANGLE else None):
                if workout_time - self.rep_started >= self.MIN_MOVEMENT_TIME:
                    # Любое завершенное движение считается повторением.
                    # Достаточная глубина и ошибки учитываются отдельно.
                    self.counter += 1
                    self.last_rep_min = self.min_angle
                    self.last_rep_raw_min = self.raw_min_angle
                    if self.stage == "down":
                        self.correct_counter += 1
                        self.status = "Rep counted - depth OK"
                    else:
                        self.current_errors.append("Опуститесь ниже")
                        self.log_error("pushup_not_deep_enough", workout_time)
                        self.status = "Push-up too shallow"
                self.stage = "up"
                self.rep_started = None
        return angle

    # Независимая оценка корпуса: ошибки записываются только в конце повторения.
    def _clear_posture(self):
        self._posture_frames = 0
        self._posture_valid = {name: 0 for name in ("Hip", "Align")}
        self._posture_history = {name: [deque(maxlen=3), deque(maxlen=3)]
                                 for name in ("Hip", "Align")}
        self._posture_values = {name: [] for name in ("Hip", "Align")}

    def _posture_missing(self):
        for histories in self._posture_history.values():
            for history in histories:
                history.clear()

    def _measure_posture(self, landmarks, aspect_ratio):
        self._posture_frames += 1

        def point(i):
            p = landmarks[i]
            if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                    and 0 <= p.x <= 1 and 0 <= p.y <= 1
                    and (getattr(p, "visibility", 0) or 0) >= self.MIN_VISIBILITY):
                return None
            return (p.x * aspect_ratio, p.y, p.visibility)

        candidates = {"Hip": [], "Align": []}
        # Режим выбирается один раз на тренировку. Меняется только
        # опорная точка для оценки таза, а не алгоритм повторений.
        sides = ((7, 11, 23, 25), (8, 12, 24, 26)) if self.mode == "knees" else (
            (7, 11, 23, 27), (8, 12, 24, 28))
        for side, indices in enumerate(sides):
            ear, sh, hip, support = map(point, indices)
            if sh is None or hip is None:
                continue
            # Знаковое расстояние таза до линии плечо — опорный сустав (колено или лодыжка).
            # Положительное: ниже линии, отрицательное: выше линии.
            # Делим на длину тела, чтобы уменьшить зависимость от масштаба.
            if support is not None:
                dx, dy = support[0] - sh[0], support[1] - sh[1]
                length = math.hypot(dx, dy)
                if length >= 0.06 and abs(dx) >= 0.5 * length:
                    hx, hy = hip[0] - sh[0], hip[1] - sh[1]
                    t = (hx * dx + hy * dy) / (length * length)
                    if 0.1 <= t <= 0.9:
                        signed = (dx * hy - dy * hx) * (1 if dx > 0 else -1)
                        offset = 100 * signed / (length * length)
                        candidates["Hip"].append((min(sh[2], hip[2], support[2]), side, offset))
            # Угол ухо — плечо — таз: приближенная оценка положения головы.
            if ear is not None and math.dist(ear[:2], sh[:2]) >= 0.015 and math.dist(sh[:2], hip[:2]) >= 0.03:
                align = float(calculate_angle(ear[:2], sh[:2], hip[:2]))
                if math.isfinite(align):
                    candidates["Align"].append((min(ear[2], sh[2], hip[2]), side, align))
        for name, options in candidates.items():
            present = {side for _, side, _ in options}
            for side in range(2):
                if side not in present:
                    self._posture_history[name][side].clear()
            if not options:
                continue
            self._posture_valid[name] += 1
            for _, side, value in options:
                self._posture_history[name][side].append(value)
            _, side, _ = max(options, key=lambda row: row[0])
            history = self._posture_history[name][side]
            if len(history) == 3:
                self._posture_values[name].append(median(history))

    def _posture_snapshot(self):
        def stats(name, aggregate):
            values = self._posture_values[name]
            return {"value": aggregate(values) if values else None,
                    "valid": self._posture_valid[name],
                    "frames": self._posture_frames, "filtered": len(values)}
        return {"Hip min": stats("Hip", min), "Hip max": stats("Hip", max),
                "Align min": stats("Align", min)}

    def _register_posture_errors(self, workout_time):
        # Не считаем отсутствие данных нарушением техники. Три отфильтрованных
        # значения за порогом защищают от единичного всплеска измерений.
        rules = (
            ("Hip", "Hip min", "pushup_hips_too_high", "Опустите таз",
             self.HIP_HIGH_LIMIT, lambda v, lim: v < lim),
            ("Hip", "Hip max", "pushup_hips_sagging", "Поднимите таз",
             self.HIP_SAG_LIMIT, lambda v, lim: v > lim),
            ("Align", "Align min", "pushup_head_alignment", "Выровняйте голову",
             self.HEAD_ALIGN_LIMIT, lambda v, lim: v < lim),
        )
        events = []
        for name, key, code, message, limit, violates in rules:
            stats = self.last_posture[key]
            values = self._posture_values[name]
            if (not stats["frames"] or stats["filtered"] < self.POSTURE_MIN_FILTERED
                    or stats["filtered"] / stats["frames"] < self.POSTURE_MIN_COVERAGE):
                continue
            if sum(violates(v, limit) for v in values) < self.POSTURE_MIN_VIOLATIONS:
                continue
            self.log_error(code, workout_time)
            self.current_errors.append(message)
            events.append((code, stats["value"], limit))
        return events

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        # Сначала выполняем прежний алгоритм целиком. Диагностика не меняет
        # счетчик, стадии, ошибки глубины и условия завершения движения.
        previous_counter = self.counter
        errors_before = self.errors
        previous_stage = self.stage
        angle = self._process_reps(landmarks, workout_time, aspect_ratio)
        active = ("going_down", "down")
        if angle is None:
            return angle
        if self.stage in active and previous_stage not in active:
            self._clear_posture()
        if self.stage in active or self.counter > previous_counter:
            self._measure_posture(landmarks, aspect_ratio)
        if self.counter > previous_counter:
            self.last_posture = self._posture_snapshot()
            self.posture_events = self._register_posture_errors(workout_time)
            checks_complete = all(
                self._measurement_sufficient(self.last_posture[name],
                                             self.POSTURE_MIN_FILTERED,
                                             self.POSTURE_MIN_COVERAGE)
                for name in ("Hip min", "Hip max", "Align min")
            )
            self._record_rep_quality(errors_before, checks_complete)
            self._clear_posture()
        elif self.stage not in active and previous_stage in active:
            self._clear_posture()
        return angle


class Lunge(BaseExercise):
    """Выпады сбоку: передняя нога определяется по направлению стоп.

    Подсчет, глубина передней ноги, наклон корпуса и сгибание заднего колена.
    Заднее колено оценивается только в окрестности нижней точки.
    """
    START_ANGLE = 150
    DEPTH_ANGLE = 110
    FINISH_ANGLE = 160
    MIN_VISIBILITY = 0.45
    STANDING_FRAMES = 3
    CONFIRM_FRAMES = 2
    MAX_GAP = 1.5
    LOSS_GRACE = 0.65
    MIN_MOVEMENT_TIME = 0.25
    LEAN_LIMIT = 25.0
    BACK_KNEE_LIMIT = 115.0
    POSTURE_MIN_FILTERED = 5
    POSTURE_MIN_COVERAGE = 0.60
    POSTURE_MIN_VIOLATIONS = 3
    BOTTOM_WINDOW = 10.0
    SIDES = {"left": (23, 25, 27, 11, 29, 31),
             "right": (24, 26, 28, 12, 30, 32)}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.side_counts = {"left": 0, "right": 0}
        self.last_rep_min = self.last_rep_raw_min = None
        self.last_rep_side = None
        self.last_back_angle = self.last_lean = None
        self.last_posture = {}
        self.posture_events = []
        self.tracking_lost()

    def reset(self):
        self.__init__()

    def tracking_lost(self):
        self.stage = "waiting"
        self.side = None
        self.current_errors = []
        self.status = "Stand tall to calibrate"
        self.last_time = self.invalid_since = None
        self.standing_frames = self.pending_frames = 0
        self.pending_stage = None
        self.raw_angle = self.min_angle = self.raw_min_angle = None
        self.rep_started = None
        self.angle_history = deque(maxlen=3)
        self._diagnostics = []

    def tracking_missing(self, workout_time, reason="Pose missing"):
        if self.stage in ("going_down", "down"):
            self._diagnostics.append((None, None, None))
        self.current_errors = []
        self.raw_angle = None
        self.angle_history.clear()
        self.standing_frames = self.pending_frames = 0
        self.pending_stage = None
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE or
                (self.last_time is not None and workout_time - self.last_time > self.MAX_GAP)):
            self.tracking_lost()
            self.invalid_since = workout_time
        self.status = reason + " - paused"

    def _confirmed(self, target):
        if target is None:
            self.pending_stage = None
            self.pending_frames = 0
            return False
        if self.pending_stage != target:
            self.pending_stage = target
            self.pending_frames = 1
        else:
            self.pending_frames += 1
        return self.pending_frames >= self.CONFIRM_FRAMES

    def _evaluate_posture(self, workout_time):
        # Окна из трех последовательных кадров, без склейки через пропуски.
        rows = self._diagnostics
        bottom = self.min_angle + self.BOTTOM_WINDOW
        near_bottom = lambda row: row[0] is not None and row[0] <= bottom
        # Пропущенные кадры могут относиться к нижней точке: учитываем
        # их консервативно в знаменателе покрытия заднего колена.
        back_frames = sum(near_bottom(row) or row[0] is None for row in rows)
        back_valid = sum(near_bottom(row) and row[1] is not None for row in rows)
        lean_valid = sum(row[2] is not None for row in rows)
        back_values, lean_values = [], []
        for i in range(1, len(rows) - 1):
            window = rows[i-1:i+2]
            if near_bottom(rows[i]) and all(row[1] is not None for row in window):
                back_values.append(median(row[1] for row in window))
            if all(row[2] is not None for row in window):
                lean_values.append(median(row[2] for row in window))
        self.last_back_angle = median(back_values) if back_values else None
        self.last_lean = max(lean_values) if lean_values else None
        self.last_posture = {
            "Back knee": {"value": self.last_back_angle, "frames": back_frames,
                          "valid": back_valid, "filtered": len(back_values)},
            "Lean": {"value": self.last_lean, "frames": len(rows),
                     "valid": lean_valid, "filtered": len(lean_values)},
        }
        self.posture_events = []
        checks_complete = True
        for name, values, limit, code, message in (
                ("Back knee", back_values, self.BACK_KNEE_LIMIT,
                 "lunge_back_knee_not_bent", "Bend back knee"),
                ("Lean", lean_values, self.LEAN_LIMIT,
                 "lunge_excessive_lean", "Keep torso more upright")):
            stats = self.last_posture[name]
            enough = self._measurement_sufficient(stats, self.POSTURE_MIN_FILTERED,
                                                   self.POSTURE_MIN_COVERAGE)
            checks_complete = checks_complete and enough
            if (enough and stats["value"] > limit and
                    sum(v > limit for v in values) >= self.POSTURE_MIN_VIOLATIONS):
                self.log_error(code, workout_time)
                self.current_errors.append(message)
                self.posture_events.append((code, stats["value"], limit))
        return checks_complete

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        self.current_errors = []
        if (self.last_time is not None and not 0 <= workout_time - self.last_time <= self.MAX_GAP
                or self.invalid_since is not None and workout_time - self.invalid_since >= self.LOSS_GRACE):
            self.tracking_lost()

        def point(i):
            p = landmarks[i]
            if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                    and 0 <= p.x <= 1 and 0 <= p.y <= 1
                    and (getattr(p, "visibility", 0) or 0) >= self.MIN_VISIBILITY):
                return None
            return (p.x * aspect_ratio, p.y)

        legs = {}
        directions = []
        for side, (hi, ki, ai, si, heel_i, toe_i) in self.SIDES.items():
            hip, knee, ankle, shoulder, heel, toe = map(point, (hi, ki, ai, si, heel_i, toe_i))
            if heel is not None and toe is not None:
                dx = toe[0] - heel[0]
                if abs(dx) >= 0.012:
                    directions.append(1 if dx > 0 else -1)
            if any(p is None for p in (hip, knee, ankle)):
                continue
            thigh, shin = math.dist(hip, knee), math.dist(knee, ankle)
            if min(thigh, shin) < 0.015 or not 0.25 <= thigh / shin <= 4.0:
                continue
            angle = float(calculate_angle(hip, knee, ankle))
            if math.isfinite(angle):
                lean = None
                if shoulder is not None and math.dist(shoulder, hip) >= 0.03:
                    lean = math.degrees(math.atan2(abs(shoulder[0] - hip[0]), hip[1] - shoulder[1]))
                legs[side] = (angle, ankle, thigh + shin, lean)

        front = None
        if len(legs) == 2 and directions and len(set(directions)) == 1:
            dx = legs["left"][1][0] - legs["right"][1][0]
            if abs(dx) >= 0.30 * max(v[2] for v in legs.values()):
                front = "left" if dx * directions[0] > 0 else "right"

        active = self.stage in ("going_down", "down")
        if active and self.side not in legs or not active and not legs:
            self.tracking_missing(workout_time, "Leg not reliable")
            return None
        self.last_time = workout_time
        self.invalid_since = None

        if self.stage == "waiting":
            # Можно начать с ногами вместе или в устойчивой разножке.
            ready = (front is not None and legs[front][0] >= self.FINISH_ANGLE
                     or len(legs) == 2 and all(v[0] >= self.FINISH_ANGLE for v in legs.values()))
            self.standing_frames = self.standing_frames + 1 if ready else 0
            self.status = "Stand tall to calibrate"
            if self.standing_frames >= self.STANDING_FRAMES:
                self.stage = "up"
                self.status = "Ready - lunge"
            self.raw_angle = legs[front][0] if front else None
            return self.raw_angle

        if self.stage == "up":
            if front is None:
                self.side = None
                self.angle_history.clear()
                self._confirmed(None)
                self.raw_angle = None
                self.status = "Ready - step forward (side view)"
                return None
            if self.side != front:
                self.side = front
                self.angle_history.clear()
                self._confirmed(None)
        self.raw_angle = legs[self.side][0]
        self.angle_history.append(self.raw_angle)
        angle = median(self.angle_history)

        if self.stage == "up":
            self.status = "Ready - lunge"
            if not self._confirmed("going_down" if angle < self.START_ANGLE and self.raw_angle < self.START_ANGLE else None):
                return angle
            self.pending_stage = None
            self.pending_frames = 0
            self.stage = "going_down"
            self.rep_started = workout_time
            self.min_angle = angle
            self.raw_min_angle = self.raw_angle
            self._diagnostics = []

        self.min_angle = min(self.min_angle, angle)
        self.raw_min_angle = min(self.raw_min_angle, self.raw_angle)
        other = "right" if self.side == "left" else "left"
        self._diagnostics.append((angle, legs[other][0] if other in legs else None, legs[self.side][3]))
        if angle <= self.DEPTH_ANGLE:
            self.stage = "down"
        self.status = "Depth OK - stand up" if self.stage == "down" else "Lowering - target 110 deg"
        if self._confirmed("up" if angle >= self.FINISH_ANGLE and self.raw_angle >= self.FINISH_ANGLE else None):
            if workout_time - self.rep_started >= self.MIN_MOVEMENT_TIME:
                before = self.errors
                self.counter += 1
                self.side_counts[self.side] += 1
                self.last_rep_side = self.side
                self.last_rep_min, self.last_rep_raw_min = self.min_angle, self.raw_min_angle
                if self.stage == "down":
                    self.correct_counter += 1
                    self.status = "Rep counted - depth OK"
                else:
                    self.log_error("lunge_not_deep_enough", workout_time)
                    self.current_errors.append("Too shallow")
                    self.status = "Rep counted - too shallow"
                checks_complete = self._evaluate_posture(workout_time)
                self._record_rep_quality(before, checks_complete=checks_complete)
            self.stage = "up"
            self.pending_stage = None
            self.pending_frames = 0
            self.rep_started = None
            self._diagnostics = []
        return angle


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
        if self.stage == "waiting":
            tilt = self.torso_tilt
            if (angle <= self.CALIBRATION_MAX and self.raw_angle <= self.CALIBRATION_MAX
                    and tilt <= self.CALIBRATION_TILT):
                self.calibration.append(angle)
                self.status = f"Calibrating bottom {len(self.calibration)}/5"
                if len(self.calibration) == 5 and max(self.calibration) - min(self.calibration) <= 8:
                    self._set_baseline(median(self.calibration))
                    self.stage = "down"
                    self.status = "Ready - lift hips"
            else:
                self.calibration.clear()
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
            self.status = f"Ready - lift hips (start {self.start_angle:.0f})"
            if angle >= self.start_angle and self.raw_angle >= self.start_angle:
                self.pending_frames += 1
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
            self.max_angle = max(self.max_angle, angle)
            self.raw_max_angle = max(self.raw_max_angle, self.raw_angle)
            self._sample(angle, candidate)
            self.status = (f"Height OK - lower to {self.return_angle:.0f}"
                           if self.max_angle >= self.HEIGHT_ANGLE
                           else f"Lift hips - target {self.HEIGHT_ANGLE:g} deg")
            finish = self.return_angle
            if angle <= finish and self.raw_angle <= finish:
                self.pending_frames += 1
            else:
                self.pending_frames = 0
            adapted_bottom = self._adaptive_bottom(angle, workout_time)
            if self.pending_frames >= 2 or adapted_bottom is not None:
                if workout_time - self.rep_started >= self.MIN_MOVEMENT_TIME:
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
                self.pending_frames = 0
                self.rep_started = None
                self.samples = []
                self._clear_bottom()
                self.adaptive_return = None
        return angle

class Crunch(BaseExercise):
    """Полные подъемы корпуса из положения лежа, камера сбоку."""
    HEIGHT_DELTA = 55.0
    HEIGHT_TILT = 70.0
    START_DELTA = 12.0
    RETURN_DELTA = 5.0
    CALIBRATION_TILT = 18.0
    CALIBRATION_SEC = 0.30
    CALIBRATION_RANGE = 5.0
    MIN_VISIBILITY = 0.45
    LOSS_GRACE = 0.65
    MIN_REP_SEC = 0.45
    # Experimental technique thresholds; independent of the repetition FSM.
    TECH_MIN_FILTERED = 5
    TECH_MIN_COVERAGE = 0.60
    TECH_MIN_VIOLATIONS = 3
    TECH_CONFIRM_SEC = 0.20
    HIP_LIFT_LIMIT = 20.0
    FOOT_SHIFT_LIMIT = 25.0
    HEAD_LOW_LIMIT = 110.0
    HEAD_DELTA_LIMIT = 35.0
    HEAD_LOW_RISE = 35.0
    SIDES = {"left": (7, 11, 23, 25, 27), "right": (8, 12, 24, 26, 28)}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.last_rep_max = None
        self.last_rep_raw_max = None
        self.last_posture = {}
        self.tracking_lost()

    def reset(self):
        self.__init__()

    def tracking_lost(self):
        self.stage = "waiting"
        self.side = None
        self.status = "Lie down with knees bent"
        self.baseline = None
        self.direction = None
        self.hip_angle = None
        self.knee_angle = None
        self.rep_missing = False
        self.raw_angle = None
        self.rise = None
        self.history = deque(maxlen=3)
        self.calibration = deque()
        self.pending = 0
        self.invalid_since = None
        self.last_time = None
        self.rep_started = None
        self.peak = None
        self.raw_peak = None
        self.hip_origin = None
        self.torso_length = None
        self.current_errors = []
        self.tech_reference_frames = deque(maxlen=30)
        self.tech_reference = {}
        self.head_reference_status = "waiting for bottom pose"
        self._clear_samples()

    def _clear_samples(self):
        self.frames = 0
        self.valid = {"Align": 0, "Hip shift": 0, "Hip angle": 0, "Knee angle": 0}
        self.values = {name: [] for name in self.valid}
        self.tech_history = {name: deque(maxlen=3) for name in self.valid}
        self.check_names = ("Hip lift", "Foot shift", "Head low angle", "Head delta")
        self.check_frames = dict.fromkeys(self.check_names, 0)
        self.check_valid = dict.fromkeys(self.check_names, 0)
        self.check_history = {name: deque(maxlen=3) for name in self.check_names}
        self.check_values = {name: [] for name in self.check_names}
        self.check_run = {name: None for name in ("hip", "foot", "head")}
        self.check_confirmed = dict.fromkeys(self.check_run, False)

    def tracking_missing(self, workout_time, reason="Pose missing"):
        self.current_errors = []
        self.raw_angle = self.rise = None
        self.hip_angle = self.knee_angle = None
        self.history.clear()
        self.calibration.clear()
        self.pending = 0
        for hist in self.tech_history.values():
            hist.clear()
        for hist in self.check_history.values():
            hist.clear()
        self.check_run = dict.fromkeys(self.check_run, None)
        self.tech_reference_frames.clear()
        if self.stage == "going_up":
            for name in self.check_names:
                self.check_frames[name] += 1
        if self.stage == "going_up":
            self.frames += 1
            self.rep_missing = True
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE or
                (self.last_time is not None and workout_time - self.last_time >= self.LOSS_GRACE)):
            self.tracking_lost()
            self.invalid_since = workout_time
            self.status = reason + " - recalibrate"
        else:
            self.status = reason + " - paused"

    @classmethod
    def _point(cls, landmarks, index, aspect):
        if index >= len(landmarks):
            return None
        p = landmarks[index]
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= cls.MIN_VISIBILITY):
            return None
        return (p.x * aspect, p.y)

    def _candidates(self, landmarks, aspect):
        options = {}
        for side, (e, s, h, k, a) in self.SIDES.items():
            sh, hip = (self._point(landmarks, i, aspect) for i in (s, h))
            if sh is None or hip is None:
                continue
            length = math.dist(sh, hip)
            if length < 0.04:
                continue
            dx = sh[0] - hip[0]
            horizontal = abs(dx) if self.direction is None else self.direction * dx
            tilt = math.degrees(math.atan2(hip[1] - sh[1], horizontal))
            options[side] = (min(landmarks[s].visibility, landmarks[h].visibility),
                             tilt, sh, hip, self._point(landmarks, e, aspect), length,
                             self._point(landmarks, k, aspect), self._point(landmarks, a, aspect))
        return options

    @staticmethod
    def _head_alignment(candidate):
        _, _, sh, hip, ear, length, _, _ = candidate
        if ear is None or math.dist(ear, sh) < 0.015:
            return None
        a = (ear[0] - sh[0], ear[1] - sh[1])
        b = (hip[0] - sh[0], hip[1] - sh[1])
        cosine = sum(x*y for x, y in zip(a, b)) / (math.hypot(*a) * length)
        return math.degrees(math.acos(max(-1., min(1., cosine))))

    def _remember_bottom(self, candidate, now):
        # Only a quiet bottom pose can provide a reference for the next rep.
        _, _, _, hip, _, length, _, ankle = candidate
        self.tech_reference_frames.append((now, hip, ankle, length, self._head_alignment(candidate)))
        while self.tech_reference_frames and now - self.tech_reference_frames[0][0] > 0.5:
            self.tech_reference_frames.popleft()

    def _freeze_reference(self, now):
        rows = [r for r in self.tech_reference_frames if now - r[0] <= 0.8]
        self.tech_reference = {}
        self.tech_reference_frames.clear()
        self.head_reference_status = "not enough stable bottom frames"
        if len(rows) < 5 or rows[-1][0] - rows[0][0] < 0.12:
            return
        scale = median(r[3] for r in rows)
        if scale < 0.04:
            return
        def stable_point(points):
            if len(points) < 5 or len(points) / len(rows) < 0.6:
                return None
            mid = tuple(median(p[i] for p in points) for i in (0, 1))
            return mid if max(math.dist(p, mid) for p in points) <= 0.12 * scale else None
        hip = stable_point([r[1] for r in rows])
        ankle = stable_point([r[2] for r in rows if r[2] is not None])
        heads = [r[4] for r in rows if r[4] is not None]
        # A single landmark spike must not invalidate an otherwise stable head reference.
        head0 = None
        self.head_reference_status = "head visibility insufficient"
        if len(heads) >= 5 and len(heads) / len(rows) >= 0.6:
            center = median(heads)
            inliers = [v for v in heads if abs(v - center) <= 10.0]
            self.head_reference_status = "head reference unstable"
            if len(inliers) >= 5 and len(inliers) / len(rows) >= 0.6:
                head0 = median(inliers)
                self.head_reference_status = "OK"
        self.tech_reference = {"scale": scale, "hip": hip, "ankle": ankle, "head": head0}

    def _sample_checks(self, candidate, now):
        _, _, _, hip, _, _, _, ankle = candidate
        ref = self.tech_reference
        scale, h0, a0, head0 = (ref.get(k) for k in ("scale", "hip", "ankle", "head"))
        vals = {}
        if scale is not None and a0 is not None and ankle is not None:
            vals["Foot shift"] = 100 * math.dist(ankle, a0) / scale
            if h0 is not None:
                # Require absolute upward movement AND movement relative to ankle.
                vals["Hip lift"] = 100 * max(0., min(h0[1] - hip[1],
                    (h0[1] - a0[1]) - (hip[1] - ankle[1]))) / scale
        low_phase = self.rise is not None and self.RETURN_DELTA < self.rise <= self.HEAD_LOW_RISE
        if low_phase:
            align = self._head_alignment(candidate)
            if align is not None:
                vals["Head low angle"] = align
                if head0 is not None:
                    vals["Head delta"] = head0 - align
        filtered = {}
        for name, hist in self.check_history.items():
            if name.startswith("Head") and not low_phase:
                hist.clear()
                continue
            self.check_frames[name] += 1
            if name not in vals:
                hist.clear()
                continue
            self.check_valid[name] += 1
            hist.append(vals[name])
            if len(hist) == 3:
                filtered[name] = median(hist)
                self.check_values[name].append(filtered[name])
        tests = {
            "hip": "Hip lift" in filtered and filtered["Hip lift"] > self.HIP_LIFT_LIMIT,
            "foot": "Foot shift" in filtered and filtered["Foot shift"] > self.FOOT_SHIFT_LIMIT,
            "head": "Head low angle" in filtered and "Head delta" in filtered
                    and filtered["Head low angle"] < self.HEAD_LOW_LIMIT
                    and filtered["Head delta"] > self.HEAD_DELTA_LIMIT,
        }
        for key, violates in tests.items():
            if not violates:
                self.check_run[key] = None
                continue
            run = self.check_run[key]
            if run is None or now - run[2] > 0.15:
                run = (now, 1, now)
            else:
                run = (run[0], run[1] + 1, now)
            self.check_run[key] = run
            if now - run[0] >= self.TECH_CONFIRM_SEC and run[1] >= self.TECH_MIN_VIOLATIONS:
                self.check_confirmed[key] = True

    def _sample(self, candidate, workout_time):
        self.frames += 1
        _, _, sh, hip, ear, length, knee, ankle = candidate
        vals = {"Hip shift": 100 * math.dist(hip, self.hip_origin) / self.torso_length}
        if ear is not None and math.dist(ear, sh) >= 0.015:
            a = (ear[0] - sh[0], ear[1] - sh[1])
            b = (hip[0] - sh[0], hip[1] - sh[1])
            cosine = sum(x*y for x, y in zip(a, b)) / (math.hypot(*a) * length)
            vals["Align"] = math.degrees(math.acos(max(-1., min(1., cosine))))
        if self.hip_angle is not None:
            vals["Hip angle"] = self.hip_angle
        if self.knee_angle is not None:
            vals["Knee angle"] = self.knee_angle
        for name, hist in self.tech_history.items():
            if name not in vals:
                hist.clear()
                continue
            self.valid[name] += 1
            hist.append(vals[name])
            if len(hist) == 3:
                self.values[name].append(median(hist))
        self._sample_checks(candidate, workout_time)

    def _finish(self, workout_time):
        self.stage = "down"
        self.pending = 0
        if workout_time - self.rep_started < self.MIN_REP_SEC:
            self.status = "Movement too short - ignored"
            return
        self.counter += 1
        self.last_rep_max = self.peak
        self.last_rep_raw_max = self.raw_peak
        self.last_posture = {name: {"value": (max(v) if name == "Hip shift" else min(v)) if v else None,
                                    "frames": self.frames, "valid": self.valid[name], "filtered": len(v)}
                             for name, v in self.values.items()}
        before = self.errors
        if self.peak >= self.target_rise:
            self.correct_counter += 1
            self.status = "Rep counted - height OK"
        elif self.rep_missing:
            self.status = "Rep counted - height uncertain"
        else:
            self.log_error("crunch_not_high_enough", workout_time)
            self.current_errors = ["Lift torso toward knees"]
            self.status = "Rep counted - lift torso higher"
        for name, values in self.check_values.items():
            self.last_posture[name] = {"value": (min(values) if name == "Head low angle" else max(values)) if values else None,
                                       "frames": self.check_frames[name], "valid": self.check_valid[name],
                                       "filtered": len(values)}
        enough = {name: self._measurement_sufficient(self.last_posture[name], self.TECH_MIN_FILTERED,
                                                     self.TECH_MIN_COVERAGE) for name in self.check_names}
        for key, names, code, message in (
                ("hip", ("Hip lift",), "crunch_hips_shift", "Keep hips down"),
                ("foot", ("Foot shift",), "crunch_leg_position", "Keep feet still"),
                ("head", ("Head low angle", "Head delta"), "crunch_head_alignment", "Avoid excessive neck flexion")):
            if self.check_confirmed[key] and all(enough[n] for n in names):
                self.log_error(code, workout_time)
                self.current_errors.append(message)
        height_known = self.peak >= self.target_rise or not self.rep_missing
        self._record_rep_quality(before, height_known and all(enough.values()))
        if self.last_rep_quality == "incorrect" and self.peak >= self.target_rise:
            self.status = "Rep counted - correct your technique"
        elif self.last_rep_quality == "correct":
            self.status = "Rep counted - correct technique"
        elif self.last_rep_quality == "unassessed":
            self.status = "Rep counted - technique not fully assessed"

    @property
    def target_rise(self):
        return max(self.HEIGHT_DELTA, self.HEIGHT_TILT - self.baseline) if self.baseline is not None else self.HEIGHT_TILT

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        self.current_errors = []
        if self.last_time is not None and workout_time - self.last_time >= self.LOSS_GRACE:
            self.tracking_lost()
        options = self._candidates(landmarks, aspect_ratio)
        if self.side is None and options:
            self.side = max(options, key=lambda s: options[s][0])
        if self.side not in options:
            self.tracking_missing(workout_time, "Body not reliable")
            return None
        candidate = options[self.side]
        self.invalid_since = None
        self.last_time = workout_time
        self.raw_angle = candidate[1]
        _, _, sh, hip, _, _, knee, ankle = candidate
        self.hip_angle = (float(calculate_angle(sh, hip, knee))
                          if knee is not None and math.dist(hip, knee) >= 0.025 else None)
        self.knee_angle = (float(calculate_angle(hip, knee, ankle))
                           if knee is not None and ankle is not None
                           and min(math.dist(hip, knee), math.dist(knee, ankle)) >= 0.025 else None)
        self.history.append(self.raw_angle)
        angle = median(self.history)
        if len(self.history) < 3:
            return angle
        if self.stage == "waiting":
            if abs(angle) > self.CALIBRATION_TILT:
                self.calibration.clear()
                self.status = "Lie down with knees bent"
                return angle
            self.calibration.append((workout_time, angle))
            while len(self.calibration) > 1 and self.calibration[1][0] <= workout_time - self.CALIBRATION_SEC:
                self.calibration.popleft()
            vals = [a for _, a in self.calibration]
            self.status = "Calibrating bottom - hold still"
            if (len(vals) >= 5 and workout_time - self.calibration[0][0] >= self.CALIBRATION_SEC
                    and max(vals) - min(vals) <= self.CALIBRATION_RANGE):
                self.baseline = median(vals)
                self.direction = 1 if sh[0] > hip[0] else -1
                self.stage = "down"
                self.status = "Ready - lift torso"
                self._remember_bottom(candidate, workout_time)
            return angle
        self.rise = angle - self.baseline
        if self.stage == "down":
            if self.rise >= self.START_DELTA:
                self.pending += 1
                if self.pending == 1:
                    self.rep_started = workout_time
                    self.rep_missing = False
                    self.peak = self.rise
                    self.raw_peak = self.raw_angle - self.baseline
                    self.hip_origin = candidate[3]
                    self.torso_length = candidate[5]
                    self._freeze_reference(workout_time)
                    self._clear_samples()
                else:
                    self.peak = max(self.peak, self.rise)
                    self.raw_peak = max(self.raw_peak, self.raw_angle - self.baseline)
                self._sample(candidate, workout_time)
                if self.pending >= 2:
                    self.stage = "going_up"
                    self.pending = 0
            else:
                self.pending = 0
                self.status = "Ready - lift torso"
                if (abs(self.rise) <= self.RETURN_DELTA
                        and abs(self.raw_angle - self.baseline) <= self.RETURN_DELTA):
                    self._remember_bottom(candidate, workout_time)
        elif self.stage == "going_up":
            self.peak = max(self.peak, self.rise)
            self.raw_peak = max(self.raw_peak, self.raw_angle - self.baseline)
            self._sample(candidate, workout_time)
            if self.rise <= self.RETURN_DELTA:
                self.pending += 1
                if self.pending >= 2:
                    self._finish(workout_time)
            else:
                self.pending = 0
        if self.stage == "going_up":
            self.status = ("Height OK - lower torso" if self.peak >= self.target_rise
                           else f"Lift torso - target rise {self.target_rise:.0f} deg")
        return angle


class Plank(BaseExercise):
    """Планка на предплечьях, вид сбоку. Время и эпизоды ошибок раздельно."""
    MIN_VISIBILITY = 0.45
    HIP_SAG_LIMIT = 12.0
    SAG_LOW_HIP_MIN = 8.0
    SAG_FLOOR_LIMIT = 5.0
    SAG_REL_HIP_MIN = 6.0
    SAG_REL_DROP_MIN = 4.0
    SAG_REL_FRACTION = 0.40
    HIP_HIGH_LIMIT = -10.0
    HEAD_ALIGN_LIMIT = 140.0
    MAX_GAP = 0.35
    LOSS_GRACE = 0.65
    CONFIRM_SEC = 0.35
    ENTRY_CONFIRM_SEC = 1.0
    SIDES = {"left": (7, 11, 13, 15, 23, 25, 27),
             "right": (8, 12, 14, 16, 24, 26, 28)}
    LABELS = {"plank_hips_sagging": "Raise hips", "plank_hips_too_high": "Lower hips",
              "head_down": "Keep head neutral"}

    def __init__(self):
        super().__init__()
        self.hold_seconds = 0.0
        self.good_seconds = 0.0
        self.bad_seconds = 0.0
        self.unassessed_seconds = 0.0
        self.longest_hold = self.current_hold = 0.0
        self.stage = "waiting"
        self.status = "Get into forearm plank"
        self.side = None
        self.hip_offset = self.head_align = self.body_angle = None
        self.last_time = self.last_quality = self.pose_since = self.invalid_since = None
        self.pose_frames = 0
        self.hip_history = deque(maxlen=3)
        self.head_history = deque(maxlen=3)
        self.floor_history = deque(maxlen=3)
        self.floor_clearance = self.floor_reference = self.floor_drop = None
        self.low_sag = self.relative_sag = False
        self.floor_samples = []
        self.active = {code: False for code in self.LABELS}
        self.pending = {}
        self.events = []

    def reset(self):
        self.__init__()

    @classmethod
    def _point(cls, landmarks, index, aspect):
        p = landmarks[index] if index < len(landmarks) else None
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= cls.MIN_VISIBILITY):
            return None
        return (p.x * aspect, p.y)

    @staticmethod
    def _signed_offset(a, b, p):
        dx, dy = b[0]-a[0], b[1]-a[1]
        length = math.hypot(dx, dy)
        if length < 0.03 or abs(dx) < 0.5 * length:
            return None
        return 100 * (dx*(p[1]-a[1])-dy*(p[0]-a[0])) * (1 if dx > 0 else -1) / length**2

    def _measure(self, landmarks, aspect):
        options = {}
        for side, indices in self.SIDES.items():
            ear, sh, el, wr, hip, knee, ankle = [self._point(landmarks, i, aspect) for i in indices]
            if any(p is None for p in (sh, el, wr, hip, knee, ankle)):
                continue
            length = math.dist(sh, ankle)
            if length < 0.10 or min(math.dist(sh, hip), math.dist(hip, knee), math.dist(knee, ankle),
                                    math.dist(sh, el), math.dist(el, wr)) < 0.025:
                continue
            dx, dy = ankle[0]-sh[0], ankle[1]-sh[1]
            if abs(dx) < 0.75 * length:
                continue
            # Опора на предплечье и выпрямленные ноги. Не измеряем контакт с полом.
            elbow_angle = float(calculate_angle(sh, el, wr))
            knee_angle = float(calculate_angle(hip, knee, ankle))
            along = ((hip[0]-sh[0])*dx + (hip[1]-sh[1])*dy) / length**2
            if not (0.2 <= along <= 0.8 and knee_angle >= 145 and 50 <= elbow_angle <= 135
                    and el[1]-sh[1] >= 0.10*length and abs(el[0]-sh[0]) <= 0.35*length
                    and abs(wr[1]-el[1]) <= 0.12*length):
                continue
            offset = self._signed_offset(sh, ankle, hip)
            if offset is None:
                continue
            head = None
            if ear is not None and math.dist(ear, sh) >= 0.015:
                direction = self._signed_offset(sh, hip, ear)
                align = float(calculate_angle(ear, sh, hip))
                if direction is not None and math.isfinite(align):
                    # Ошибка head_down: только опускание головы, не подъем.
                    head = (align, direction > 0)
            angle = float(calculate_angle(sh, hip, ankle))
            score = min(landmarks[i].visibility for i in indices[1:])
            # Нормированная высота таза над условной линией локоть--голеностоп.
            support_length = math.dist(el, ankle)
            floor = None
            if support_length >= 0.50 * length and abs(el[1]-ankle[1]) <= 0.25 * length:
                ho = self._signed_offset(el, ankle, hip)
                if ho is not None:
                    floor = -ho * support_length / length
            options[side] = (score, angle, offset, head, floor)
        if not options:
            return None
        side = self.side if self.side in options else max(options, key=lambda s: options[s][0])
        return side, options[side][1:]

    def _clear_measurements(self):
        self.hip_history.clear()
        self.head_history.clear()
        self.floor_history.clear()
        self.floor_clearance = self.floor_reference = self.floor_drop = None
        self.floor_samples.clear()
        self.low_sag = self.relative_sag = False
        self.pending.clear()
        self.hip_offset = self.head_align = self.body_angle = None
        self.last_quality = None

    def tracking_missing(self, workout_time, reason="Pose missing"):
        self.events = []
        self.current_errors = []
        if self.invalid_since is None:
            self.invalid_since = workout_time
        self.last_time = self.pose_since = None
        self.pose_frames = 0
        self.current_hold = 0.0
        self._clear_measurements()
        if workout_time - self.invalid_since >= self.LOSS_GRACE:
            self.active = {code: False for code in self.LABELS}
            self.side = None
        self.stage = "waiting"
        self.status = reason + " - timer paused"

    def _check_sag(self, now):
        """Дополнительные признаки провисания; не изменяют проверку опоры."""
        h, f = self.hip_offset, self.floor_clearance
        # Эталон фиксируется только в устойчивой почти прямой позе, не при поднятом тазе.
        if self.floor_reference is None:
            if h is not None and f is not None and -5 <= h <= 3 and f >= 8:
                if self.floor_samples and now-self.floor_samples[-1][0] > self.MAX_GAP:
                    self.floor_samples.clear()
                self.floor_samples.append((now, f))
                values = [v for _, v in self.floor_samples]
                if max(values)-min(values) > 3.0:
                    self.floor_samples[:] = [(now, f)]
                elif len(values) >= 5 and now-self.floor_samples[0][0] >= 0.45:
                    self.floor_reference = median(values)
                    self.floor_samples.clear()
            else:
                self.floor_samples.clear()
        ref = self.floor_reference
        self.floor_drop = ref-f if ref is not None and f is not None else None
        self.low_sag = (h is not None and f is not None and h >= self.SAG_LOW_HIP_MIN
                        and f <= self.SAG_FLOOR_LIMIT)
        self.relative_sag = (h is not None and self.floor_drop is not None
                             and h >= self.SAG_REL_HIP_MIN
                             and self.floor_drop >= max(self.SAG_REL_DROP_MIN, ref*self.SAG_REL_FRACTION))
        return None if h is None else (h > self.HIP_SAG_LIMIT or self.low_sag or self.relative_sag)

    def _check(self, code, violation, now):
        # Каждое нарушение: один эпизод до подтвержденного исправления.
        if violation is None:
            self.pending.pop(code, None)
            return None
        if violation == self.active[code]:
            self.pending.pop(code, None)
            return violation
        old = self.pending.get(code)
        if old is None or old[0] != violation:
            self.pending[code] = (violation, now, 1)
            return None
        target, since, frames = old
        frames += 1
        self.pending[code] = (target, since, frames)
        if frames >= 3 and now - since >= self.CONFIRM_SEC - 1e-9:
            self.active[code] = target
            self.pending.pop(code, None)
            if target:
                self.log_error(code, now)
                self.events.append(code)
            return target
        return None

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        self.events = []
        self.current_errors = []
        if self.last_time is not None and (workout_time - self.last_time > self.MAX_GAP
                                           or workout_time < self.last_time):
            if self.invalid_since is None:
                self.invalid_since = self.last_time
            self.tracking_missing(workout_time, "Frame gap")
        measured = self._measure(landmarks, aspect_ratio)
        if measured is None:
            self.tracking_missing(workout_time, "Get into forearm plank / check visibility")
            return None
        if self.invalid_since is not None and workout_time - self.invalid_since >= self.LOSS_GRACE:
            self.active = {code: False for code in self.LABELS}
        self.invalid_since = None
        side, (angle, offset, head, floor) = measured
        if side != self.side:
            self._clear_measurements()
            self.last_time = None
            self.pose_since = None
            self.pose_frames = 0
            self.current_hold = 0.0
            self.side = side
        self.body_angle = angle
        if floor is None:
            self.floor_history.clear()
            self.floor_clearance = None
        else:
            self.floor_history.append(floor)
            self.floor_clearance = median(self.floor_history) if len(self.floor_history) == 3 else None
        self.hip_history.append(offset)
        self.hip_offset = median(self.hip_history) if len(self.hip_history) == 3 else None
        if head is None:
            self.head_history.clear()
            self.head_align = None
        else:
            self.head_history.append(head)
            self.head_align = median(v[0] for v in self.head_history) if len(self.head_history) == 3 else None
        if self.pose_since is None:
            self.pose_since = workout_time
        self.pose_frames += 1
        if self.pose_frames < 3 or workout_time - self.pose_since < self.ENTRY_CONFIRM_SEC - 1e-9:
            self.stage = "waiting"
            self.status = "Hold position - calibrating"
            self.last_time = workout_time
            return angle
        hip_ready = self.hip_offset is not None
        head_ready = self.head_align is not None
        tests = {
            "plank_hips_sagging": self._check_sag(workout_time),
            "plank_hips_too_high": self.hip_offset < self.HIP_HIGH_LIMIT if hip_ready else None,
            "head_down": (self.head_align < self.HEAD_ALIGN_LIMIT and
                          sum(v[1] for v in self.head_history) >= 2) if head_ready else None,
        }
        states = {code: self._check(code, violation, workout_time) for code, violation in tests.items()}
        self.current_errors = [self.LABELS[c] for c, state in states.items() if state is True]
        quality = "bad" if any(v is True for v in states.values()) else (
            "good" if all(v is False for v in states.values()) else "unassessed")
        # Интервал учитывается только между двумя подтвержденными кадрами позы.
        # На границах качества используем N/A, не приписываем весь интервал ошибке.
        if self.stage == "holding" and self.last_time is not None and self.last_quality is not None:
            dt = workout_time - self.last_time
            if 0 <= dt <= self.MAX_GAP:
                bucket = quality if quality == self.last_quality else "unassessed"
                self.hold_seconds += dt
                self.current_hold += dt
                self.longest_hold = max(self.longest_hold, self.current_hold)
                name = {"good": "good_seconds", "bad": "bad_seconds", "unassessed": "unassessed_seconds"}[bucket]
                setattr(self, name, getattr(self, name) + dt)
                self.counter = int(self.hold_seconds + 1e-9)
        self.stage = "holding"
        self.last_time, self.last_quality = workout_time, quality
        self.status = {"good": "Hold - technique OK", "bad": "Correct position",
                       "unassessed": "Hold - checking technique"}[quality]
        return angle


class SidePlank(BaseExercise):
    """Боковая планка на предплечье, камера перед грудью. Время по опорным сторонам."""
    MIN_VISIBILITY = 0.45
    HIP_SAG_LIMIT = 7.0
    HIP_HIGH_LIMIT = -8.0
    # Дополнительная оценка низкого таза по линии опорный локоть — голеностоп.
    FLOOR_CLEARANCE_LIMIT = 3.5  # % длины плечо — голеностоп
    MIN_SHOULDER_CLEARANCE = 8.0
    FLOOR_RELATIVE_LIMIT = 0.30
    # Индивидуальная высота: только устойчивые кадры почти прямого тела.
    REF_MIN_CLEARANCE = 7.0
    REF_MAX_HIP_OFFSET = 4.5
    REF_CONFIRM_SEC = 0.45
    REF_MAX_SPREAD = 1.5
    RELATIVE_DROP_MIN = 3.0  # процентных пункта длины тела
    RELATIVE_DROP_FRACTION = 0.35
    RELATIVE_SAG_MIN_OFFSET = 2.5
    HEAD_ALIGN_LIMIT = 145.0
    ELBOW_SHIFT_LIMIT = 10.0
    MAX_GAP = 0.35
    LOSS_GRACE = 0.65
    CONFIRM_SEC = 0.35
    ENTRY_CONFIRM_SEC = 1.0
    # main.py отражает кадр до MediaPipe: возвращаем физическую сторону человека.
    SIDES = {"left": (8, 12, 14, 16, 24, 26, 28),
             "right": (7, 11, 13, 15, 23, 25, 27)}
    LABELS = {"sideplank_hips_sagging": "Raise hips", "sideplank_hips_too_high": "Lower hips",
              "sideplank_head_alignment": "Keep head aligned",
              "sideplank_elbow_position": "Elbow under shoulder"}

    def __init__(self):
        super().__init__()
        self.hold_seconds = 0.0
        self.side_seconds = {"left": 0.0, "right": 0.0}
        self.good_seconds = 0.0
        self.bad_seconds = 0.0
        self.unassessed_seconds = 0.0
        self.longest_hold = self.current_hold = 0.0
        self.stage = "waiting"
        self.status = "Get into side plank"
        self.side = None
        self.hip_offset = self.head_align = self.body_angle = None
        self.last_time = self.last_quality = self.pose_since = self.invalid_since = None
        self.pose_frames = 0
        self.hip_history = deque(maxlen=3)
        self.floor_history = deque(maxlen=3)
        self.floor_clearance = None
        self.hip_near_floor = None
        self.floor_reference = {"left": None, "right": None}
        self.reference_samples = deque()
        self.floor_drop = None
        self.relative_sag = None
        self.head_history = deque(maxlen=3)
        self.elbow_history = deque(maxlen=3)
        self.elbow_shift = None
        self.active = {code: False for code in self.LABELS}
        self.pending = {}
        self.events = []

    def reset(self):
        self.__init__()

    @classmethod
    def _point(cls, landmarks, index, aspect):
        p = landmarks[index] if index < len(landmarks) else None
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= cls.MIN_VISIBILITY):
            return None
        return (p.x * aspect, p.y)

    @staticmethod
    def _signed_offset(a, b, p):
        dx, dy = b[0]-a[0], b[1]-a[1]
        length = math.hypot(dx, dy)
        if length < 0.03 or abs(dx) < 0.5 * length:
            return None
        return 100 * (dx*(p[1]-a[1])-dy*(p[0]-a[0])) * (1 if dx > 0 else -1) / length**2

    def _support_clearance(self, sh, el, hip, ankle, length):
        """Высота над приближенной линией опоры, не физический контакт с полом."""
        support_length = math.dist(el, ankle)
        if support_length < 0.50 * length or abs(el[1]-ankle[1]) > 0.25 * length:
            return None, False
        hip_offset = self._signed_offset(el, ankle, hip)
        shoulder_offset = self._signed_offset(el, ankle, sh)
        if hip_offset is None or shoulder_offset is None:
            return None, False
        clearance = -hip_offset * support_length / length
        shoulder_clearance = -shoulder_offset * support_length / length
        # Верх тела еще опирается на предплечье; полностью лежащий человек
        # не считается удерживающим планку только из-за низкого таза.
        near = (shoulder_clearance >= self.MIN_SHOULDER_CLEARANCE
                and clearance <= self.FLOOR_CLEARANCE_LIMIT
                and clearance <= self.FLOOR_RELATIVE_LIMIT * shoulder_clearance)
        return clearance, near

    def _measure(self, landmarks, aspect):
        options = {}
        # Камера видит грудь: нижнее плечо и его локоть задают опорную сторону.
        for side, indices in self.SIDES.items():
            ear, sh, el, wr, hip, knee, ankle = [self._point(landmarks, i, aspect) for i in indices]
            other_indices = self.SIDES["right" if side == "left" else "left"]
            other_sh = self._point(landmarks, other_indices[1], aspect)
            if any(p is None for p in (sh, el, hip, knee, ankle, other_sh)):
                continue
            length = math.dist(sh, ankle)
            if length < 0.10 or min(math.dist(sh, hip), math.dist(hip, knee),
                                    math.dist(knee, ankle), math.dist(sh, el)) < 0.025:
                continue
            dx, dy = ankle[0]-sh[0], ankle[1]-sh[1]
            if abs(dx) < 0.75 * length:
                continue
            # Плечи расположены друг над другом. Не принимаем обычную планку.
            if sh[1] - other_sh[1] < 0.06 * length or abs(sh[0]-other_sh[0]) > 0.20 * length:
                continue
            knee_angle = float(calculate_angle(hip, knee, ankle))
            along = ((hip[0]-sh[0])*dx + (hip[1]-sh[1])*dy) / length**2
            offset = self._signed_offset(sh, ankle, hip)
            if offset is None or abs(offset) > 30:
                continue
            clearance, near_floor = self._support_clearance(sh, el, hip, ankle, length)
            near_floor = near_floor and offset >= 0
            # При уже начатом удержании допускаем умеренное сгибание колена
            # только в случае низкого таза, чтобы не потерять кадры нарушения.
            # На входе низкий таз не запускает эту резервную ветку.
            collapse = self.stage == "holding" and self.side == side and near_floor
            knee_ok = knee_angle >= 145 or (collapse and knee_angle >= 110)
            # Широкий допуск локтя: умеренная ошибка не останавливает таймер.
            # Запястье может перекрываться или быть направлено в камеру.
            if not (0.20 <= along <= 0.80 and knee_ok
                    and el[1]-sh[1] >= 0.07*length
                    and abs(el[0]-sh[0]) <= 0.32*length):
                continue
            elbow_shift = 100 * abs(el[0]-sh[0]) / length
            # Центры парных точек уменьшают смещение от ширины плеч/головы.
            other_ear = self._point(landmarks, other_indices[0], aspect)
            other_hip = self._point(landmarks, other_indices[4], aspect)
            head = None
            if all(p is not None for p in (ear, other_ear, other_hip)):
                mid = lambda a, b: ((a[0]+b[0])/2, (a[1]+b[1])/2)
                e, shoulder, h = mid(ear, other_ear), mid(sh, other_sh), mid(hip, other_hip)
                if math.dist(e, shoulder) >= 0.015 and math.dist(shoulder, h) >= 0.025:
                    align = float(calculate_angle(e, shoulder, h))
                    if math.isfinite(align):
                        head = align
            angle = float(calculate_angle(sh, hip, ankle))
            score = min(landmarks[i].visibility for i in (indices[1], indices[2], indices[4], indices[5], indices[6], other_indices[1]))
            options[side] = (score, angle, offset, head, elbow_shift, clearance, near_floor)
        if not options:
            return None
        side = self.side if self.side in options else max(options, key=lambda x: options[x][0])
        return side, options[side][1:]

    def _relative_sag_check(self, now):
        """Сравнение с устойчивой высотой этой стороны в текущей тренировке."""
        floor, hip = self.floor_clearance, self.hip_offset
        self.floor_drop = self.relative_sag = None
        if floor is None or hip is None or self.side is None:
            self.reference_samples.clear()
            return
        # Не используем явно поднятый таз, провисание и переходные кадры
        # как эталон. Одна случайная высокая точка не меняет эталон.
        if floor >= self.REF_MIN_CLEARANCE and abs(hip) <= self.REF_MAX_HIP_OFFSET:
            samples = self.reference_samples
            if samples and (now - samples[-1][0] > self.MAX_GAP
                            or now < samples[-1][0]):
                samples.clear()
            samples.append((now, floor))
            while len(samples) > 1 and now - samples[1][0] >= self.REF_CONFIRM_SEC - 1e-9:
                samples.popleft()
            values = [v for _, v in samples]
            if max(values) - min(values) > self.REF_MAX_SPREAD:
                samples.clear()
                samples.append((now, floor))
            elif len(samples) >= 3 and now - samples[0][0] >= self.REF_CONFIRM_SEC - 1e-9:
                candidate = median(values)
                prior = self.floor_reference[self.side]
                self.floor_reference[self.side] = candidate if prior is None else max(prior, candidate)
        else:
            self.reference_samples.clear()
        reference = self.floor_reference[self.side]
        if reference is not None:
            self.floor_drop = reference - floor
            self.relative_sag = (hip >= self.RELATIVE_SAG_MIN_OFFSET
                                 and self.floor_drop >= self.RELATIVE_DROP_MIN
                                 and self.floor_drop >= reference * self.RELATIVE_DROP_FRACTION)

    def _clear_measurements(self):
        self.reference_samples.clear()
        self.floor_drop = self.relative_sag = None
        self.hip_history.clear()
        self.floor_history.clear()
        self.floor_clearance = self.hip_near_floor = None
        self.head_history.clear()
        self.elbow_history.clear()
        self.elbow_shift = None
        self.pending.clear()
        self.hip_offset = self.head_align = self.body_angle = None
        self.last_quality = None

    def tracking_missing(self, workout_time, reason="Pose missing"):
        self.events = []
        self.current_errors = []
        if self.invalid_since is None:
            self.invalid_since = workout_time
        self.last_time = self.pose_since = None
        self.pose_frames = 0
        self.current_hold = 0.0
        self._clear_measurements()
        if workout_time - self.invalid_since >= self.LOSS_GRACE:
            self.active = {code: False for code in self.LABELS}
            self.side = None
        self.stage = "waiting"
        self.status = reason + " - timer paused"

    def _check(self, code, violation, now):
        # Каждое нарушение: один эпизод до подтвержденного исправления.
        if violation is None:
            self.pending.pop(code, None)
            return None
        if violation == self.active[code]:
            self.pending.pop(code, None)
            return violation
        old = self.pending.get(code)
        if old is None or old[0] != violation:
            self.pending[code] = (violation, now, 1)
            return None
        target, since, frames = old
        frames += 1
        self.pending[code] = (target, since, frames)
        if frames >= 3 and now - since >= self.CONFIRM_SEC - 1e-9:
            self.active[code] = target
            self.pending.pop(code, None)
            if target:
                self.log_error(code, now)
                self.events.append(code)
            return target
        return None

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        self.events = []
        self.current_errors = []
        if self.last_time is not None and (workout_time - self.last_time > self.MAX_GAP
                                           or workout_time < self.last_time):
            if self.invalid_since is None:
                self.invalid_since = self.last_time
            self.tracking_missing(workout_time, "Frame gap")
        measured = self._measure(landmarks, aspect_ratio)
        if measured is None:
            self.tracking_missing(workout_time, "Get into side plank / check visibility")
            return None
        if self.invalid_since is not None and workout_time - self.invalid_since >= self.LOSS_GRACE:
            self.active = {code: False for code in self.LABELS}
        self.invalid_since = None
        side, (angle, offset, head, elbow_shift, clearance, near_floor) = measured
        if side != self.side:
            self._clear_measurements()
            self.active = {code: False for code in self.LABELS}
            self.last_time = None
            self.pose_since = None
            self.pose_frames = 0
            self.current_hold = 0.0
            self.side = side
        self.body_angle = angle
        self.elbow_history.append(elbow_shift)
        self.elbow_shift = median(self.elbow_history) if len(self.elbow_history) == 3 else None
        self.hip_history.append(offset)
        self.hip_offset = median(self.hip_history) if len(self.hip_history) == 3 else None
        if clearance is None:
            self.floor_history.clear()
            self.floor_clearance = self.hip_near_floor = None
        else:
            self.floor_history.append((clearance, near_floor))
            if len(self.floor_history) == 3:
                self.floor_clearance = median(v[0] for v in self.floor_history)
                self.hip_near_floor = sum(v[1] for v in self.floor_history) >= 2
            else:
                self.floor_clearance = self.hip_near_floor = None
        if head is None:
            self.head_history.clear()
            self.head_align = None
        else:
            self.head_history.append(head)
            self.head_align = median(self.head_history) if len(self.head_history) == 3 else None
        if self.pose_since is None:
            self.pose_since = workout_time
        self.pose_frames += 1
        if self.pose_frames < 3 or workout_time - self.pose_since < self.ENTRY_CONFIRM_SEC - 1e-9:
            self.stage = "waiting"
            self.status = "Hold position - calibrating"
            self.last_time = workout_time
            return angle
        self._relative_sag_check(workout_time)
        hip_ready = self.hip_offset is not None
        head_ready = self.head_align is not None
        tests = {
            "sideplank_hips_sagging": (self.hip_offset > self.HIP_SAG_LIMIT
                                        or self.hip_near_floor is True
                                        or self.relative_sag is True) if hip_ready else None,
            "sideplank_hips_too_high": self.hip_offset < self.HIP_HIGH_LIMIT if hip_ready else None,
            "sideplank_head_alignment": self.head_align < self.HEAD_ALIGN_LIMIT if head_ready else None,
            "sideplank_elbow_position": self.elbow_shift > self.ELBOW_SHIFT_LIMIT if self.elbow_shift is not None else None,
        }
        states = {code: self._check(code, violation, workout_time) for code, violation in tests.items()}
        self.current_errors = [self.LABELS[c] for c, state in states.items() if state is True]
        quality = "bad" if any(v is True for v in states.values()) else (
            "good" if all(v is False for v in states.values()) else "unassessed")
        # Интервал учитывается только между двумя подтвержденными кадрами позы.
        # На границах качества используем N/A, не приписываем весь интервал ошибке.
        if self.stage == "holding" and self.last_time is not None and self.last_quality is not None:
            dt = workout_time - self.last_time
            if 0 <= dt <= self.MAX_GAP:
                bucket = quality if quality == self.last_quality else "unassessed"
                self.hold_seconds += dt
                self.side_seconds[side] += dt
                self.current_hold += dt
                self.longest_hold = max(self.longest_hold, self.current_hold)
                name = {"good": "good_seconds", "bad": "bad_seconds", "unassessed": "unassessed_seconds"}[bucket]
                setattr(self, name, getattr(self, name) + dt)
                self.counter = int(self.hold_seconds + 1e-9)
        self.stage = "holding"
        self.last_time, self.last_quality = workout_time, quality
        self.status = {"good": "Hold - technique OK", "bad": "Correct position",
                       "unassessed": "Hold - checking technique"}[quality]
        return angle


class ReverseLunge(BaseExercise):
    """Обратный выпад: шаг назад, сгибание и возврат ног вместе.
    side — передняя нога; side_counts — физическая нога, шагающая назад.
    """
    START_ANGLE = 150
    DEPTH_ANGLE = 110
    FINISH_ANGLE = 160
    MIN_VISIBILITY = 0.45
    STANDING_FRAMES = 3
    CONFIRM_FRAMES = 2
    MAX_GAP = 1.5
    LOSS_GRACE = 0.65
    PARTIAL_LOSS_GRACE = 2.5
    MIN_MOVEMENT_TIME = 0.25
    LEAN_LIMIT = 25.0
    BACK_KNEE_LIMIT = 115.0
    POSTURE_VERSION = "revlunge-posture-v3"
    POSTURE_MIN_FILTERED = 3
    POSTURE_MIN_COVERAGE = 0.60
    POSTURE_MIN_VIOLATIONS = 3
    BOTTOM_WINDOW = 15.0
    # Кадр зеркалируется до MediaPipe (как в SidePlank).
    SIDES = {"left": (24, 26, 28, 12, 30, 32),
             "right": (23, 25, 27, 11, 29, 31)}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.side_counts = {"left": 0, "right": 0}
        self.last_rep_min = self.last_rep_raw_min = None
        self.last_rep_side = None
        self.last_rep_front = None
        self.last_back_angle = self.last_lean = None
        self.last_posture = {}
        self.posture_events = []
        self.tracking_lost()

    def reset(self):
        self.__init__()

    def tracking_lost(self):
        self.stage = "waiting"
        self.side = None
        self.current_errors = []
        self.status = "Stand tall to calibrate"
        self.last_time = self.invalid_since = None
        self.standing_frames = self.pending_frames = 0
        self.pending_stage = None
        self.raw_angle = self.min_angle = self.raw_min_angle = None
        self.rep_started = None
        self.angle_history = deque(maxlen=3)
        self._diagnostics = []
        self.base_feet = None
        self.back_side = None
        self.facing = None
        self.direction_history = deque(maxlen=5)
        self.full_missing_since = None
        self.rep_has_gap = False
        self.step_has_gap = False

    def tracking_missing(self, workout_time, reason="Pose missing", partial=False):
        if self.stage in ("going_down", "down"):
            self._diagnostics.append((None, None, None))
            self.rep_has_gap = True
        elif self.stage == "up":
            self.step_has_gap = True
        self.current_errors = []
        self.raw_angle = None
        self.angle_history.clear()
        self.standing_frames = self.pending_frames = 0
        self.pending_stage = None
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if partial:
            self.full_missing_since = None
        elif self.full_missing_since is None:
            self.full_missing_since = workout_time
        if (workout_time - self.invalid_since >= self.PARTIAL_LOSS_GRACE or
                (self.full_missing_since is not None and
                 workout_time - self.full_missing_since >= self.LOSS_GRACE) or
                (self.last_time is not None and not 0 <= workout_time - self.last_time <= self.MAX_GAP)):
            self.tracking_lost()
            self.invalid_since = workout_time
            self.full_missing_since = None if partial else workout_time
        self.last_time = workout_time
        self.direction_history.clear()
        self.status = reason + (" - keeping calibration" if self.stage != "waiting" else " - paused")

    def _confirmed(self, target):
        if target is None:
            self.pending_stage = None
            self.pending_frames = 0
            return False
        if self.pending_stage != target:
            self.pending_stage = target
            self.pending_frames = 1
        else:
            self.pending_frames += 1
        return self.pending_frames >= self.CONFIRM_FRAMES

    def _evaluate_posture(self, workout_time):
        # Покрытие считаем по исходным достоверным кадрам, а не по
        # количеству окон медианы: два края теряются при фильтрации.
        rows = self._diagnostics
        bottom = self.min_angle + self.BOTTOM_WINDOW
        near_bottom = lambda row: row[0] is not None and row[0] <= bottom
        back_frames = sum(near_bottom(row) or row[0] is None for row in rows)
        back_valid = sum(near_bottom(row) and row[1] is not None for row in rows)
        lean_valid = sum(row[2] is not None for row in rows)
        back_values, lean_values = [], []
        for i in range(1, len(rows) - 1):
            window = rows[i-1:i+2]
            if near_bottom(rows[i]) and all(row[1] is not None for row in window):
                back_values.append((i, median(row[1] for row in window)))
            if all(row[2] is not None for row in window):
                lean_values.append((i, median(row[2] for row in window)))
        self.last_back_angle = median(v for _, v in back_values) if back_values else None
        self.last_lean = max(v for _, v in lean_values) if lean_values else None
        self.last_posture = {
            "Back knee": {"value": self.last_back_angle, "frames": back_frames,
                          "valid": back_valid, "filtered": len(back_values)},
            "Lean": {"value": self.last_lean, "frames": len(rows),
                     "valid": lean_valid, "filtered": len(lean_values)},
        }
        self.posture_events = []
        checks_complete = True
        for name, values, limit, code, message in (
                ("Back knee", back_values, self.BACK_KNEE_LIMIT,
                 "revlunge_back_knee_not_bent", "Bend back knee"),
                ("Lean", lean_values, self.LEAN_LIMIT,
                 "revlunge_excessive_lean", "Keep torso more upright")):
            stats = self.last_posture[name]
            coverage = stats["valid"] / stats["frames"] if stats["frames"] else 0.0
            enough = (stats["filtered"] >= self.POSTURE_MIN_FILTERED and
                      coverage >= self.POSTURE_MIN_COVERAGE)
            run = longest = 0
            previous = None
            for i, v in values:
                if v > limit:
                    run = run + 1 if previous is not None and i == previous + 1 else 1
                    longest = max(longest, run)
                    previous = i
                else:
                    run, previous = 0, None
            # Подтвержденная серия нарушений не исчезает из-за пропусков
            # в другой части повтора. Для заднего колена дополнительно
            # требуется превышение медианы всей окрестности нижней точки.
            violation = (longest >= self.POSTURE_MIN_VIOLATIONS and
                         stats["value"] is not None and stats["value"] > limit)
            if violation:
                self.log_error(code, workout_time)
                self.current_errors.append(message)
                self.posture_events.append((code, stats["value"], limit))
                verdict = "error"
            elif enough and (name == "Lean" or stats["value"] <= limit):
                verdict = "ok"
            else:
                verdict = "unassessed"
            stats.update(coverage=coverage, violation_run=longest, verdict=verdict)
            checks_complete = checks_complete and verdict != "unassessed"
        return checks_complete

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        self.current_errors = []
        if ((self.last_time is not None and not 0 <= workout_time - self.last_time <= self.MAX_GAP)
                or (self.invalid_since is not None and workout_time - self.invalid_since >= self.PARTIAL_LOSS_GRACE)
                or (self.full_missing_since is not None and workout_time - self.full_missing_since >= self.LOSS_GRACE)):
            self.tracking_lost()

        def point(i):
            p = landmarks[i] if i < len(landmarks) else None
            if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                    and 0 <= p.x <= 1 and 0 <= p.y <= 1
                    and (getattr(p, "visibility", 0) or 0) >= self.MIN_VISIBILITY):
                return None
            return (p.x * aspect_ratio, p.y)

        legs, directions = {}, []
        for side, indices in self.SIDES.items():
            hip, knee, ankle, shoulder, heel, toe = map(point, indices)
            if heel is not None and toe is not None:
                dx = toe[0] - heel[0]
                if abs(dx) >= .012:
                    directions.append(1 if dx > 0 else -1)
            if any(p is None for p in (hip, knee, ankle)):
                continue
            thigh, shin = math.dist(hip, knee), math.dist(knee, ankle)
            if min(thigh, shin) < .015 or not .25 <= thigh / shin <= 4:
                continue
            angle = float(calculate_angle(hip, knee, ankle))
            if not math.isfinite(angle):
                continue
            lean = None if shoulder is None or math.dist(shoulder, hip) < .03 else math.degrees(
                math.atan2(abs(shoulder[0]-hip[0]), hip[1]-shoulder[1]))
            legs[side] = (angle, ankle, thigh+shin, lean)
        if len(legs) != 2:
            self.tracking_missing(workout_time, "Both legs must be visible", partial=bool(legs))
            return None
        self.last_time = workout_time
        self.invalid_since = self.full_missing_since = None
        feet = {s: v[1][0] for s, v in legs.items()}
        scale = max(v[2] for v in legs.values())
        dx = feet['left'] - feet['right']
        together = abs(dx) <= .20 * scale
        straight = all(v[0] >= self.FINISH_ANGLE for v in legs.values())
        observed_direction = directions[0] if directions and len(set(directions)) == 1 else None
        # Направление фиксируем только в устойчивой исходной позе.
        # В процессе шага пятка/носок могут перекрываться или менять проекцию.
        if self.stage in ('waiting', 'up') and together and straight:
            self.direction_history.append(observed_direction)
            history = list(self.direction_history)
            if self.facing is None:
                if len(history) >= self.STANDING_FRAMES and observed_direction is not None and all(
                        d == observed_direction for d in history[-self.STANDING_FRAMES:]):
                    self.facing = observed_direction
            elif len(history) == self.direction_history.maxlen and observed_direction is not None and all(
                    d == observed_direction for d in history):
                self.facing = observed_direction
        else:
            self.direction_history.clear()
        direction = self.facing
        if self.stage == 'waiting':
            self.standing_frames = self.standing_frames + 1 if together and straight else 0
            self.status = 'Stand tall with feet together'
            if self.standing_frames >= self.STANDING_FRAMES and direction is not None and together and straight:
                self.stage = 'up'
                self.base_feet = feet.copy()
                self.status = 'Ready - step backward'
            return None
        if self.stage == 'up':
            self.status = 'Ready - step backward'
            if together and straight:
                self.base_feet = feet.copy()
                self.step_has_gap = False
                self.side = self.back_side = None
                self.angle_history.clear()
                self._confirmed(None)
                return None
            if direction is None or self.base_feet is None or abs(dx) < .30 * scale:
                self._confirmed(None)
                return None
            front = 'left' if dx * direction > 0 else 'right'
            back = 'right' if front == 'left' else 'left'
            rear_delta = (feet[back]-self.base_feet[back])*direction
            front_delta = (feet[front]-self.base_feet[front])*direction
            # Не считать обычный выпад с шагом передней ноги вперед.
            if rear_delta > -.18*scale or -rear_delta < abs(front_delta)+.08*scale:
                self._confirmed(None)
                self.status = 'Step backward, not forward'
                return None
            if self.side != front:
                self.side, self.back_side = front, back
                self.angle_history.clear()
                self._confirmed(None)
            self.raw_angle = legs[front][0]
            self.angle_history.append(self.raw_angle)
            angle = median(self.angle_history)
            if not self._confirmed('going_down' if min(angle, legs[back][0]) < self.START_ANGLE else None):
                return angle
            self.stage = 'going_down'
            self._confirmed(None)
            self.rep_started = workout_time
            self.rep_has_gap = self.step_has_gap
            self.min_angle = angle
            self.raw_min_angle = self.raw_angle
            self._diagnostics = []
        else:
            self.raw_angle = legs[self.side][0]
            self.angle_history.append(self.raw_angle)
            angle = median(self.angle_history)
        self.min_angle = min(self.min_angle, angle)
        self.raw_min_angle = min(self.raw_min_angle, self.raw_angle)
        self._diagnostics.append((angle, legs[self.back_side][0], legs[self.side][3]))
        if angle <= self.DEPTH_ANGLE:
            self.stage = 'down'
        self.status = 'Depth OK - bring feet together' if self.stage == 'down' else 'Lowering - target 110 deg'
        if self._confirmed('up' if together and straight and angle >= self.FINISH_ANGLE else None):
            if workout_time - self.rep_started >= self.MIN_MOVEMENT_TIME:
                before = self.errors
                self.counter += 1
                self.side_counts[self.back_side] += 1
                self.last_rep_side = self.back_side
                self.last_rep_front = self.side
                self.last_rep_min, self.last_rep_raw_min = self.min_angle, self.raw_min_angle
                if self.stage == 'down':
                    self.correct_counter += 1
                    self.status = 'Rep counted - depth OK'
                elif self.rep_has_gap:
                    self.status = 'Rep counted - depth unassessed (tracking gap)'
                else:
                    self.log_error('revlunge_not_deep_enough', workout_time)
                    self.current_errors.append('Too shallow')
                    self.status = 'Rep counted - too shallow'
                posture_complete = self._evaluate_posture(workout_time)
                depth_complete = self.stage == 'down' or not self.rep_has_gap
                self._record_rep_quality(before, checks_complete=(depth_complete and posture_complete and not self.rep_has_gap))
                if self.last_rep_quality == 'incorrect':
                    self.status = 'Rep counted - ' + ', '.join(self.current_errors)
                elif self.last_rep_quality == 'correct':
                    self.status = 'Rep counted - correct technique'
                else:
                    self.status = 'Rep counted - insufficient data'
            self.stage = 'up'
            self._confirmed(None)
            self.rep_started = None
            self._diagnostics = []
            self.base_feet = feet.copy()
            self.step_has_gap = False
            self.side = self.back_side = None
            self.angle_history.clear()
        return angle

class CalfRaise(BaseExercise):
    def __init__(self):
        super().__init__()
        self.min_ankle_y = None
        self.max_ankle_y = None
        self.low_reached = False
        self.high_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_ankle = [landmarks[28].x, landmarks[28].y]
        l_ankle = [landmarks[27].x, landmarks[27].y]
        avg_ankle_y = (r_ankle[1] + l_ankle[1]) / 2

        self.current_errors = []

        if self.max_ankle_y is None:
            self.max_ankle_y = avg_ankle_y
            self.min_ankle_y = avg_ankle_y
            return 0

        if avg_ankle_y > self.max_ankle_y:
            self.max_ankle_y = avg_ankle_y
        if avg_ankle_y < self.min_ankle_y:
            self.min_ankle_y = avg_ankle_y

        delta = self.max_ankle_y - self.min_ankle_y

        if self.stage == "down" and avg_ankle_y < self.max_ankle_y - 0.02:
            self.stage = "going_up"
            self.high_reached = False
            self.error_just_counted = False

        if avg_ankle_y < self.max_ankle_y - 0.04:
            self.high_reached = True

        if self.stage in ["up", "going_up"] and avg_ankle_y >= self.max_ankle_y - 0.01:
            self.stage = "down"
            self.counter += 1
            if not self.high_reached:
                self.current_errors.append("Поднимитесь выше")
                if not self.error_just_counted:
                    self.log_error("calfraise_not_high_enough", workout_time)
                    self.error_just_counted = True
            self.high_reached = False

        if self.stage == "up":
            self.stage = "down"
            self.error_just_counted = False

        return delta

class LateralRaise(BaseExercise):
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.high_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh = [landmarks[12].x, landmarks[12].y]
        r_el = [landmarks[14].x, landmarks[14].y]
        r_wr = [landmarks[16].x, landmarks[16].y]
        l_sh = [landmarks[11].x, landmarks[11].y]
        l_el = [landmarks[13].x, landmarks[13].y]
        l_wr = [landmarks[15].x, landmarks[15].y]

        angle_r = calculate_angle(r_sh, r_el, r_wr)
        angle_l = calculate_angle(l_sh, l_el, l_wr)
        avg_angle = (angle_r + angle_l) / 2

        wrist_above_shoulder_r = r_wr[1] < r_sh[1] - 0.03
        wrist_above_shoulder_l = l_wr[1] < l_sh[1] - 0.03
        arms_up = wrist_above_shoulder_r and wrist_above_shoulder_l

        self.current_errors = []
        current_time = time.time()

        if arms_up and self.stage == "down":
            self.stage = "going_up"
            self.wrong_depth_start_time = None
            self.high_angle_reached = False
            self.error_just_counted = False

        if arms_up:
            self.high_angle_reached = True

        if not arms_up and self.stage in ["up", "going_up"]:
            self.stage = "down"
            self.counter += 1
            if not self.high_angle_reached:
                self.current_errors.append("Поднимите руки до уровня плеч")
                if not self.error_just_counted:
                    self.log_error("lateralraise_not_high_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if avg_angle < 150:
            self.current_errors.append("Не сгибайте руки")
            if not self.error_just_counted:
                self.log_error("arms_bent", workout_time)
                self.error_just_counted = True
                error_happened = True

        if 100 < avg_angle < 150 and self.stage in ["going_up", "up"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Поднимите руки до уровня плеч" not in self.current_errors:
                    self.current_errors.append("Поднимите руки до уровня плеч")
                    if not self.error_just_counted:
                        self.log_error("lateralraise_stuck_mid", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class LegRaise(BaseExercise):
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.high_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh = [landmarks[12].x, landmarks[12].y]
        r_hip = [landmarks[24].x, landmarks[24].y]
        r_ankle = [landmarks[28].x, landmarks[28].y]
        l_sh = [landmarks[11].x, landmarks[11].y]
        l_hip = [landmarks[23].x, landmarks[23].y]
        l_ankle = [landmarks[27].x, landmarks[27].y]

        angle_r = calculate_angle(r_sh, r_hip, r_ankle)
        angle_l = calculate_angle(l_sh, l_hip, l_ankle)
        avg_angle = (angle_r + angle_l) / 2

        self.current_errors = []
        current_time = time.time()

        if avg_angle > 130 and self.stage == "down":
            self.stage = "going_up"
            self.wrong_depth_start_time = None
            self.high_angle_reached = False
            self.error_just_counted = False

        if avg_angle > 150:
            self.high_angle_reached = True

        if avg_angle < 120 and self.stage in ["up", "going_up"]:
            self.stage = "down"
            self.counter += 1
            if not self.high_angle_reached:
                self.current_errors.append("Поднимите ноги выше")
                if not self.error_just_counted:
                    self.log_error("legraise_not_high_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if 120 < avg_angle < 145 and self.stage in ["going_up", "up"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Поднимите ноги выше" not in self.current_errors:
                    self.current_errors.append("Поднимите ноги выше")
                    if not self.error_just_counted:
                        self.log_error("legraise_stuck_mid", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class MountainClimber(BaseExercise):
    """Альпинист — считаем подтягивания колена к груди."""
    def __init__(self):
        super().__init__()
        self.prev_knee_up = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_hip = [landmarks[24].x, landmarks[24].y]
        r_knee = [landmarks[26].x, landmarks[26].y]
        r_ankle = [landmarks[28].x, landmarks[28].y]
        l_hip = [landmarks[23].x, landmarks[23].y]
        l_knee = [landmarks[25].x, landmarks[25].y]
        l_ankle = [landmarks[27].x, landmarks[27].y]

        angle_r = calculate_angle(r_hip, r_knee, r_ankle)
        angle_l = calculate_angle(l_hip, l_knee, l_ankle)
        min_angle = min(angle_r, angle_l)

        self.current_errors = []

        # Колено подтянуто — угол маленький (< 100)
        knee_up = min_angle < 100

        if knee_up and not self.prev_knee_up:
            self.counter += 1
            self.error_just_counted = False # Сброс при новом движении

        self.prev_knee_up = knee_up

        error_happened = False
        # Проверка: таз не должен задираться
        if r_hip[1] < r_knee[1] - 0.05:
            self.current_errors.append("Опустите таз")
            if not self.error_just_counted:
                self.log_error("hips_too_high", workout_time)
                self.error_just_counted = True
                error_happened = True

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return min_angle

class Superman(BaseExercise):
    """Супермен — подъём рук и ног лёжа на животе."""
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.high_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh = [landmarks[12].x, landmarks[12].y]
        r_hip = [landmarks[24].x, landmarks[24].y]
        r_ankle = [landmarks[28].x, landmarks[28].y]
        l_sh = [landmarks[11].x, landmarks[11].y]
        l_hip = [landmarks[23].x, landmarks[23].y]
        l_ankle = [landmarks[27].x, landmarks[27].y]

        angle_r = calculate_angle(r_sh, r_hip, r_ankle)
        angle_l = calculate_angle(l_sh, l_hip, l_ankle)
        avg_angle = (angle_r + angle_l) / 2

        self.current_errors = []
        current_time = time.time()

        if avg_angle > 140 and self.stage == "down":
            self.stage = "going_up"
            self.wrong_depth_start_time = None
            self.high_angle_reached = False
            self.error_just_counted = False

        if avg_angle > 160:
            self.high_angle_reached = True

        if avg_angle < 130 and self.stage in ["up", "going_up"]:
            self.stage = "down"
            self.counter += 1
            if not self.high_angle_reached:
                self.current_errors.append("Поднимите руки и ноги выше")
                if not self.error_just_counted:
                    self.log_error("superman_not_high_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if 130 < avg_angle < 155 and self.stage in ["going_up", "up"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Поднимите руки и ноги выше" not in self.current_errors:
                    self.current_errors.append("Поднимите руки и ноги выше")
                    if not self.error_just_counted:
                        self.log_error("superman_stuck_mid", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class DumbbellCurl(BaseExercise):
    """Сгибание рук с гантелями (бицепс)."""
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.high_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh = [landmarks[12].x, landmarks[12].y]
        r_el = [landmarks[14].x, landmarks[14].y]
        r_wr = [landmarks[16].x, landmarks[16].y]
        l_sh = [landmarks[11].x, landmarks[11].y]
        l_el = [landmarks[13].x, landmarks[13].y]
        l_wr = [landmarks[15].x, landmarks[15].y]

        angle_r = calculate_angle(r_sh, r_el, r_wr)
        angle_l = calculate_angle(l_sh, l_el, l_wr)
        avg_angle = (angle_r + angle_l) / 2

        self.current_errors = []
        current_time = time.time()

        if avg_angle < 140 and self.stage == "down":
            self.stage = "going_up"
            self.wrong_depth_start_time = None
            self.high_angle_reached = False
            self.error_just_counted = False

        if avg_angle < 70:
            self.high_angle_reached = True

        if avg_angle > 150 and self.stage in ["up", "going_up"]:
            self.stage = "down"
            self.counter += 1
            if not self.high_angle_reached:
                self.current_errors.append("Согните руки сильнее")
                if not self.error_just_counted:
                    self.log_error("curl_not_high_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if abs(r_el[0] - r_sh[0]) > 0.08:
            self.current_errors.append("Держите локти ближе к корпусу")
            if not self.error_just_counted:
                self.log_error("elbows_flared", workout_time)
                self.error_just_counted = True
                error_happened = True

        if 70 < avg_angle < 140 and self.stage in ["going_up", "up"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Согните руки сильнее" not in self.current_errors:
                    self.current_errors.append("Согните руки сильнее")
                    if not self.error_just_counted:
                        self.log_error("curl_stuck_mid", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class BicycleCrunch(BaseExercise):
    """Велосипед — попеременное подтягивание колена к противоположному локтю."""
    def __init__(self):
        super().__init__()
        self.prev_left_up = False
        self.prev_right_up = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh = [landmarks[12].x, landmarks[12].y]
        l_sh = [landmarks[11].x, landmarks[11].y]
        r_hip = [landmarks[24].x, landmarks[24].y]
        l_hip = [landmarks[23].x, landmarks[23].y]
        r_knee = [landmarks[26].x, landmarks[26].y]
        l_knee = [landmarks[25].x, landmarks[25].y]
        r_ankle = [landmarks[28].x, landmarks[28].y]
        l_ankle = [landmarks[27].x, landmarks[27].y]

        angle_r = calculate_angle(r_hip, r_knee, r_ankle)
        angle_l = calculate_angle(l_hip, l_knee, l_ankle)

        right_knee_up = angle_r < 100
        left_knee_up = angle_l < 100

        self.current_errors = []
        error_happened = False

        if right_knee_up and not self.prev_right_up:
            self.counter += 1
            self.error_just_counted = False
        if left_knee_up and not self.prev_left_up:
            self.counter += 1
            self.error_just_counted = False

        self.prev_right_up = right_knee_up
        self.prev_left_up = left_knee_up

        if right_knee_up:
            dist_to_left_sh = abs(r_knee[0] - l_sh[0])
            dist_to_right_sh = abs(r_knee[0] - r_sh[0])
            if dist_to_left_sh > dist_to_right_sh:
                self.current_errors.append("Тяните колено к противоположному локтю")
                if not self.error_just_counted:
                    self.log_error("wrong_side_twist", workout_time)
                    self.error_just_counted = True
                    error_happened = True

        if left_knee_up:
            dist_to_right_sh = abs(l_knee[0] - r_sh[0])
            dist_to_left_sh = abs(l_knee[0] - l_sh[0])
            if dist_to_right_sh > dist_to_left_sh:
                self.current_errors.append("Тяните колено к противоположному локтю")
                if not self.error_just_counted:
                    self.log_error("wrong_side_twist", workout_time)
                    self.error_just_counted = True
                    error_happened = True

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return min(angle_r, angle_l)
