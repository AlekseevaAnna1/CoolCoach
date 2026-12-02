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
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.high_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh, r_hip, r_knee = [landmarks[12].x, landmarks[12].y], [landmarks[24].x, landmarks[24].y], [landmarks[26].x, landmarks[26].y]
        l_sh, l_hip, l_knee = [landmarks[11].x, landmarks[11].y], [landmarks[23].x, landmarks[23].y], [landmarks[25].x, landmarks[25].y]
        nose = [landmarks[0].x, landmarks[0].y]

        angle_r = calculate_angle(r_sh, r_hip, r_knee)
        angle_l = calculate_angle(l_sh, l_hip, l_knee)
        avg_angle = (angle_r + angle_l) / 2

        self.current_errors = []
        current_time = time.time()

        if avg_angle > 120 and self.stage == "down":
            self.stage = "going_up"
            self.wrong_depth_start_time = None
            self.high_angle_reached = False
            self.error_just_counted = False

        if avg_angle > 160:
            self.high_angle_reached = True

        if avg_angle < 120 and self.stage in ["up", "going_up"]:
            self.stage = "down"
            self.counter += 1
            if not self.high_angle_reached:
                self.current_errors.append("Поднимите таз выше")
                if not self.error_just_counted:
                    self.log_error("bridge_not_high_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if self.stage in ["going_up", "up"]:
            if nose[1] < r_sh[1] - 0.1:
                self.current_errors.append("Не запрокидывайте голову")
                if not self.error_just_counted:
                    self.log_error("head_back", workout_time)
                    self.error_just_counted = True
                    error_happened = True

        if 130 < avg_angle < 155 and self.stage in ["going_up", "up"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Поднимите таз выше" not in self.current_errors:
                    self.current_errors.append("Поднимите таз выше")
                    if not self.error_just_counted:
                        self.log_error("bridge_stuck_mid", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class Crunch(BaseExercise):
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.high_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh = [landmarks[12].x, landmarks[12].y]
        r_hip = [landmarks[24].x, landmarks[24].y]
        r_knee = [landmarks[26].x, landmarks[26].y]
        l_sh = [landmarks[11].x, landmarks[11].y]
        l_hip = [landmarks[23].x, landmarks[23].y]
        l_knee = [landmarks[25].x, landmarks[25].y]

        angle_r = calculate_angle(r_sh, r_hip, r_knee)
        angle_l = calculate_angle(l_sh, l_hip, l_knee)
        avg_angle = (angle_r + angle_l) / 2

        self.current_errors = []
        current_time = time.time()

        if avg_angle > 130 and self.stage == "down":
            self.stage = "going_up"
            self.wrong_depth_start_time = None
            self.high_angle_reached = False
            self.error_just_counted = False

        if avg_angle > 145:
            self.high_angle_reached = True

        if avg_angle < 125 and self.stage in ["up", "going_up"]:
            self.stage = "down"
            self.counter += 1
            if not self.high_angle_reached:
                self.current_errors.append("Поднимите корпус выше")
                if not self.error_just_counted:
                    self.log_error("crunch_not_high_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if 125 < avg_angle < 140 and self.stage in ["going_up", "up"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Поднимите корпус выше" not in self.current_errors:
                    self.current_errors.append("Поднимите корпус выше")
                    if not self.error_just_counted:
                        self.log_error("crunch_stuck_mid", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class Plank(BaseExercise):
    def __init__(self):
        super().__init__()
        self.hold_start_time = None
        self.hold_seconds = 0
        self.was_in_position = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh = [landmarks[12].x, landmarks[12].y]
        r_hip = [landmarks[24].x, landmarks[24].y]
        r_ankle = [landmarks[28].x, landmarks[28].y]
        l_sh = [landmarks[11].x, landmarks[11].y]
        l_hip = [landmarks[23].x, landmarks[23].y]
        l_ankle = [landmarks[27].x, landmarks[27].y]
        nose = [landmarks[0].x, landmarks[0].y]

        angle_r = calculate_angle(r_sh, r_hip, r_ankle)
        angle_l = calculate_angle(l_sh, l_hip, l_ankle)
        avg_angle = (angle_r + angle_l) / 2

        self.current_errors = []
        current_time = time.time()

        in_position = 160 < avg_angle < 195

        if in_position:
            if self.hold_start_time is None:
                self.hold_start_time = current_time
            self.hold_seconds = current_time - self.hold_start_time
            self.counter = int(self.hold_seconds)
            self.was_in_position = True
            self.error_just_counted = False
        else:
            self.hold_start_time = None
            if self.was_in_position:
                if avg_angle <= 160:
                    self.current_errors.append("Держите тело прямым")
                    self.log_error("plank_hips_sagging", workout_time)
                elif avg_angle >= 195:
                    self.current_errors.append("Опустите таз")
                    self.log_error("plank_hips_too_high", workout_time)
                self.was_in_position = False

        error_happened = False
        if nose[1] > r_sh[1] + 0.05:
            self.current_errors.append("Поднимите голову")
            if not self.error_just_counted:
                self.log_error("head_down", workout_time)
                self.error_just_counted = True
                error_happened = True

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class SidePlank(BaseExercise):
    def __init__(self):
        super().__init__()
        self.hold_start_time = None
        self.was_in_position = False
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

        in_position = 155 < avg_angle < 195

        if in_position:
            if self.hold_start_time is None:
                self.hold_start_time = current_time
            self.counter = int(current_time - self.hold_start_time)
            self.was_in_position = True
            self.error_just_counted = False
        else:
            self.hold_start_time = None
            if self.was_in_position:
                self.current_errors.append("Держите тело прямым")
                self.log_error("sideplank_hips_sagging", workout_time)
                self.was_in_position = False

        error_happened = False
        if avg_angle < 150 and not in_position:
            self.current_errors.append("Поднимите таз")
            if not self.error_just_counted:
                self.log_error("sideplank_hips_sagging", workout_time)
                self.error_just_counted = True
                error_happened = True

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class ReverseLunge(BaseExercise):
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.low_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_hip = [landmarks[24].x, landmarks[24].y]
        r_knee = [landmarks[26].x, landmarks[26].y]
        r_ankle = [landmarks[28].x, landmarks[28].y]
        l_hip = [landmarks[23].x, landmarks[23].y]
        l_knee = [landmarks[25].x, landmarks[25].y]
        l_ankle = [landmarks[27].x, landmarks[27].y]
        r_sh = [landmarks[12].x, landmarks[12].y]

        angle_r = calculate_angle(r_hip, r_knee, r_ankle)
        angle_l = calculate_angle(l_hip, l_knee, l_ankle)
        bent_leg_angle = min(angle_r, angle_l)
        torso_angle = calculate_angle(r_sh, r_hip, r_knee)

        self.current_errors = []
        current_time = time.time()

        if bent_leg_angle < 160 and self.stage == "up":
            self.stage = "going_down"
            self.wrong_depth_start_time = None
            self.low_angle_reached = False
            self.error_just_counted = False

        if bent_leg_angle < 105:
            self.low_angle_reached = True

        if bent_leg_angle > 160 and self.stage in ["down", "going_down"]:
            self.stage = "up"
            self.counter += 1
            if not self.low_angle_reached:
                self.current_errors.append("Согните колено глубже")
                if not self.error_just_counted:
                    self.log_error("revlunge_not_deep_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if self.stage in ["going_down", "down"]:
            if torso_angle < 140:
                self.current_errors.append("Выпрямите спину")
                if not self.error_just_counted:
                    self.log_error("torso_not_straight", workout_time)
                    self.error_just_counted = True
                    error_happened = True

        if 105 < bent_leg_angle < 140 and self.stage in ["going_down", "down"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Опуститесь ниже" not in self.current_errors:
                    self.current_errors.append("Опуститесь ниже")
                    if not self.error_just_counted:
                        self.log_error("revlunge_stuck_high", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return bent_leg_angle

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
