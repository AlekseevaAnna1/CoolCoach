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
    # Wrist-to-head distance, as percent of shoulder-to-hip length.
    HAND_DISTANCE_LIMIT = 40.0  # initial camera-test threshold
    HAND_VISIBILITY = 0.55
    HAND_MIN_COVERAGE = 0.30  # filtered frames / all frames; side-view acceptance only
    HAND_NAMES = ("Left hand distance", "Right hand distance")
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
        self.check_names = ("Hip lift", "Foot shift", "Head low angle", "Head delta") + self.HAND_NAMES
        self.check_frames = dict.fromkeys(self.check_names, 0)
        self.check_valid = dict.fromkeys(self.check_names, 0)
        self.check_history = {name: deque(maxlen=3) for name in self.check_names}
        self.check_values = {name: [] for name in self.check_names}
        self.check_run = {name: None for name in ("hip", "foot", "head", "hand_left", "hand_right")}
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

    def _hand_distances(self, landmarks, aspect_ratio, scale):
        """Reliable visible wrists only; missing points never mean a violation."""
        if scale < 0.04:
            return {}
        def point(index):
            p = self._point(landmarks, index, aspect_ratio)
            if p is None or landmarks[index].visibility < self.HAND_VISIBILITY:
                return None
            return p
        heads = [p for i in (7, 8, 0) if (p := point(i)) is not None]
        if not heads:
            return {}
        vals = {}
        for name, index in zip(self.HAND_NAMES, (15, 16)):
            wrist = point(index)
            if wrist is not None:
                vals[name] = 100.0 * min(math.dist(wrist, h) for h in heads) / scale
        return vals

    def _sample_checks(self, candidate, now, landmarks, aspect_ratio):
        _, _, _, hip, _, _, _, ankle = candidate
        ref = self.tech_reference
        scale, h0, a0, head0 = (ref.get(k) for k in ("scale", "hip", "ankle", "head"))
        vals = self._hand_distances(landmarks, aspect_ratio, candidate[5])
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
            "hand_left": self.HAND_NAMES[0] in filtered and filtered[self.HAND_NAMES[0]] > self.HAND_DISTANCE_LIMIT,
            "hand_right": self.HAND_NAMES[1] in filtered and filtered[self.HAND_NAMES[1]] > self.HAND_DISTANCE_LIMIT,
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

    def _sample(self, candidate, workout_time, landmarks, aspect_ratio):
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
        self._sample_checks(candidate, workout_time, landmarks, aspect_ratio)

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
        # One error per rep, even if both wrists are far away.
        if any(self.check_confirmed[key] and enough[name] for key, name in zip(
                ("hand_left", "hand_right"), self.HAND_NAMES)):
            self.log_error("crunch_hands_position", workout_time)
            self.current_errors.append("Keep hands near your head")
        height_known = self.peak >= self.target_rise or not self.rep_missing
        # Side-view: the hidden wrist must not invalidate the visible one.
        # Relax coverage only for accepting a hand assessment, not for errors.
        hands_known = (any(self._measurement_sufficient(
            self.last_posture[name], self.TECH_MIN_FILTERED, self.HAND_MIN_COVERAGE)
            for name in self.HAND_NAMES)
            and not any(self.check_confirmed[key] for key in ("hand_left", "hand_right")))
        other_checks_known = all(enough[name] for name in self.check_names
                                 if name not in self.HAND_NAMES)
        self._record_rep_quality(before, height_known and other_checks_known and hands_known)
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
                self._sample(candidate, workout_time, landmarks, aspect_ratio)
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
            self._sample(candidate, workout_time, landmarks, aspect_ratio)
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
    HEIGHT_TOLERANCE_MIN = 0.17
    # Экспериментальные пороги по журналам реальной камеры.
    FOOT_ANGLE_TARGET = 38.0
    ANKLE_ANGLE_TARGET = 30.0
    ANGLE_MIN_FILTERED = 5
    ANGLE_MIN_COVERAGE = 0.60
    RETURN_THRESHOLD = 0.018
    MIN_REP_DURATION = 0.25
    LOSS_GRACE = 0.65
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
        """Оценка амплитуды, отдельная от автомата подсчёта.

        Основной порог 18%. В диапазоне [17%, 18%) допускается
        подъём при надёжных углах и достаточности хотя бы одного из них,
        если не было пропусков измерений. Ниже 17% допуск не действует.
        При отсутствии углов сохраняем прежнюю оценку по высоте.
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
        tolerance_used = (not high and not rep_missing and use_angles
                          and peak_lift >= cls.HEIGHT_TOLERANCE_MIN and not angles_low)
        good = (high or tolerance_used) and not angles_low
        verdict = "correct" if good else ("unassessed" if rep_missing else "incorrect")
        return {"verdict": verdict, "mode": "height+angles" if use_angles else "height-only",
                "foot": foot, "ankle": ankle, "height_ok": high,
                "angles_low": angles_low, "missing": rep_missing,
                "tolerance_used": tolerance_used}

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

    def _motion_signal(self, row, ref, d):
        standard = d["shift"] <= .30 and row["angle"] >= 145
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
            self._posture_on_filtered_frame(posture or {})
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE or
                (self.last_measurement_time is not None and
                 workout_time - self.last_measurement_time >= self.LOSS_GRACE)):
            self._clear_tracking()
            self.invalid_since = workout_time
        self.status = reason + " - show legs"

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        now = workout_time
        self.current_errors = []
        if self.last_measurement_time is not None and not 0 <= now - self.last_measurement_time < self.LOSS_GRACE:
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
            motion, mode = self._motion_signal(row, ref, d)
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
                    self.return_frames = 0
                    self.pending_frames = 0
                    self.status = "Raise heels higher"
            else:
                self.pending_side = None
                self.pending_frames = 0
        else:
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
                self.pending_frames = self.return_frames = 0
                self.peak_lift = 0.0
        return 100 * lift

class LateralRaise(BaseExercise):
    """Combined front raise, horizontal abduction, then lowering; front/oblique view."""
    VERSION = "lateralraise-shrug-v5"
    SIDES = {"left": (11, 13, 15, 23), "right": (12, 14, 16, 24)}
    VISIBILITY = .45
    START_ANGLE = 25.0
    RETURN_ANGLE = 18.0
    TARGET_ANGLE = 78.0
    DIRECTION_TOLERANCE = 35.0
    WRIST_TOLERANCE = .12  # fraction of shoulder-to-hip length
    MIN_REP_DURATION = .25
    LOSS_GRACE = .65
    CONFIRM_FRAMES = 2
    ASYMMETRY_LIMIT = 15.0
    HIGH_LIMIT = 105.0
    WRIST_DIFF_LIMIT = .25  # normalized shoulder-to-hip length
    WRIST_HIGH_LIMIT = .25  # wrist above shoulder, same normalization
    TECHNIQUE_MIN_ANGLE = 45.0
    TECHNIQUE_CONFIRM = 3
    TECHNIQUE_COVERAGE = .60
    ELBOW_LIMIT = 135.0
    ELBOW_MIN_ELEVATION = 65.0
    SHRUG_MIN_ELEVATION = 45.0
    SHRUG_GAP_DROP = .12  # fraction of neutral torso length
    SHRUG_SHOULDER_RISE = .04
    SHRUG_REFERENCE_FRAMES = 5
    EARS = {"left": 7, "right": 8}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.last_rep = None
        self._clear_tracking()

    def reset(self):
        super().reset()
        self.correct_counter = 0
        self.last_rep = None
        self._clear_tracking()

    def _clear_tracking(self):
        self.stage = "waiting"
        self.status = "Lower both arms - stand still"
        self.history = {s: deque(maxlen=3) for s in self.SIDES}
        self.details = {}
        self.invalid_since = None
        self.last_valid_time = None
        self.pending = 0
        self.shrug_reference = {}
        self.shrug_calibration = {s: deque(maxlen=self.SHRUG_REFERENCE_FRAMES) for s in self.SIDES}
        self._clear_rep()
        self.current_errors = []

    def _clear_rep(self):
        self.rep_start = None
        self.rep_missing = False
        self.rep_frames = 0
        self.rep_valid = 0
        self.top_run = 0
        self.phase_run = {p: 0 for p in ("front", "side", "front_top", "side_top")}
        self.front_seen = False
        self.side_seen = False
        self.side_after_front = False
        self.transition_low = False
        self.transition_run = 0
        self.side_before_front = False
        self.front_height = False
        self.side_height = False
        self.high_angle_reached = False
        self.peaks = {s: None for s in self.SIDES}
        self.wrist_best = {s: None for s in self.SIDES}
        self.elbow_min = {s: None for s in self.SIDES}
        self.tech_run = {k: 0 for k in ("asymmetry", "too_high")}
        self.tech_longest = dict(self.tech_run)
        self.tech_valid = 0
        self.tech_angle_diff = None
        self.tech_wrist_diff = None
        self.tech_high_angle = None
        self.tech_wrist_above = None
        self.extra = {k: {s: {"eligible": 0, "valid": 0, "run": 0, "longest": 0,
                             "extreme": None, "rise": None} for s in self.SIDES}
                      for k in ("elbows_bent", "shoulders_raised")}
        self.shrug_history = {s: deque(maxlen=3) for s in self.SIDES}

    def _shrug_measure(self, landmarks, world):
        # Optional measurements must never invalidate the established movement detector.
        result = {}
        if world is None:
            return result
        for s, ids in self.SIDES.items():
            selected = (ids[0], ids[3], self.EARS[s])
            pts = []
            for i in selected:
                if i >= len(landmarks) or i >= len(world):
                    break
                p, q = landmarks[i], world[i]
                if p is None or q is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                        and 0 <= p.x <= 1 and 0 <= p.y <= 1 and (p.visibility or 0) >= self.VISIBILITY):
                    break
                xyz = (q.x, q.y, q.z)
                if not all(math.isfinite(v) for v in xyz):
                    break
                pts.append(xyz)
            if len(pts) != 3:
                continue
            sh, hip, ear = pts
            torso = math.dist(sh, hip)
            gap, rise = sh[1]-ear[1], hip[1]-sh[1]
            if torso >= .10 and .05*torso <= gap <= .8*torso and rise > .5*torso:
                result[s] = (gap, rise, torso)
        return result

    def _calibrate_shrug(self, measures):
        # Only establish a neutral reference at a stable, arms-down position.
        for s, hist in self.shrug_calibration.items():
            if s in self.shrug_reference:
                continue
            if s not in measures:
                hist.clear()
                continue
            hist.append(measures[s])
            if len(hist) == self.SHRUG_REFERENCE_FRAMES:
                ref = tuple(median(row[i] for row in hist) for i in range(3))
                if all(max(row[i] for row in hist)-min(row[i] for row in hist) <= .06*ref[2]
                       for i in range(3)):
                    self.shrug_reference[s] = ref

    def _collect_extra(self, filtered, rows, measures):
        for s in self.SIDES:
            f, r = filtered[s], rows[s]
            e = self.extra["elbows_bent"][s]
            active = f[0] >= self.ELBOW_MIN_ELEVATION and r[0] >= self.ELBOW_MIN_ELEVATION
            if active:
                e["eligible"] += 1
                e["valid"] += 1
                e["extreme"] = f[2] if e["extreme"] is None else min(e["extreme"], f[2])
            bad = active and f[2] < self.ELBOW_LIMIT and r[2] < self.ELBOW_LIMIT
            e["run"] = e["run"]+1 if bad else 0
            e["longest"] = max(e["longest"], e["run"])
            sh = self.extra["shoulders_raised"][s]
            hist = self.shrug_history[s]
            active = f[0] >= self.SHRUG_MIN_ELEVATION and r[0] >= self.SHRUG_MIN_ELEVATION
            if active:
                sh["eligible"] += 1
            ref = self.shrug_reference.get(s)
            m = measures.get(s)
            bad = False
            if not active or ref is None or m is None:
                hist.clear()
            else:
                gap = (ref[0]-m[0])/ref[2]
                rise = (m[1]-ref[1])/ref[2]
                hist.append((gap, rise))
                if len(hist) == 3:
                    g, h = (median(row[i] for row in hist) for i in range(2))
                    sh["valid"] += 1
                    sh["extreme"] = g if sh["extreme"] is None else max(g, sh["extreme"])
                    sh["rise"] = h if sh["rise"] is None else max(h, sh["rise"])
                    bad = (g > self.SHRUG_GAP_DROP and gap > self.SHRUG_GAP_DROP
                           and h > self.SHRUG_SHOULDER_RISE and rise > self.SHRUG_SHOULDER_RISE)
            sh["run"] = sh["run"]+1 if bad else 0
            sh["longest"] = max(sh["longest"], sh["run"])

    def _finish_extra(self, workout_time):
        result = {}
        for k, msg in (("elbows_bent", "Keep elbows slightly bent"),
                       ("shoulders_raised", "Keep shoulders relaxed")):
            sides = self.extra[k]
            bad = any(d["longest"] >= self.TECHNIQUE_CONFIRM for d in sides.values())
            sufficient = (self.rep_frames > 0 and self.rep_valid/self.rep_frames >= self.TECHNIQUE_COVERAGE
                          and all(d["valid"] >= self.TECHNIQUE_CONFIRM and d["eligible"] > 0
                                  and d["valid"]/d["eligible"] >= self.TECHNIQUE_COVERAGE for d in sides.values()))
            verdict = "incorrect" if bad else ("correct" if sufficient else "unassessed")
            if bad:
                self.log_error("lateralraise_"+k, workout_time)
                self.current_errors.append(msg)
            result[k] = {"verdict": verdict, "sides": {s: dict(d) for s,d in sides.items()}}
        return result

    def _collect_technique(self, filtered, rows):
        # Compare both arms at the same instant, not their independent peaks.
        def metrics(data):
            l, r = data["left"], data["right"]
            return max(l[0], r[0]), abs(l[0]-r[0]), abs(l[1]-r[1]), -min(l[1], r[1])
        top, diff, wd, wa = metrics(filtered)
        rt, rd, rwd, rwa = metrics(rows)
        active = top >= self.TECHNIQUE_MIN_ANGLE and rt >= self.TECHNIQUE_MIN_ANGLE
        if active:
            self.tech_valid += 1
            for key, value in (("tech_angle_diff", diff), ("tech_wrist_diff", wd),
                               ("tech_high_angle", top), ("tech_wrist_above", wa)):
                prior = getattr(self, key)
                setattr(self, key, value if prior is None else max(prior, value))
        checks = {
            "asymmetry": active and ((diff > self.ASYMMETRY_LIMIT and rd > self.ASYMMETRY_LIMIT)
                                      or (wd > self.WRIST_DIFF_LIMIT and rwd > self.WRIST_DIFF_LIMIT)),
            "too_high": active and ((top > self.HIGH_LIMIT and rt > self.HIGH_LIMIT)
                                     or (wa > self.WRIST_HIGH_LIMIT and rwa > self.WRIST_HIGH_LIMIT)),
        }
        for k, bad in checks.items():
            self.tech_run[k] = self.tech_run[k] + 1 if bad else 0
            self.tech_longest[k] = max(self.tech_longest[k], self.tech_run[k])

    def _finish_technique(self, workout_time):
        # Low-amplitude attempts still use the established phase/height verdict;
        # technique is not independently cleared without adequate observations.
        sufficient = (self.tech_valid >= self.TECHNIQUE_CONFIRM and self.rep_frames > 0
                      and self.rep_valid / self.rep_frames >= self.TECHNIQUE_COVERAGE)
        result = {}
        for k, code, msg in (("asymmetry", "lateralraise_asymmetry", "Keep arms at the same height"),
                             ("too_high", "lateralraise_too_high", "Do not raise arms above shoulders")):
            bad = self.tech_longest[k] >= self.TECHNIQUE_CONFIRM
            verdict = "incorrect" if bad else ("correct" if sufficient else "unassessed")
            if bad:
                self.log_error(code, workout_time)
                self.current_errors.append(msg)
            result[k] = {"verdict": verdict, "run": self.tech_longest[k]}
        return result

    def _measure(self, landmarks, world_landmarks):
        # World landmarks are metric estimates, not normalized image coordinates.
        # Image visibility remains the gate; world geometry handles foreshortening.
        if world_landmarks is None:
            return {}
        def point(i):
            if i >= len(landmarks) or i >= len(world_landmarks):
                return None
            p, q = landmarks[i], world_landmarks[i]
            if p is None or q is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                    and 0 <= p.x <= 1 and 0 <= p.y <= 1
                    and (p.visibility or 0) >= self.VISIBILITY):
                return None
            xyz = (q.x, q.y, q.z)
            return xyz if all(math.isfinite(v) for v in xyz) else None
        def sub(a, b):
            return tuple(x-y for x,y in zip(a,b))
        def dot(a, b):
            return sum(x*y for x,y in zip(a,b))
        pts = {s: tuple(map(point, ids)) for s,ids in self.SIDES.items()}
        if any(p is None for row in pts.values() for p in row):
            return {}
        left, right = pts["left"][0], pts["right"][0]
        axis = (right[0]-left[0], 0., right[2]-left[2])
        width = math.hypot(axis[0], axis[2])
        if width < .08 or abs(axis[0])/width < .35:
            return {}  # profile view cannot reliably establish camera-facing forward
        lateral = tuple(v/width for v in axis)
        forward = (lateral[2], 0., -lateral[0])
        if forward[2] > 0:
            forward = tuple(-v for v in forward)
        rows = {}
        for s, (sh, el, wr, hip) in pts.items():
            u, v = sub(el, sh), sub(wr, el)
            torso = math.dist(sh, hip)
            upper, lower = math.hypot(*u), math.hypot(*v)
            if torso < .10 or not (.15 * torso <= upper <= 1.2 * torso
                                  and .12 * torso <= lower <= 1.2 * torso):
                return {}
            elevation = math.degrees(math.atan2(math.hypot(u[0], u[2]), u[1]))
            outward = dot(u, lateral) * (-1 if s == "left" else 1)
            front = dot(u, forward)
            # Direction is irrelevant at rest; components avoid wraparound in median.
            horizontal = math.hypot(outward, front)
            f = front/horizontal if horizontal > .015 else 0.
            o = outward/horizontal if horizontal > .015 else 0.
            cosine = max(-1., min(1., -dot(u,v)/(upper*lower)))
            rows[s] = (elevation, (wr[1]-sh[1])/torso,
                       math.degrees(math.acos(cosine)), f, o)
        return rows

    def tracking_missing(self, workout_time):
        self.current_errors = []
        self.details = {}
        self.pending = self.top_run = self.transition_run = 0
        for k in self.tech_run:
            self.tech_run[k] = 0
        for sides in self.extra.values():
            for d in sides.values():
                d["run"] = 0
        for h in self.shrug_history.values():
            h.clear()
        for h in self.shrug_calibration.values():
            h.clear()
        for p in self.phase_run:
            self.phase_run[p] = 0
        for hist in self.history.values():
            hist.clear()
        if self.rep_start is not None:
            self.rep_missing = True
            self.rep_frames += 1
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE
                or (self.last_valid_time is not None
                    and workout_time - self.last_valid_time >= self.LOSS_GRACE)):
            self._clear_tracking()
        self.status = "Show both arms and hips"

    def _finish(self, workout_time):
        if workout_time - self.rep_start < self.MIN_REP_DURATION:
            self.stage = "down"
            self.status = "Movement too short - ignored"
            self._clear_rep()
            return
        before = self.errors
        self.counter += 1
        sequence_ok = self.front_seen and self.side_after_front and not self.side_before_front
        sequence_error = self.side_before_front or (not sequence_ok and not self.rep_missing)
        height_ok = self.front_height and self.side_height and not self.transition_low
        # Missing a phase is a sequence error, not an invented height measurement.
        height_error = not self.rep_missing and ((self.front_seen and not self.front_height)
                       or (self.side_seen and not self.side_height)
                       or (self.side_after_front and self.transition_low))
        if height_ok:
            self.correct_counter += 1
        if height_error:
            self.log_error("lateralraise_not_high_enough", workout_time)
            self.current_errors.append("Raise both arms to shoulder height")
        if sequence_error:
            self.log_error("lateralraise_incomplete_sequence", workout_time)
            self.current_errors.append("Raise forward, spread sideways, then lower")
        if height_error or sequence_error:
            verdict = "incorrect"
            self.status = "Rep counted - check sequence" if sequence_error else "Rep counted - raise higher"
        elif sequence_ok and height_ok:
            verdict = "correct"
            self.status = "Rep counted - both phases OK"
        else:
            verdict = "unassessed"
            self.status = "Rep counted - phase unknown"
        phase_verdict = verdict
        technique = self._finish_technique(workout_time)
        technique.update(self._finish_extra(workout_time))
        if any(d["verdict"] == "incorrect" for d in technique.values()):
            verdict = "incorrect"
            if not (height_error or sequence_error):
                self.status = next(msg for key, msg in (
                    ("too_high", "Rep counted - arms too high"),
                    ("asymmetry", "Rep counted - arms uneven"),
                    ("elbows_bent", "Rep counted - elbows bent"),
                    ("shoulders_raised", "Rep counted - shoulders raised"))
                    if technique[key]["verdict"] == "incorrect")
        elif verdict == "correct" and any(d["verdict"] == "unassessed" for d in technique.values()):
            verdict = "unassessed"
            self.status = "Rep counted - technique unknown"
        self.last_rep = {"phase_verdict": phase_verdict, "technique": technique,
                         "tech_valid": self.tech_valid, "angle_diff": self.tech_angle_diff,
                         "wrist_diff": self.tech_wrist_diff, "high_angle": self.tech_high_angle,
                         "wrist_above": self.tech_wrist_above, "peak": dict(self.peaks), "wrist": dict(self.wrist_best),
                         "elbow": dict(self.elbow_min), "valid": self.rep_valid,
                         "frames": self.rep_frames, "missing": self.rep_missing,
                         "verdict": verdict, "duration": workout_time - self.rep_start,
                         "front_seen": self.front_seen, "side_seen": self.side_seen,
                         "side_before_front": self.side_before_front,
                         "side_after_front": self.side_after_front, "transition_low": self.transition_low,
                         "front_height": self.front_height, "side_height": self.side_height}
        self._record_rep_quality(before, verdict != "unassessed")
        self.stage = "down"
        self._clear_rep()

    def process(self, landmarks, workout_time, aspect_ratio=1.0, world_landmarks=None):
        self.current_errors = []
        if not math.isfinite(aspect_ratio) or aspect_ratio <= 0:
            self.tracking_missing(workout_time)
            return None
        rows = self._measure(landmarks, world_landmarks)
        if len(rows) != 2:
            self.tracking_missing(workout_time)
            return None
        if (self.last_valid_time is not None
                and workout_time - self.last_valid_time >= self.LOSS_GRACE):
            self._clear_tracking()
        self.invalid_since = None
        self.last_valid_time = workout_time
        for s, row in rows.items():
            self.history[s].append(row)
        if any(len(h) < 3 for h in self.history.values()):
            self.details = {}
            if self.rep_start is not None:
                self.rep_frames += 1
            self.status = "Collecting stable frames"
            return None
        filtered = {s: tuple(median(row[i] for row in h) for i in range(5))
                    for s, h in self.history.items()}
        self.details = filtered
        def down(data):
            return all(a <= self.RETURN_ANGLE and wrist >= .35
                       for a, wrist, *_ in data.values())
        def rising(data):
            return max(row[0] for row in data.values()) >= self.START_ANGLE
        def phase(data, direction, high=False):
            idx = 3 if direction == "front" else 4
            return all(row[0] >= (self.TARGET_ANGLE if high else self.START_ANGLE)
                       and row[idx] >= math.cos(math.radians(self.DIRECTION_TOLERANCE))
                       and (not high or row[1] <= self.WRIST_TOLERANCE)
                       for row in data.values())
        is_down = down(filtered) and down(rows)
        shrug = self._shrug_measure(landmarks, world_landmarks)
        if self.stage in ("waiting", "down") and self.rep_start is None:
            if is_down:
                self._calibrate_shrug(shrug)
            else:
                for h in self.shrug_calibration.values():
                    h.clear()
        if self.stage == "waiting":
            self.pending = self.pending + 1 if is_down else 0
            if self.pending >= 3:
                self.stage = "down"
                self.pending = 0
                self.status = "Ready - raise arms"
            else:
                self.status = "Lower both arms - stand still"
        elif self.stage == "down":
            self.pending = self.pending + 1 if rising(filtered) and rising(rows) else 0
            if self.pending >= self.CONFIRM_FRAMES:
                self._clear_rep()
                self.rep_start = workout_time
                self.pending = 0
                self.stage = "going_up"
            else:
                self.status = "Ready - raise arms"
        if self.rep_start is not None:
            self.rep_frames += 1
            self.rep_valid += 1
            self._collect_technique(filtered, rows)
            self._collect_extra(filtered, rows, shrug)
            for s, (a, wrist, elbow, _, _) in filtered.items():
                self.peaks[s] = a if self.peaks[s] is None else max(self.peaks[s], a)
                self.wrist_best[s] = wrist if self.wrist_best[s] is None else min(self.wrist_best[s], wrist)
                self.elbow_min[s] = elbow if self.elbow_min[s] is None else min(self.elbow_min[s], elbow)
            for name in self.phase_run:
                direction = name.split("_")[0]
                high = name.endswith("_top")
                ok = phase(filtered, direction, high) and phase(rows, direction, high)
                self.phase_run[name] = self.phase_run[name] + 1 if ok else 0
            confirmed = lambda name: self.phase_run[name] >= self.CONFIRM_FRAMES
            if confirmed("front"):
                self.front_seen = True
            if confirmed("front_top") and not self.side_seen:
                self.front_height = True
            if self.front_height and not self.side_height:
                low = min(row[0] for row in filtered.values()) < 65 and min(row[0] for row in rows.values()) < 65
                self.transition_run = self.transition_run + 1 if low else 0
                if self.transition_run >= self.CONFIRM_FRAMES:
                    self.transition_low = True
            if confirmed("side"):
                self.side_seen = True
                if self.front_seen:
                    self.side_after_front = True
                else:
                    self.side_before_front = True
            if confirmed("side_top"):
                self.side_height = True
            self.high_angle_reached = self.front_height and self.side_height
            if self.side_after_front:
                self.stage = "side"
                self.status = "Lower both arms" if self.side_height else "Side raise - shoulder height"
            elif self.front_seen:
                self.stage = "front"
                self.status = "Spread arms sideways" if self.front_height else "Front raise - shoulder height"
            else:
                self.status = "Raise arms forward first"
            self.pending = self.pending + 1 if is_down else 0
            if self.pending >= self.CONFIRM_FRAMES:
                self.pending = 0
                self._finish(workout_time)
        return min(row[0] for row in filtered.values())

class LegRaise(BaseExercise):
    """Supine leg raise, side view. Count and height preserved; independent posture checks on tracked side."""
    VERSION = "legraise-final-v5"
    KNEE_LIMIT = 150.0
    PELVIS_RISE = .10  # fraction of calibrated torso length
    PELVIS_SHOULDER_X = .18
    PELVIS_SHOULDER_Y = .10
    REFERENCE_HIP_X = .20
    POSTURE_CONFIRM = 3
    POSTURE_MIN_FILTERED = 5
    POSTURE_COVERAGE = .60
    CALIBRATION_FRAMES = 10
    HEEL_IDS = {"left": 29, "right": 30}
    POSTURE_CODES = {"knee": ("legraise_knees_bent", "Keep knees nearly straight"),
                     "pelvis": ("legraise_lower_back_lift", "Keep pelvis down")}
    SIDES = {"left": (11, 23, 25, 27), "right": (12, 24, 26, 28)}
    VISIBILITY = .45
    START_ANGLE = 35.0
    RETURN_ANGLE = 25.0  # floor contact allowed, not required
    MIN_ATTEMPT_ANGLE = 40.0
    TARGET_ANGLE = 80.0
    MAX_TORSO_TILT = 25.0
    MIN_REP_DURATION = .35
    LOSS_GRACE = .65
    CONFIRM_FRAMES = 2
    READY_FRAMES = 3

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.last_rep = None
        self._init_posture()
        self._clear_tracking()

    def reset(self):
        super().reset()
        self.correct_counter = 0
        self.last_rep = None
        self._init_posture()
        self._clear_tracking()

    def _clear_rep(self):
        self.rep_start = None
        self.rep_frames = self.rep_valid = 0
        self.rep_missing = False
        self.peak = self.raw_peak = self.knee_min = None
        self.high_angle_reached = False
        self.top_run = 0
        self.posture = self._new_posture()

    def _clear_tracking(self):
        # Any pending completed repetition must be closed before losing the reference.
        self.finish_pending(interrupted=True)
        self.reference = None
        self.calibration.clear()
        self.stage = "waiting"
        self.status = "Lie on back - lower legs"
        self.side = None
        self.direction = None
        self.history = deque(maxlen=3)
        self.pending = 0
        self.invalid_since = self.last_valid_time = None
        self.angle = self.raw_angle = self.knee_angle = None
        self.details = {}
        self.current_errors = []
        self._clear_rep()

    @classmethod
    def _point(cls, landmarks, i, aspect):
        if i >= len(landmarks):
            return None
        p = landmarks[i]
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= cls.VISIBILITY):
            return None
        return (p.x * aspect, p.y)

    def _measure(self, landmarks, aspect):
        rows = {}
        for side, (s, h, k, a) in self.SIDES.items():
            sh, hip, knee, ankle = [self._point(landmarks, i, aspect) for i in (s, h, k, a)]
            if sh is None or hip is None or ankle is None:
                continue
            torso = math.dist(sh, hip)
            leg = math.dist(hip, ankle)
            if torso < .045 or not (.55 * torso <= leg <= 3.2 * torso):
                continue
            direction = 1 if hip[0] > sh[0] else -1
            tilt = math.degrees(math.atan2(abs(hip[1] - sh[1]), abs(hip[0] - sh[0])))
            if tilt > self.MAX_TORSO_TILT:
                continue
            if self.direction is not None and direction != self.direction:
                continue
            elevation = math.degrees(math.atan2(hip[1] - ankle[1], direction * (ankle[0] - hip[0])))
            if elevation < -30 or elevation > 150:
                continue
            knee_angle = None
            if knee is not None and min(math.dist(hip, knee), math.dist(knee, ankle)) > .08 * torso:
                knee_angle = calculate_angle(hip, knee, ankle)
                if not math.isfinite(knee_angle):
                    knee_angle = None
            rows[side] = {"angle": elevation, "knee": knee_angle, "tilt": tilt,
                          "direction": direction, "sh": sh, "hip": hip,
                          "heel": self._point(landmarks, self.HEEL_IDS[side], aspect),
                          "torso": torso, "leg": leg,
                          "visibility": min(landmarks[i].visibility for i in (s, h, a))}
        return rows

    @staticmethod
    def _new_posture():
        return {key: {"frames": 0, "filtered": 0, "run": 0, "longest": 0,
                      "extreme": None, "confirmed_sec": None, "rejects": {}, "history": deque(maxlen=3)}
                for key in ("knee", "pelvis")}

    def _init_posture(self):
        self.reference = None
        self.calibration = deque(maxlen=self.CALIBRATION_FRAMES)
        self.pending_quality = None
        self.last_finalized = None
        self.finalized_counter = 0

    def _calibrate_floor(self, row):
        # User must initially rest straight legs and heels on the floor.
        # Landmarks alone cannot certify that this is actual floor contact.
        if self.reference is not None:
            return
        if (row["heel"] is None or row["knee"] is None or row["knee"] < 150
                or not -15 <= row["angle"] <= 10 or row["tilt"] > 12):
            self.calibration.clear()
            return
        self.calibration.append(row)
        if len(self.calibration) < self.CALIBRATION_FRAMES:
            return
        rows = self.calibration
        scale = median(r["torso"] for r in rows)
        if any(max(r[p][i] for r in rows)-min(r[p][i] for r in rows) > .035*scale
               for p in ("sh", "hip", "heel") for i in (0, 1)):
            return
        self.reference = {"side": self.side, "torso": scale,
                          "leg": median(r["leg"] for r in rows),
                          "floor": median(r["heel"][1] for r in rows),
                          "sh": tuple(median(r["sh"][i] for r in rows) for i in (0,1)),
                          "hip": tuple(median(r["hip"][i] for r in rows) for i in (0,1))}

    def _posture_sample(self, stats, value, limit, low, workout_time):
        stats["frames"] += 1
        if value is None:
            stats["history"].clear()
            stats["run"] = 0
            return
        stats["history"].append(value)
        if len(stats["history"]) < 3:
            return
        v = median(stats["history"])
        stats["filtered"] += 1
        old = stats["extreme"]
        stats["extreme"] = v if old is None else (min(old,v) if low else max(old,v))
        bad = v < limit if low else v > limit
        stats["run"] = stats["run"] + 1 if bad else 0
        stats["longest"] = max(stats["longest"], stats["run"])
        if stats["run"] >= self.POSTURE_CONFIRM and stats["confirmed_sec"] is None:
            stats["confirmed_sec"] = workout_time

    def _posture_gap(self, checks):
        for stats in checks.values():
            stats["history"].clear()
            stats["run"] = 0

    def _reference_reject(self, row, key):
        ref = self.reference
        if ref is None or ref["side"] != self.side:
            return "no_reference"
        scale = ref["torso"]
        if abs(row["hip"][0]-ref["hip"][0]) > self.REFERENCE_HIP_X*scale:
            return "hip_shift"
        if not .80*scale <= row["torso"] <= 1.20*scale:
            return "torso_scale"
        dy = abs(row["sh"][1]-ref["sh"][1])/scale
        if dy > self.PELVIS_SHOULDER_Y:
            return "shoulder_y"
        if abs(row["sh"][0]-ref["sh"][0]) > self.PELVIS_SHOULDER_X*scale:
            return "shoulder_x"
        return None

    @staticmethod
    def _reject_sample(stats, reason):
        if reason is not None:
            stats["rejects"][reason] = stats["rejects"].get(reason, 0) + 1

    def _collect_posture(self, checks, row, workout_time, lower=False):
        ref = self.reference
        if not lower:
            self._posture_sample(checks["knee"], row["knee"], self.KNEE_LIMIT-1e-8, True, workout_time)
        # Retain both absolute and relative hip rise tests. A whole-body
        # translation is not evidence of pelvic lift.
        reason = self._reference_reject(row, "pelvis")
        self._reject_sample(checks["pelvis"], reason)
        value = None
        if reason is None:
            absolute = (ref["hip"][1]-row["hip"][1])/ref["torso"]
            relative = ((ref["hip"][1]-ref["sh"][1])-(row["hip"][1]-row["sh"][1]))/ref["torso"]
            value = min(absolute, relative)
        self._posture_sample(checks["pelvis"], value, self.PELVIS_RISE, False, workout_time)

    def _posture_verdict(self, stats):
        if stats["longest"] >= self.POSTURE_CONFIRM:
            return "incorrect"
        if self._measurement_sufficient(stats, self.POSTURE_MIN_FILTERED, self.POSTURE_COVERAGE):
            return "correct"
        return "unassessed"

    def finish_pending(self, interrupted=False):
        # Counter and height are updated at the original v1 return threshold.
        # Posture is finalized after the subsequent low position, or at workout end.
        pending = self.pending_quality
        if pending is None:
            return
        self.pending_quality = None
        checks = pending["checks"]
        result = {}
        for key, stats in checks.items():
            verdict = self._posture_verdict(stats)
            result[key] = {k: v for k,v in stats.items() if k != "history"}
            result[key]["verdict"] = verdict
            if verdict == "incorrect":
                code, message = self.POSTURE_CODES[key]
                self.log_error(code, stats["confirmed_sec"] if stats["confirmed_sec"] is not None else pending["time"])
                self.current_errors.append(message)
        self._record_rep_quality(pending["errors_before"], pending["height"] != "unassessed"
                                 and all(r["verdict"] != "unassessed" for r in result.values()))
        self.finalized_counter = pending["number"]
        self.last_finalized = {"number": pending["number"], "checks": result,
                               "quality": self.last_rep_quality,
                               "calibrated": pending["calibrated"]}

    def tracking_missing(self, workout_time):
        self.current_errors = []
        self.details = {}
        self.angle = self.raw_angle = self.knee_angle = None
        self.history.clear()
        self.calibration.clear()
        self._posture_gap(self.posture)
        if self.pending_quality is not None:
            self._posture_gap(self.pending_quality["checks"])
            self.pending_quality["checks"]["pelvis"]["frames"] += 1
        self.pending = self.top_run = 0
        if self.rep_start is not None:
            self.rep_frames += 1
            self.rep_missing = True
            for key in ("knee", "pelvis"):
                self.posture[key]["frames"] += 1
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time - self.invalid_since >= self.LOSS_GRACE or
                (self.last_valid_time is not None and workout_time - self.last_valid_time >= self.LOSS_GRACE)):
            self._clear_tracking()
            self.invalid_since = workout_time
            self.status = "Tracking lost - lower legs again"
        else:
            self.status = "Show shoulder, hip and ankle - paused"

    def process(self, landmarks, workout_time, aspect_ratio=1.0):
        self.current_errors = []
        if self.last_valid_time is not None:
            gap = workout_time - self.last_valid_time
            if gap >= self.LOSS_GRACE:
                self._clear_tracking()
            elif gap > .20:
                self.tracking_missing(workout_time)
        rows = self._measure(landmarks, aspect_ratio)
        if self.side is None and rows:
            # Prefer a visible side in the bottom pose. Lock it until tracking resets.
            bottom = {s: row for s, row in rows.items() if row["angle"] <= self.RETURN_ANGLE}
            if bottom:
                self.side = max(bottom, key=lambda s: bottom[s]["visibility"])
                self.direction = bottom[self.side]["direction"]
            else:
                self.details = rows
                self.status = "Lower legs to start"
                return None
        if self.side not in rows:
            self.tracking_missing(workout_time)
            return None
        self.details = rows
        row = rows[self.side]
        self.last_valid_time = workout_time
        self.invalid_since = None
        self.raw_angle = row["angle"]
        self.knee_angle = row["knee"]
        self.history.append(self.raw_angle)
        if len(self.history) < 3:
            self.status = "Collecting stable frames"
            self.angle = None
            return None
        self.angle = median(self.history)
        a = self.angle
        if self.stage in ("waiting", "down") and self.counter == 0:
            self._calibrate_floor(row)
        bottom = max(a, self.raw_angle) <= self.RETURN_ANGLE
        if self.stage == "waiting":
            self.pending = self.pending + 1 if bottom else 0
            if self.pending >= self.READY_FRAMES:
                self.stage = "down"
                self.pending = 0
                self.status = "Ready - raise legs"
            else:
                self.status = "Lower legs - hold briefly"
            return a
        if self.stage == "down":
            if self.pending_quality is not None:
                if max(a, self.raw_angle) <= self.RETURN_ANGLE:
                    self._collect_posture(self.pending_quality["checks"], row, workout_time, lower=True)
                else:
                    self._posture_gap(self.pending_quality["checks"])
            self.pending = self.pending + 1 if min(a, self.raw_angle) >= self.START_ANGLE else 0
            if self.pending < self.CONFIRM_FRAMES:
                self.status = "Ready - raise legs"
                return a
            self.finish_pending()
            self._clear_rep()
            self.rep_start = workout_time
            self.stage = "going_up"
            self.pending = 0
        self.rep_frames += 1
        self.rep_valid += 1
        self._collect_posture(self.posture, row, workout_time)
        self.peak = a if self.peak is None else max(self.peak, a)
        self.raw_peak = self.raw_angle if self.raw_peak is None else max(self.raw_peak, self.raw_angle)
        if self.knee_angle is not None:
            self.knee_min = self.knee_angle if self.knee_min is None else min(self.knee_min, self.knee_angle)
        self.top_run = self.top_run + 1 if min(a, self.raw_angle) >= self.TARGET_ANGLE else 0
        if self.top_run >= self.CONFIRM_FRAMES:
            self.high_angle_reached = True
            self.stage = "up"
        self.status = "Lower legs slowly" if self.high_angle_reached else "Raise legs toward vertical"
        self.pending = self.pending + 1 if bottom else 0
        if self.pending >= self.CONFIRM_FRAMES:
            duration = workout_time - self.rep_start
            self.stage = "down"
            self.pending = 0
            if duration + 1e-9 < self.MIN_REP_DURATION or self.peak < self.MIN_ATTEMPT_ANGLE:
                self.status = "Small or short movement - ignored"
            else:
                self.counter += 1
                before = self.errors
                if self.high_angle_reached:
                    verdict = "correct"
                    self.correct_counter += 1
                    self.status = "Rep counted - height OK"
                elif self.rep_missing:
                    verdict = "unassessed"
                    self.status = "Rep counted - height unknown"
                else:
                    verdict = "incorrect"
                    self.log_error("legraise_not_high_enough", workout_time)
                    self.current_errors.append("Raise legs higher")
                    self.status = "Rep counted - raise higher"
                self.last_rep = {"side": self.side, "peak": self.peak, "raw_peak": self.raw_peak,
                                 "knee_min": self.knee_min, "valid": self.rep_valid,
                                 "frames": self.rep_frames, "missing": self.rep_missing,
                                 "duration": duration, "verdict": verdict}
                self.pending_quality = {"number": self.counter, "checks": self.posture,
                                        "height": verdict, "errors_before": before,
                                        "time": workout_time, "calibrated": self.reference is not None}
            self._clear_rep()
        return a

class MountainClimber(BaseExercise):
    """Cross-body mountain climber: v6 counting with independent technique assessment."""
    VERSION = "mountainclimber-technique-v7"
    # Anatomical landmark IDs (input image in main is mirrored before inference).
    SIDES = {"left": (11, 23, 25, 27, 13), "right": (12, 24, 26, 28, 14)}
    VISIBILITY = .30
    WORLD_VISIBILITY = .45
    READY_OCCLUSION_GRACE = 3.0
    ACTIVE_OCCLUSION_GRACE = 1.2
    START_HIP = 140.0
    START_KNEE = 145.0
    RETURN_ANGLE = 150.0
    MIN_HIP = 115.0
    START_ADVANCE = .30
    DOMINANCE = .18
    SINGLE_SIDE_HIP = 105.0
    MIN_KNEE = 125.0
    MAX_TORSO_TILT = 45.0
    MIN_DURATION = .20
    LOSS_GRACE = .65
    CONFIRM = 2
    PARTIAL_START_HIP = 100.0
    PARTIAL_START_ADVANCE = .45
    PARTIAL_RETURN_HIP = 160.0
    PARTIAL_RETURN_ADVANCE = .15
    PARTIAL_REST_FORWARD = -.30
    FULL_RETURN_RESCUE_HIP = 140.0
    FULL_RETURN_RESCUE_ADVANCE = .15

    # Technique thresholds are experimental; none are used by the counter.
    DEPTH_HIP = 80.0
    DEPTH_ADVANCE = .60
    CROSS_MARGIN = .08
    CROSS_GOOD = -.05
    CROSS_BAD = -.15
    HIP_OFFSET_LIMIT = .12
    TECH_VISIBILITY = .45
    TECH_MIN = 3
    TECH_COVERAGE = .60
    ERROR_CODES = {
        "depth": "mountainclimber_not_deep_enough",
        "cross": "mountainclimber_not_crossed",
        "high": "mountainclimber_hips_too_high",
        "low": "mountainclimber_hips_sagging",
    }
    WARNINGS = {
        "depth": "Pull knee closer",
        "cross": "Knee toward opposite elbow",
        "high": "Lower hips",
        "low": "Raise hips slightly",
    }

    def __init__(self):
        super().__init__()
        self._initialize()

    def reset(self):
        super().reset()
        self._initialize()

    def _initialize(self):
        self.legs = {s: self._new_leg() for s in self.SIDES}
        self.side_counts = dict.fromkeys(self.SIDES, 0)
        self.same_side_repeats = 0
        self.last_side = None
        self.active_side = None
        self.last_rep = None
        self.completed = []
        self.discarded = 0
        self.details = {}
        self.rejects = {}
        self.world_rejects = {}
        self.stage = "waiting"
        self.status = "Start in plank - show both legs"

    @staticmethod
    def _new_leg():
        return {"stage": "waiting", "history": deque(maxlen=3), "run": 0,
                "last_valid": None, "start": None, "frames": 0, "valid": 0,
                "missing": False, "hip_min": 180., "knee_min": 180.,
                "world_valid": 0, "best": None, "cross_max": None,
                "reference": None, "advance_max": 0., "reference_source": None,
                "partial_frames": 0, "partial_drive": False, "knee_valid": 0,
                "tech_samples": []}

    @staticmethod
    def _sub(a, b):
        return tuple(x-y for x,y in zip(a,b))

    @staticmethod
    def _dot(a,b):
        return sum(x*y for x,y in zip(a,b))

    @classmethod
    def _angle(cls,a,b,c):
        u,v = cls._sub(a,b), cls._sub(c,b)
        n = math.sqrt(cls._dot(u,u)*cls._dot(v,v))
        if n < 1e-9:
            return None
        return math.degrees(math.acos(max(-1.,min(1.,cls._dot(u,v)/n))))

    @classmethod
    def _point(cls, landmarks, i, aspect, visibility=None):
        if landmarks is None or i >= len(landmarks):
            return None
        p = landmarks[i]
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p,"visibility",0) or 0) >= (cls.VISIBILITY if visibility is None else visibility)):
            return None
        return (p.x*aspect,p.y)

    def _measure(self, landmarks, side, aspect):
        ids = self.SIDES[side]
        sh,hip,knee,ankle = [self._point(landmarks,i,aspect) for i in ids[:4]]
        if any(p is None for p in (sh,hip,knee)):
            return None
        torso = math.dist(sh,hip)
        if torso < .035 or math.dist(hip,knee) < .025:
            return None
        tilt = math.degrees(math.atan2(abs(sh[1]-hip[1]),abs(sh[0]-hip[0])))
        a = self._angle(sh,hip,knee)
        b = self._angle(hip,knee,ankle) if ankle is not None and math.dist(knee,ankle) >= .025 else None
        if a is None:
            return None
        # Forward knee position along the torso axis, relative to its own hip.
        forward = self._dot(self._sub(knee, hip), self._sub(sh, hip)) / (torso * torso)
        return {"hip": a,"knee": b,"tilt": tilt,"forward":forward}

    def _cross(self, landmarks, world, side, aspect):
        # World distances are diagnostics, never a prerequisite for counting.
        ids = (11,12,23,24,13,14,self.SIDES[side][2])
        if world is None:
            self.world_rejects[side] = "world_missing"
            return None
        pts = []
        for i in ids:
            if self._point(landmarks,i,aspect,self.WORLD_VISIBILITY) is None:
                names = {11:"L_shoulder",12:"R_shoulder",23:"L_hip",24:"R_hip",13:"L_elbow",14:"R_elbow",25:"L_knee",26:"R_knee"}
                p = landmarks[i] if landmarks is not None and i < len(landmarks) else None
                self.world_rejects[side] = f"{names[i]}:{getattr(p, 'visibility', 0) or 0:.2f}"
                return None
            if i >= len(world) or world[i] is None:
                self.world_rejects[side] = f"world_point_{i}"
                return None
            p = world[i]
            q = (p.x,p.y,p.z)
            if not all(math.isfinite(v) for v in q):
                self.world_rejects[side] = f"world_nonfinite_{i}"
                return None
            pts.append(q)
        sl,sr,hl,hr,el,er,k = pts
        mid = lambda a,b: tuple((x+y)/2 for x,y in zip(a,b))
        h,s = mid(hl,hr),mid(sl,sr)
        torso = math.dist(h,s)
        if torso < .10:
            self.world_rejects[side] = "world_torso_geometry"
            return None
        axis = tuple(v/torso for v in self._sub(s,h))
        lateral = self._sub(sr,sl)
        along = self._dot(lateral,axis)
        lateral = tuple(v-along*a for v,a in zip(lateral,axis))
        width = math.sqrt(self._dot(lateral,lateral))
        if width < .08:
            self.world_rejects[side] = "world_shoulder_geometry"
            return None
        lateral = tuple(v/width for v in lateral)
        # Positive means knee is on the opposite side of the torso midline.
        cross = self._dot(self._sub(k,h),lateral)/width * (1 if side=="left" else -1)
        own,opp = (el,er) if side=="left" else (er,el)
        return {"opposite":math.dist(k,opp)/torso,"same":math.dist(k,own)/torso,
                "cross":cross}

    def _lose(self, side, now, partial=False):
        d = self.legs[side]
        d["history"].clear()
        d["run"] = 0
        if d["stage"] == "active":
            d["missing"] = True
            d["frames"] += 1
        if d["last_valid"] is not None and now-d["last_valid"] > self._grace(d, partial):
            if d["stage"] == "active":
                self.discarded += 1
            self.legs[side] = self._new_leg()
            if self.active_side == side:
                self.active_side = None

    def _grace(self, d, partial):
        if not partial:
            return self.LOSS_GRACE
        if d["stage"] == "ready":
            return self.READY_OCCLUSION_GRACE
        if d["stage"] == "active":
            return self.ACTIVE_OCCLUSION_GRACE
        return self.LOSS_GRACE

    def _update_status(self):
        active = [s for s,d in self.legs.items() if d["stage"]=="active"]
        if active:
            self.stage = "active"
            self.status = "Return leg - alternate sides"
        elif any(d["stage"]=="ready" for d in self.legs.values()):
            self.stage = "ready"
            self.status = "Ready - knee to opposite elbow"
        else:
            self.stage = "waiting"
            self.status = "Start in plank - straighten legs"
        if not self.details:
            self.status = "Show shoulder, hip and knee - paused"

    def tracking_missing(self, workout_time):
        self.completed = []
        self.details = {}
        self.rejects = {side: "pose_missing" for side in self.SIDES}
        self.current_errors = []
        for side in self.SIDES:
            self._lose(side,workout_time)
        self._update_status()

    def _collect(self,d,hip,knee,cross,advance):
        d["frames"] += 1
        d["valid"] += 1
        d["hip_min"] = min(d["hip_min"],hip)
        if knee is None:
            d["partial_frames"] += 1
            if hip <= self.PARTIAL_START_HIP and advance is not None and advance >= self.PARTIAL_START_ADVANCE:
                d["partial_drive"] = True
        else:
            d["knee_valid"] += 1
            d["knee_min"] = min(d["knee_min"],knee)
        if cross is not None:
            d["world_valid"] += 1
            if d["best"] is None or cross["opposite"] < d["best"]["opposite"]:
                d["best"] = dict(cross)
            d["cross_max"] = cross["cross"] if d["cross_max"] is None else max(d["cross_max"],cross["cross"])

    def _hip_offset(self, landmarks, side, aspect):
        """Signed projected hip offset from supporting shoulder-ankle line.

        Positive means above the line. Only use a visible, extended support leg.
        This is a 2D proxy, not a measurement of true floor clearance.
        """
        sh,h,k,a = [self._point(landmarks,i,aspect,self.TECH_VISIBILITY)
                    for i in self.SIDES[side][:4]]
        if any(p is None for p in (sh,h,k,a)):
            return None
        torso = math.dist(sh,h)
        if torso < .035 or math.dist(h,k) < .025 or math.dist(k,a) < .025:
            return None
        knee = self._angle(h,k,a)
        if knee is None or knee < 150:
            return None
        dx,dy = self._sub(a,sh)
        length = math.hypot(dx,dy)
        if length < 1.2*torso or abs(dx) < .65*length:
            return None
        hx,hy = self._sub(h,sh)
        along = (hx*dx+hy*dy)/(length*length)
        if not .12 <= along <= .85:
            return None
        return (dy*hx-dx*hy)*(1 if dx>0 else -1)/(length*torso)

    def _collect_tech(self,d,side,hip,advance,cross,landmarks,aspect):
        support = "right" if side=="left" else "left"
        # Samples are tagged with frame numbers so gaps cannot create runs.
        d["tech_samples"].append((d["frames"],hip,advance,cross,
                                  self._hip_offset(landmarks,support,aspect)))

    @staticmethod
    def _run(samples,predicate):
        best=run=0
        prev=None
        for frame,value in samples:
            if prev is None or frame != prev+1:
                run=0
            run=run+1 if value is not None and predicate(value) else 0
            best=max(best,run)
            prev=frame
        return best

    def _assess_technique(self,d,now):
        samples=d["tech_samples"]
        total=d["frames"]
        def enough(n,den):
            return den>0 and n>=self.TECH_MIN and n/den>=self.TECH_COVERAGE
        paired=[(i,(h,a) if a is not None else None) for i,h,a,_,_ in samples]
        depth_valid=sum(v is not None for _,v in paired)
        depth_run=self._run(paired,lambda v:v[0]<=self.DEPTH_HIP and v[1]>=self.DEPTH_ADVANCE)
        # A confirmed deep frame run is sufficient. Absence of depth is not
        # a violation when the active movement contains tracking gaps.
        depth=("correct" if depth_run>=self.TECH_MIN else
               "incorrect" if enough(depth_valid,total) and not d["missing"] else "unassessed")
        # Judge crossing only around the actual peak, never in the return/plank.
        peak=[(i,c) for i,h,a,c,_ in samples
              if a is not None and h<=min(90.,d["hip_min"]+20.) and a>=.60*d["advance_max"]]
        valid_cross=sum(c is not None for _,c in peak)
        good_run=self._run(peak,lambda c:c["cross"]>=self.CROSS_GOOD and c["same"]-c["opposite"]>=self.CROSS_MARGIN)
        bad_run=self._run(peak,lambda c:c["cross"]<=self.CROSS_BAD and c["opposite"]-c["same"]>=self.CROSS_MARGIN)
        crossing="unassessed"
        if depth=="correct" and enough(valid_cross,len(peak)):
            if good_run>=self.TECH_MIN and bad_run<self.TECH_MIN:
                crossing="correct"
            elif bad_run>=self.TECH_MIN and good_run<self.TECH_MIN and not d["missing"]:
                crossing="incorrect"
        # Median filter the supporting-leg hip line independently of the counter.
        history=deque(maxlen=3)
        offsets=[]
        prev=None
        for i,_,_,_,v in samples:
            if prev is None or i!=prev+1 or v is None:
                history.clear()
            if v is not None:
                history.append(v)
            offsets.append((i,median(history) if len(history)==3 else None))
            prev=i
        measured=[v for _,v in offsets if v is not None]
        high_run=self._run(offsets,lambda v:v>self.HIP_OFFSET_LIMIT)
        low_run=self._run(offsets,lambda v:v< -self.HIP_OFFSET_LIMIT)
        def posture(run):
            if run>=self.TECH_MIN:
                return "incorrect"
            return "correct" if enough(len(measured),total) else "unassessed"
        results={"depth": {"verdict":depth,"valid":depth_valid,"frames":total,"run":depth_run},
                 "cross": {"verdict":crossing,"valid":valid_cross,"frames":len(peak),"good_run":good_run,"bad_run":bad_run},
                 "high": {"verdict":posture(high_run),"valid":len(measured),"frames":total,"run":high_run,"value":max(measured) if measured else None},
                 "low": {"verdict":posture(low_run),"valid":len(measured),"frames":total,"run":low_run,"value":min(measured) if measured else None}}
        before=self.errors
        for name,check in results.items():
            if check["verdict"]=="incorrect":
                self.log_error(self.ERROR_CODES[name],now)
                self.current_errors.append(self.WARNINGS[name])
        self._record_rep_quality(before,all(v["verdict"]=="correct" for v in results.values()))
        return results

    def process(self, landmarks, workout_time, aspect_ratio=1., world_landmarks=None):
        self.completed = []
        self.current_errors = []
        self.details = {}
        now = workout_time
        filtered = {}
        self.rejects = {}
        self.world_rejects = {}
        rows = {side: self._measure(landmarks, side, aspect_ratio) for side in self.SIDES}
        # Measure both legs before deciding which one owns a repetition.
        for side in self.SIDES:
            d = self.legs[side]
            row = rows[side]
            other = "right" if side == "left" else "left"
            partial = rows[other] is not None and rows[other]["tilt"] <= self.MAX_TORSO_TILT
            if row is None:
                invalid = [f"{name}:{getattr(landmarks[i], 'visibility', 0):.2f}" if landmarks is not None and i < len(landmarks) and landmarks[i] is not None else name
                           for name,i in zip(("shoulder","hip","knee","ankle"),self.SIDES[side][:4])
                           if self._point(landmarks,i,aspect_ratio) is None]
                self.rejects[side] = ",".join(invalid) or "geometry"
                self._lose(side,now,partial=partial)
                continue
            if d["last_valid"] is not None and now-d["last_valid"] > self._grace(d, partial):
                self._lose(side,now,partial=partial)
                d = self.legs[side]
            d["last_valid"] = now
            cross = self._cross(landmarks,world_landmarks,side,aspect_ratio)
            row["cross"] = cross
            self.details[side] = row
            if row["tilt"] > self.MAX_TORSO_TILT:
                if d["stage"] == "active":
                    self.discarded += 1
                self.legs[side] = self._new_leg()
                if self.active_side == side:
                    self.active_side = None
                continue
            d["history"].append((row["hip"],row["knee"],row["forward"]))
            if len(d["history"]) < 3:
                if d["stage"] == "active":
                    d["frames"] += 1
                continue
            hip = median(x[0] for x in d["history"])
            forward = median(x[2] for x in d["history"])
            knees = [x[1] for x in d["history"] if x[1] is not None]
            knee = median(knees) if len(knees) >= 2 and row["knee"] is not None else None
            # Missing ankle is not a missing knee position. Do not invent a knee angle.
            rescue_return = False
            if knee is None:
                # Keep strict initial calibration, but an active movement may
                # finish at the same hip angle as a full-landmark repetition.
                # Still require backward knee position and the measured knee
                # angle (when available), plus consecutive confirmation frames.
                return_hip = self.RETURN_ANGLE if d["stage"] == "active" else self.PARTIAL_RETURN_HIP
                straight = (min(hip,row["hip"]) >= return_hip
                            and max(forward,row["forward"]) <= self.PARTIAL_REST_FORWARD
                            and (row["knee"] is None or row["knee"] >= self.RETURN_ANGLE)
                            and (d["reference"] is None or max(forward,row["forward"])-d["reference"] <= self.PARTIAL_RETURN_ADVANCE))
            else:
                straight = min(hip,knee,row["hip"],row["knee"]) >= self.RETURN_ANGLE
                # Projection may leave a straightened support leg below 150 deg
                # at the hip. Require the knee itself to be straight and back
                # near its own calibrated position; never use this to calibrate.
                rescue_return = (not straight and d["stage"] == "active"
                                 and d["reference_source"] == "own" and d["reference"] is not None
                                 and min(hip,row["hip"]) >= self.FULL_RETURN_RESCUE_HIP
                                 and min(knee,row["knee"]) >= self.RETURN_ANGLE
                                 and max(forward,row["forward"]) <= self.PARTIAL_REST_FORWARD
                                 and max(forward,row["forward"])-d["reference"] <= self.FULL_RETURN_RESCUE_ADVANCE)
                straight = straight or rescue_return
            if d["stage"] == "waiting":
                d["run"] = d["run"]+1 if straight else 0
                if d["run"] >= self.CONFIRM:
                    d["stage"],d["run"],d["reference"] = "ready",0,forward
                    d["reference_source"] = "own"
            elif d["stage"] == "ready" and straight:
                d["reference"] = forward if d["reference_source"] != "own" else .9*d["reference"]+.1*forward
                d["reference_source"] = "own"
            advance = None if d["reference"] is None else forward-d["reference"]
            row["advance"] = advance
            row["filtered_hip"] = hip
            row["return_ready"] = straight
            row["return_rescue"] = rescue_return
            filtered[side] = (hip,knee,forward,straight,advance,cross)

        # A previously occluded leg may emerge already flexed. Allow a provisional
        # reference ONLY when the other leg is measured straight and calibrated,
        # and this leg has a clear forward drive. Still require its own measured
        # extension to count; never manufacture missing landmarks or alternate by guess.
        if self.active_side is None:
            for side, data in list(filtered.items()):
                d = self.legs[side]
                other = "right" if side == "left" else "left"
                rival = filtered.get(other)
                ref = self.legs[other]
                hip,knee,forward,straight,advance,cross = data
                if (d["stage"] == "waiting" and rival is not None and rival[3]
                        and ref["stage"] == "ready" and ref["reference_source"] == "own"
                        and hip <= 100 and (knee is None or knee <= 110) and forward >= .10
                        and forward-rival[2] >= .45 and forward-ref["reference"] >= .45):
                    d.update(stage="ready",run=0,reference=ref["reference"],reference_source="other")
                    advance = forward-d["reference"]
                    self.details[side]["advance"] = advance
                    filtered[side] = (hip,knee,forward,straight,advance,cross)
        # Finish the existing owner first. No other leg can count in parallel.
        owner = self.active_side
        if owner is not None and owner in filtered:
            d = self.legs[owner]
            hip,knee,forward,straight,advance,cross = filtered[owner]
            self._collect(d,hip,knee,cross,advance)
            self._collect_tech(d,owner,hip,advance,cross,landmarks,aspect_ratio)
            if advance is not None:
                d["advance_max"] = max(d["advance_max"],advance)
            d["run"] = d["run"]+1 if straight else 0
            self.details[owner]["return_run"] = d["run"]
            if d["run"] >= self.CONFIRM:
                duration = now-d["start"]
                if (duration >= self.MIN_DURATION and d["hip_min"] <= self.MIN_HIP
                        and (d["knee_min"] <= self.MIN_KNEE or d["partial_drive"])
                        and d["advance_max"] >= self.START_ADVANCE):
                    self.counter += 1
                    self.side_counts[owner] += 1
                    repeated = self.last_side == owner
                    self.same_side_repeats += int(repeated)
                    self.last_side = owner
                    self.last_rep = {"number":self.counter,"side":owner,"duration":duration,
                                     "hip_min":d["hip_min"],"knee_min":d["knee_min"] if d["knee_valid"] else None,
                                     "partial_frames":d["partial_frames"], "knee_valid":d["knee_valid"],
                                     "valid":d["valid"],"frames":d["frames"],"missing":d["missing"],
                                     "world_valid":d["world_valid"],"best":d["best"],
                                     "cross_max":d["cross_max"],"same_side":repeated,
                                     "advance_max":d["advance_max"], "reference_source":d["reference_source"]}
                    self.last_rep["technique"] = self._assess_technique(d,now)
                    self.last_rep["quality"] = self.last_rep_quality
                    self.completed.append(self.last_rep)
                else:
                    self.discarded += 1
                new = self._new_leg()
                new.update(stage="ready",last_valid=now,history=d["history"],reference=d["reference"] if self.details[owner].get("return_rescue") else forward,reference_source="own")
                self.legs[owner] = new
                self.active_side = None

        # A support leg can bend, but must not independently start a cycle.
        candidates = []
        for side, data in filtered.items():
            d = self.legs[side]
            if d["stage"] != "ready":
                continue
            hip,knee,forward,straight,advance,cross = data
            row = self.details[side]
            other = "right" if side == "left" else "left"
            rival = filtered.get(other)
            dominant = (hip <= self.SINGLE_SIDE_HIP if rival is None else
                        forward-rival[2] >= self.DOMINANCE and hip+10 <= rival[0])
            start = (self.active_side is None and advance is not None
                     and (d["reference_source"] == "own" or (rival is not None and rival[3] and forward >= .10 and hip <= 100 and (knee is None or knee <= 110)))
                     and advance >= self.START_ADVANCE and dominant
                     and max(hip,row["hip"]) <= self.START_HIP
                     and (max(knee,row["knee"]) <= self.START_KNEE if knee is not None else
                          max(hip,row["hip"]) <= self.PARTIAL_START_HIP
                          and advance >= self.PARTIAL_START_ADVANCE
                          and (row["knee"] is None or row["knee"] <= self.START_KNEE)))
            d["run"] = d["run"]+1 if start else 0
            if d["run"] >= self.CONFIRM:
                candidates.append((forward,side))
        if candidates:
            _, side = max(candidates)
            d = self.legs[side]
            hip,knee,forward,straight,advance,cross = filtered[side]
            d["stage"],d["run"],d["start"] = "active",0,now
            d["advance_max"] = advance
            self.active_side = side
            self._collect(d,hip,knee,cross,advance)
            self._collect_tech(d,side,hip,advance,cross,landmarks,aspect_ratio)
            for other in self.SIDES:
                if other != side:
                    self.legs[other]["run"] = 0
        self._update_status()
        return min((r["knee"] for r in self.details.values() if r["knee"] is not None),default=None)


class Superman(BaseExercise):
    """Bird dog: opposite arm/leg reach from quadruped, one return = one rep."""
    VERSION = "superman-birddog-v5"
    SIDES = {"left": (11, 13, 15, 23, 25, 27),
             "right": (12, 14, 16, 24, 26, 28)}
    VISIBILITY = .35
    TECH_VISIBILITY = .45
    START = 65.
    RETURN = 74.
    # Experimental tolerances for a side / slightly oblique camera.
    HEIGHT_LIMITS = {"arm": (40., 20.), "leg": (5., 25.)}  # below, above
    # Arm overshoot: wrist above the torso line, corroborated by upper arm.
    # Experimental projected-angle thresholds; do not change low-arm detection.
    ARM_HIGH_WRIST = 12.
    ARM_HIGH_UPPER = 5.
    # Additional evidence for a shallow arm reach, technique only.
    ARM_WEAK_MOTION = 85.
    ARM_WEAK_REACH = .30
    ARM_WEAK_WRIST_REACH = .35
    ARM_WEAK_WRIST_MOTION = 80.
    PEAK_WINDOW = 20.
    HEIGHT_MIN_VALID = 5
    HEIGHT_COVERAGE = .70
    LOSS_GRACE = .8
    MIN_DURATION = .3
    ERROR_CODES = {
        "arm_low": "superman_arm_not_high_enough",
        "arm_high": "superman_arm_too_high",
        "leg_low": "superman_leg_not_high_enough",
        "leg_high": "superman_leg_too_high",
        "cross": "superman_not_crossed",
    }
    MESSAGES = {"arm_low": "Raise arm to torso line", "arm_high": "Lower arm to torso line",
                "leg_low": "Raise leg to torso line", "leg_high": "Lower leg to torso line",
                "cross": "Raise opposite arm and leg"}

    def __init__(self):
        super().__init__()
        self.side_counts = dict.fromkeys(self.SIDES, 0)
        self.same_side_repeats = self.discarded = 0
        self.last_side = self.last_rep = None
        self.tracking_lost()

    def reset(self):
        self.__init__()

    def tracking_lost(self):
        self.stage = "waiting"
        self.status = "Start on hands and knees"
        self.details = {}
        self.current_errors = []
        self.history = {k: deque(maxlen=3) for k in self._keys()}
        self.calibration = deque(maxlen=8)
        self.last_time = self.invalid_since = None
        self.pending = self.return_run = 0
        self.rep_started = None
        self.samples = []
        self.moved = set()
        self.move_runs = dict.fromkeys(self._keys(), 0)
        self.active_missing_since = None

    @classmethod
    def _keys(cls):
        return tuple((kind, side) for kind in ("arm", "leg") for side in cls.SIDES)

    @staticmethod
    def _sub(a,b):
        return tuple(x-y for x,y in zip(a,b))

    @staticmethod
    def _dot(a,b):
        return sum(x*y for x,y in zip(a,b))

    @classmethod
    def _unit(cls,v):
        n = math.sqrt(cls._dot(v,v))
        return tuple(x/n for x in v) if n > 1e-8 else None

    @classmethod
    def _angle(cls,a,b):
        u,v = cls._unit(a),cls._unit(b)
        if u is None or v is None:
            return None
        return math.degrees(math.acos(max(-1.,min(1.,cls._dot(u,v)))))

    @classmethod
    def _point(cls,landmarks,i,aspect,world=False,tech=False):
        if landmarks is None or i >= len(landmarks):
            return None
        p = landmarks[i]
        if p is None or (getattr(p,"visibility",0) or 0) < (cls.TECH_VISIBILITY if tech else cls.VISIBILITY):
            return None
        if world:
            v = (p.x,p.y,getattr(p,"z",float('nan')))
        else:
            if not (0 <= p.x <= 1 and 0 <= p.y <= 1):
                return None
            v = (p.x*aspect,p.y)
        return v if all(math.isfinite(x) for x in v) else None

    @classmethod
    def _signed_height(cls, limb, target):
        """Elevation relative to torso, positive above it; ignore lateral yaw.

        Coordinates have y down. Project onto the vertical plane along the
        torso's horizontal direction. No unsigned angle or elbow/knee gate.
        """
        horizontal = tuple(0. if i == 1 else x for i,x in enumerate(target))
        forward = cls._unit(horizontal)
        if forward is None:
            return None
        along = cls._dot(limb, forward)
        if math.hypot(along, limb[1]) < 1e-6 or along <= 0:
            return None  # ambiguous/reversed projection
        elevation = math.degrees(math.atan2(-limb[1], along))
        base = math.degrees(math.atan2(-target[1], cls._dot(target, forward)))
        return elevation - base

    def _measure(self,landmarks,aspect,world):
        p = lambda i: self._point(landmarks,i,aspect)
        w = lambda i: self._point(world,i,1.,True,True)
        rows = {}
        # Use a single projected torso axis for both sides. The 3D pose
        # estimator can introduce a side-dependent depth / roll bias.
        # Keep the old 2D motion signal and FSM completely independent.
        tech = lambda i: self._point(landmarks,i,aspect,tech=True)
        shoulders = [tech(i) for i in (11,12)]
        hips = [tech(i) for i in (23,24)]
        common_axis = None
        if all(q is not None for q in shoulders + hips):
            sh_mid = tuple((x+y)/2 for x,y in zip(*shoulders))
            hip_mid = tuple((x+y)/2 for x,y in zip(*hips))
            candidate = self._sub(sh_mid,hip_mid)
            length = math.hypot(*candidate)
            if length >= .035 and abs(candidate[0]) >= .75*length:
                common_axis = candidate
        for side,(si,ei,wi,hi,ki,ai) in self.SIDES.items():
            sh,hip = p(si),p(hi)
            if sh is None or hip is None or math.dist(sh,hip)<.035:
                continue
            axis = self._sub(sh,hip)
            tilt = math.degrees(math.atan2(axis[1],abs(axis[0])))
            if abs(tilt)>40:
                continue
            for kind,ids,direction in (("arm",(si,ei,wi),1),("leg",(hi,ki,ai),-1)):
                a,b,c = map(p,ids)
                target = tuple(direction*x for x in axis)
                if a is None or b is None or math.dist(a,b)<.018:
                    continue
                motion = self._angle(self._sub(b,a),target)
                # Height is measured in the aspect-corrected image plane.
                # The shoulder/hip-to-endpoint and proximal segment must
                # BOTH reach the body line. A raised foot alone is not enough.
                aa,bb,cc = map(tech,ids)
                height = proximal = endpoint = straight = None
                if common_axis is not None and all(q is not None for q in (aa,bb,cc)) and min(math.dist(aa,bb),math.dist(bb,cc)) >= .018:
                    ax = tuple(direction*x for x in common_axis)
                    proximal = self._signed_height(self._sub(bb,aa),ax)
                    endpoint = self._signed_height(self._sub(cc,aa),ax)
                    if proximal is not None and endpoint is not None:
                        height = min(proximal,endpoint)
                    straight = self._angle(self._sub(aa,bb),self._sub(cc,bb))
                mode = "2D-common"
                wrist_reach = wrist_motion = None
                # Arm technique: use the visible ipsilateral torso as a backup
                # only when the common axis is unavailable and side view is reliable.
                # This does not change the motion / rest signals of the counter.
                if kind == "arm":
                    arm_axis = common_axis
                    if arm_axis is None:
                        tsh, thip = tech(si), tech(hi)
                        if tsh is not None and thip is not None:
                            candidate = self._sub(tsh, thip)
                            length = math.hypot(*candidate)
                            if length >= .035 and abs(candidate[0]) >= .75 * length:
                                arm_axis = candidate
                                mode = "2D-side"
                    if arm_axis is not None:
                        if aa is not None and bb is not None and math.dist(aa,bb) >= .018:
                            proximal = self._signed_height(self._sub(bb,aa),arm_axis)
                        if aa is not None and cc is not None and math.dist(aa,cc) >= .035:
                            endpoint = self._signed_height(self._sub(cc,aa),arm_axis)
                            wrist_reach = math.copysign(1.,arm_axis[0]) * (cc[0]-aa[0]) / math.dist(aa,cc)
                            wrist_motion = self._angle(self._sub(cc,aa),arm_axis)
                        if (proximal is not None and endpoint is not None and bb is not None
                                and cc is not None and math.dist(bb,cc) >= .018):
                            height = min(proximal,endpoint)
                            straight = self._angle(self._sub(aa,bb),self._sub(cc,bb))
                # Support/rest: proximal limb points down, not merely away from torso.
                down = (b[1]-a[1])/math.dist(a,b)
                rows[(kind,side)] = {"motion":motion,"height":height,"proximal_height":proximal,"endpoint_height":endpoint,"straight":straight,"mode":mode,"down":down, "reach":math.copysign(1.,target[0])*(b[0]-a[0])/math.dist(a,b),
                                     "wrist_reach":wrist_reach,"wrist_motion":wrist_motion}
        return rows

    def _rest(self,row):
        return row is not None and ((self.RETURN <= row["motion"] <= 130 and row["down"] >= .60) or (row["down"] >= .85 and abs(row["reach"]) <= .30))

    def _moving(self,row):
        return row is not None and row["motion"] <= self.START and row["reach"] >= .32

    def _arm_evidence(self,row):
        # A shallow arm reach must be corroborated by the wrist and elbow;
        # never infer the arm side from the leg side.
        if row is None:
            return False
        if self._moving(row):
            return True
        wr, wm = row.get("wrist_reach"), row.get("wrist_motion")
        return (row["motion"] <= self.ARM_WEAK_MOTION
                and row["reach"] >= self.ARM_WEAK_REACH
                and wr is not None and wm is not None
                and wr >= self.ARM_WEAK_WRIST_REACH
                and wm <= self.ARM_WEAK_WRIST_MOTION)

    def tracking_missing(self,workout_time,reason="Pose missing"):
        self.current_errors=[]
        self.details={}
        self.pending=self.return_run=0
        self.calibration.clear()
        for h in self.history.values(): h.clear()
        self.move_runs=dict.fromkeys(self._keys(),0)
        if self.stage=="active": self.samples.append({})
        if self.invalid_since is None: self.invalid_since=workout_time
        if workout_time-self.invalid_since>=self.LOSS_GRACE or (self.last_time is not None and workout_time-self.last_time>=self.LOSS_GRACE):
            if self.stage=="active": self.discarded+=1
            self.tracking_lost()
            self.invalid_since=workout_time
        self.status=reason+" - paused"

    @staticmethod
    def _run(values):
        longest=run=0
        for value in values:
            run=run+1 if value is True else 0
            longest=max(longest,run)
        return longest

    def _finish(self,now):
        samples=self.samples
        votes={k:sum(self._moving(r.get(k)) for r in samples) for k in self._keys()}
        chosen={kind:max(self.SIDES,key=lambda s:votes[(kind,s)]) for kind in ("arm","leg")}
        # A side needs sustained evidence, not a single landmark jump.
        selected={kind:side if votes[(kind,side)]>=3 and votes[(kind,side)]>=votes[(kind,"right" if side=="left" else "left")]+2 else None for kind,side in chosen.items()}
        arm_votes={side:sum(self._arm_evidence(r.get(("arm",side))) for r in samples)
                   for side in self.SIDES}
        arm_source="strong" if selected["arm"] is not None else "unknown"
        if selected["arm"] is None:
            side=max(self.SIDES,key=lambda s:arm_votes[s])
            other="right" if side=="left" else "left"
            evidence=[self._arm_evidence(r.get(("arm",side))) for r in samples]
            if arm_votes[side]>=arm_votes[other]+2 and self._run(evidence)>=3:
                selected["arm"]=side
                arm_source="wrist-supported"
        checks={}
        for kind in ("arm","leg"):
            side=selected[kind]
            if side is None:
                # A reliably stationary limb is a low attempt; hidden limbs are unknown.
                vals=[all((kind,s) in r and self._rest(r[(kind,s)]) for s in self.SIDES) for r in samples]
                known=sum(vals)>=max(5,.75*len(samples))
                stats={"value":None,"valid":sum(vals),"frames":len(samples),"run_high":0}
                checks[kind+"_low"]={**stats,"verdict":"incorrect" if known else "unassessed"}
                checks[kind+"_high"]={**stats,"verdict":"correct" if known else "unassessed"}
                continue
            key=(kind,side)
            # Keep chronological gaps: no median window may bridge rest or occlusion.
            evidence=self._arm_evidence if kind=="arm" else self._moving
            moving=[r.get(key) if evidence(r.get(key)) else None for r in samples]
            motions=[x["motion"] for x in moving if x is not None]
            best_motion=min(motions,default=None)
            # Only assess the vicinity of the most extended proximal segment.
            # No errors for ordinary ascent / descent.
            low_limit, high_limit = self.HEIGHT_LIMITS[kind]
            top_mask=[x is not None and x["motion"]<=best_motion+self.PEAK_WINDOW for x in moving]
            top=[x for x,eligible in zip(moving,top_mask) if eligible]
            valid_top=sum(x["height"] is not None for x in top)
            missing=sum(key not in r for r in samples)
            enough=(len(top)>=self.HEIGHT_MIN_VALID and valid_top>=self.HEIGHT_MIN_VALID
                    and valid_top>=self.HEIGHT_COVERAGE*(len(top)+missing)
                    and (missing==0 or kind=="arm"))
            filtered=[]
            for i in range(len(moving)):
                window=moving[max(0,i-2):i+1]
                # Do not mix the 2D and 3D measurements within a median window.
                if len(window)==3 and all(x is not None and x["height"] is not None for x in window) and len({x["mode"] for x in window})==1:
                    filtered.append(median(x["height"] for x in window))
                else:
                    filtered.append(None)
            # Keep diagnostics and actual decision windows distinct. A median
            # can use adjacent valid moving frames, but its centre must be at
            # the top; the current trailing window is centred at i-1.
            top_filtered=[v if i>=1 and top_mask[i-1] else None
                          for i,v in enumerate(filtered)]
            values=[v for v in top_filtered if v is not None]
            peak=max(values,default=None)
            enough = enough and len(values)>=3
            # Above the upper bound is never part of a normal ascent or
            # descent. Check sustained overshoot across the entire reach.
            high_values=[v for v in filtered if v is not None]
            high_peak=max(high_values,default=None)
            high_flags=[None if v is None else v>high_limit for v in filtered]
            original_high_run=self._run(high_flags)
            arm_high_stats={}
            if kind=="arm":
                # Independent high-arm scan: examine every reliably measured
                # frame for the selected arm, not just the low-reach window.
                # Both upper arm and wrist must corroborate the overshoot.
                high_flags=[]
                wrist_values=[]
                upper_values=[]
                arm_rows=[r.get(key) for r in samples]
                for i in range(len(arm_rows)):
                    window=arm_rows[max(0,i-2):i+1]
                    if (len(window)!=3 or any(x is None or x["height"] is None for x in window)
                            or len({x["mode"] for x in window})!=1):
                        high_flags.append(None)
                        continue
                    upper=median(x["proximal_height"] for x in window)
                    wrist=median(x["endpoint_height"] for x in window)
                    upper_values.append(upper)
                    wrist_values.append(wrist)
                    high_flags.append(wrist>self.ARM_HIGH_WRIST and upper>self.ARM_HIGH_UPPER)
                high_peak=max(wrist_values,default=None)
                high_values=wrist_values
                arm_high_stats={"wrist_peak":high_peak,
                                "upper_peak":max(upper_values,default=None),
                                "wrist_limit":self.ARM_HIGH_WRIST,
                                "upper_limit":self.ARM_HIGH_UPPER,
                                "arm_source":arm_source,"arm_votes":arm_votes}
            high_run=self._run(high_flags)
            # A normal ascent and descent contain low angles. Only the highest
            # sustained reach can establish insufficient height. A sustained
            # overshoot is an error even if the limb also passed through the target.
            low="unassessed"
            if peak is not None and peak>=-low_limit:
                low="correct"
            elif peak is not None and enough:
                low="incorrect"
            high="incorrect" if high_run>=3 else ("correct" if enough and peak is not None and high_peak is not None and not any(flag is True for flag in high_flags) else "unassessed")
            stats={"value":peak,"valid":valid_top,"frames":len(top)+missing,
                   "filtered":len(values),"run_high":original_high_run,
                   "low_limit":low_limit,"high_limit":high_limit,
                   "proximal_peak":max((x["proximal_height"] for x in top if x["proximal_height"] is not None),default=None),
                   "endpoint_peak":max((x["endpoint_height"] for x in top if x["endpoint_height"] is not None),default=None),
                   "straight_max":max((x["straight"] for x in moving if x is not None and x["straight"] is not None),default=None)}
            checks[kind+"_low"]={**stats,"verdict":low}
            checks[kind+"_high"]={**stats,**arm_high_stats,"value":high_peak,"run_high":high_run,"filtered_all":len(high_values),"verdict":high}
        arm,leg=selected["arm"],selected["leg"]
        overlap=[(self._arm_evidence(r.get(("arm",arm))) and self._moving(r.get(("leg",leg)))) if arm and leg and ("arm",arm) in r and ("leg",leg) in r else None for r in samples]
        simultaneous=self._run(overlap)>=3
        cross="unassessed"
        if arm and leg and simultaneous: cross="correct" if arm!=leg else "incorrect"
        checks["cross"]={"verdict":cross,"value":f"{arm}/{leg}","valid":sum(x is not None for x in overlap),"frames":len(overlap),"arm_source":arm_source,"arm_votes":arm_votes}
        before=self.errors
        self.counter+=1
        if arm is not None:
            self.side_counts[arm]+=1
            self.same_side_repeats+=int(arm==self.last_side)
            self.last_side=arm
        for name,d in checks.items():
            if d["verdict"]=="incorrect":
                self.log_error(self.ERROR_CODES[name],now)
                self.current_errors.append(self.MESSAGES[name])
        self._record_rep_quality(before,all(d["verdict"]!="unassessed" for d in checks.values()))
        self.last_rep={"number":self.counter,"arm":arm,"leg":leg,"duration":now-self.rep_started,"checks":checks,"quality":self.last_rep_quality,"votes":votes}

    def process(self,landmarks,workout_time,aspect_ratio=1.0,world_landmarks=None):
        self.current_errors=[]
        if self.last_time is not None and not 0<=workout_time-self.last_time<self.LOSS_GRACE:
            if self.stage=="active": self.discarded+=1
            self.tracking_lost()
        rows=self._measure(landmarks,aspect_ratio,world_landmarks)
        self.details=rows
        if not rows:
            self.tracking_missing(workout_time)
            return None
        self.invalid_since=None
        self.last_time=workout_time
        for k,h in self.history.items():
            if k in rows: h.append(rows[k]["motion"])
            else: h.clear()
        resting={k for k,r in rows.items() if self._rest(r)}
        neutral=(any(k[0]=="arm" for k in resting) and any(k[0]=="leg" for k in resting) and len(resting)==len(rows))
        moving={k for k,r in rows.items() if len(self.history[k])==3 and median(self.history[k])<=self.START and self._moving(r)}
        angle=min((r["motion"] for r in rows.values()),default=None)
        if self.stage=="waiting":
            if neutral:
                self.calibration.append(None)
                if len(self.calibration)>=5:
                    self.stage="ready"
                    self.status="Ready - opposite arm and leg"
            else: self.calibration.clear()
            return angle
        if self.stage=="ready":
            self.status="Ready - opposite arm and leg"
            self.pending=self.pending+1 if moving else 0
            if self.pending>=2:
                self.stage="active"
                self.rep_started=workout_time
                self.samples=[]
                self.moved=set()
                self.move_runs=dict.fromkeys(self._keys(),0)
                self.return_run=0
                self.active_missing_since=None
        if self.stage=="active":
            self.status="Extend, then return to hands and knees"
            self.samples.append(rows)
            if self.moved - rows.keys():
                if self.active_missing_since is None:
                    self.active_missing_since=workout_time
                elif workout_time-self.active_missing_since>=1.5:
                    self.discarded+=1
                    self.tracking_lost()
                    self.status="Working limb hidden - recalibrate"
                    return angle
            else:
                self.active_missing_since=None
            for k in self.move_runs:
                self.move_runs[k]=self.move_runs[k]+1 if k in moving else 0
                if self.move_runs[k]>=2: self.moved.add(k)
            # Only close a rep when every reliably moved limb has returned; no guessing hidden joints.
            returned=bool(self.moved) and self.moved<=resting and neutral and all(len(self.history[k])==3 and (median(self.history[k])>=self.RETURN or (rows[k]["down"]>=.85 and abs(rows[k]["reach"])<=.30)) for k in self.moved)
            self.return_run=self.return_run+1 if returned else 0
            if self.return_run>=2:
                if workout_time-self.rep_started>=self.MIN_DURATION: self._finish(workout_time)
                else: self.discarded+=1
                self.stage="ready"
                self.pending=self.return_run=0
                self.samples=[]
                self.status="Rep finished - change sides"
        return angle

class DumbbellCurl(BaseExercise):
    """Двуручное сгибание: один цикл подъёма и опускания = одно повторение.

    Ракурс сбоку под углом, обе руки видны. Подсчёт независим от диагностики.
    Счётчик использует 2D и резервный 3D с индивидуальным эталоном.
    Амплитуда оценивается независимо для каждой руки.
    """
    VERSION = "dumbbellcurl-technique-v6"
    SIDES = {"left": (11, 13, 15, 23), "right": (12, 14, 16, 24)}
    VISIBILITY = .35
    TECH_VISIBILITY = .45
    START_ANGLE = 140.0
    MIN_ATTEMPT = 135.0
    TARGET_ANGLE = 70.0
    WORLD_TARGET_MAX = 90.0
    WORLD_MIN_EXCURSION = 55.0
    # A small camera-dependent tolerance requires simultaneous 2D evidence.
    WORLD_TOLERANCE_MAX = 98.0
    WORLD_TOLERANCE_EXCURSION = 48.0
    TOLERANCE_2D_MAX = 25.0
    RETURN_ANGLE = 150.0
    READY_ANGLE = 155.0
    ELBOW_LIMIT = 30.0
    WORLD_START_DROP = 25.0
    WORLD_RETURN_DROP = 12.0
    WORLD_ATTEMPT_DROP = 25.0
    PEAK_GAP_FRAMES = 3
    PEAK_GAP_MARGIN = 12.0
    MIN_DURATION = .25
    LOSS_GRACE = .8
    PARTIAL_GRACE = 1.5
    CONFIRM = 2
    TECH_RUN = 3
    COVERAGE = .60
    ERROR_CODES = {"depth": "curl_not_high_enough", "elbows": "elbows_flared"}
    MESSAGES = {"depth": "Curl both arms higher", "elbows": "Keep elbows close to body"}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.discarded = 0
        self.last_rep = None
        self.last_debug_state = None
        self.last_debug_time = -2.0
        self._clear_tracking()

    def reset(self):
        self.__init__()

    def _clear_tracking(self):
        self.stage = "waiting"
        self.status = "Stand still with both arms down"
        self.details = {}
        self.torso_tilt = None
        self.torso_reference = None
        self.calibration = deque(maxlen=5)
        self.history = {s: deque(maxlen=3) for s in self.SIDES}
        self.last_time = None
        self.invalid_since = None
        self.partial_since = None
        self.pending = 0
        self.pending_side = None
        self.modes = {s:None for s in self.SIDES}
        self.world_history = {s:deque(maxlen=3) for s in self.SIDES}
        self.world_rest = {s:deque(maxlen=5) for s in self.SIDES}
        self.world_reference = {s:None for s in self.SIDES}
        self.current_errors = []
        self.pre_samples = deque(maxlen=18)
        self._clear_rep()

    def _clear_rep(self):
        self.rep_started = None
        self.samples = []
        self.rep_missing = False
        self.owner = None
        self.owner_missing_since = None
        self.tech_history = {s: deque(maxlen=3) for s in self.SIDES}

    def _discard(self):
        if self.stage == "active":
            self.discarded += 1
        self._clear_tracking()

    @staticmethod
    def _angle(a, b):
        norm = math.hypot(*a) * math.hypot(*b)
        if norm <= 1e-9:
            return None
        return math.degrees(math.acos(max(-1., min(1., sum(x*y for x,y in zip(a,b))/norm))))

    @classmethod
    def _point(cls, landmarks, idx, aspect, visibility):
        p = landmarks[idx] if idx < len(landmarks) else None
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= visibility):
            return None
        return (p.x*aspect, p.y)

    def _measure(self, landmarks, aspect, world_landmarks=None):
        def sub(a,b):
            return tuple(x-y for x,y in zip(a,b))
        def world(i):
            if world_landmarks is None or i>=len(world_landmarks):
                return None
            p=world_landmarks[i]
            if p is None or self._point(landmarks,i,aspect,self.VISIBILITY) is None:
                return None
            v=(p.x,p.y,p.z)
            return v if all(math.isfinite(x) for x in v) else None
        rows, torsos = {}, []
        for side, (si, ei, wi, hi) in self.SIDES.items():
            sh, el, wr = [self._point(landmarks, i, aspect, self.VISIBILITY) for i in (si,ei,wi)]
            s, e, h = [self._point(landmarks, i, aspect, self.TECH_VISIBILITY) for i in (si,ei,hi)]
            torso = sub(h,s) if s is not None and h is not None else None
            if torso is not None and math.hypot(*torso) >= .04 and torso[1]>0:
                torsos.append(torso)
            else:
                torso = None
            elbow = None if torso is None or e is None or s is None or math.dist(s,e)<.018 else self._angle(sub(e,s),torso)
            row = {"angle":None,"angle3d":None,"elbow":elbow,"down":False,"mode":None}
            if all(p is not None for p in (sh,el,wr)):
                upper,fore=sub(sh,el),sub(wr,el)
                a,b=math.hypot(*upper),math.hypot(*fore)
                ws,we,ww=[world(i) for i in (si,ei,wi)]
                if all(p is not None for p in (ws,we,ww)):
                    u,f=sub(ws,we),sub(ww,we)
                    aa,bb=math.hypot(*u),math.hypot(*f)
                    if min(aa,bb)>=.06 and .35<=aa/bb<=2.8:
                        row["angle3d"]=self._angle(u,f)
                if min(a,b)>=.018 and .25<=a/b<=4:
                    row.update(angle=self._angle(upper,fore),mode="2D")
                row["down"]=wr[1]>el[1] and el[1]>sh[1]
            if row["angle"] is not None or row["angle3d"] is not None or elbow is not None:
                rows[side]=row
        tilt = None
        if len(torsos)==2:
            dx,dy=(sum(t[i] for t in torsos)/2 for i in (0,1))
            if math.hypot(dx,dy)>=.04:
                tilt=math.degrees(math.atan2(dx,dy))
        return rows,tilt

    def tracking_missing(self, workout_time, reason="Pose missing"):
        self.current_errors = []
        self.details = {}
        self.torso_tilt = None
        self.pending = 0
        self.pending_side = None
        self.calibration.clear()
        for hist in (*self.history.values(), *self.tech_history.values(), *self.world_history.values(), *self.world_rest.values()):
            hist.clear()
        if self.stage == "active":
            self.samples.append({})
            self.rep_missing = True
        elif self.stage == "ready":
            self.pre_samples.append({})
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time-self.invalid_since >= self.LOSS_GRACE or
                self.last_time is not None and workout_time-self.last_time >= self.LOSS_GRACE):
            self._discard()
            self.invalid_since = workout_time
        self.status = reason + " - paused"

    def _sample(self, filtered, rows, tilt):
        sample = {"angle_"+s:filtered.get(s) for s in self.SIDES}
        for s in self.SIDES:
            sample["raw_"+s]=rows.get(s,{}).get("angle")
            sample["mode_"+s]=rows.get(s,{}).get("mode")
            sample["raw3d_"+s]=rows.get(s,{}).get("angle3d")
            hist=self.world_history[s]
            sample["angle3d_"+s]=median(hist) if len(hist)==3 else None
        for name, hist in self.tech_history.items():
            raw = rows.get(name,{}).get("elbow")
            if raw is None:
                hist.clear()
            else:
                hist.append(raw)
            sample["elbow_"+name] = median(hist) if len(hist)==3 else None
        self.samples.append(sample)

    def _peak_observed(self, side, valid):
        # A short missing interval away from a measured peak must not
        # invalidate the whole repetition. Never infer a hidden peak.
        raw=[r.get("raw3d_"+side) for r in self.samples]
        if all(v is not None for v in raw):
            return True
        if not valid:
            return False
        peak=min(valid)
        i=0
        while i<len(raw):
            if raw[i] is not None:
                i+=1
                continue
            start=i
            while i<len(raw) and raw[i] is None:
                i+=1
            if (i-start>self.PEAK_GAP_FRAMES or start==0 or i==len(raw)
                    or min(raw[start-1],raw[i])<peak+self.PEAK_GAP_MARGIN):
                return False
        return True

    def _stats(self, key, limit, low=False):
        values = [row.get(key) for row in self.samples]
        valid = [v for v in values if v is not None]
        run = longest = 0
        for v in values:
            hit = v is not None and (v <= limit if low else v > limit)
            run = run+1 if hit else 0
            longest = max(longest,run)
        enough = len(valid)>=3 and len(valid)>=self.COVERAGE*len(values)
        # Для амплитуды подтверждённое достижение цели достаточно; пропуск
        # кадров не доказывает недоподъём. Для локтей устойчивое нарушение
        # можно зарегистрировать даже при частичном покрытии.
        if low:
            side=key.removeprefix("angle_")
            # Отсутствие второй руки не отменяет измерения первой.
            # Не штрафуем за недоподъём, если у этой руки потеряны кадры
            # или изменился источник угла: верхняя фаза могла быть скрыта.
            raw_complete=all(row.get("raw_"+side) is not None for row in self.samples)
            modes={row.get("mode_"+side) for row in self.samples if row.get("mode_"+side) is not None}
            verdict = "correct" if longest>=2 else "incorrect" if enough and raw_complete and len(modes)==1 else "unassessed"
        else:
            verdict = "incorrect" if longest>=self.TECH_RUN else "correct" if enough else "unassessed"
        return {"value": (min(valid) if low else max(valid)) if valid else None,
                "valid":len(valid), "frames":len(values), "run":longest,
                "limit":limit, "verdict":verdict}

    def _depth(self, side):
        two=self._stats("angle_"+side,self.TARGET_ANGLE,True)
        ref=self.world_reference[side]
        limit=min(self.WORLD_TARGET_MAX,ref-self.WORLD_MIN_EXCURSION) if ref is not None else None
        values=[row.get("angle3d_"+side) for row in self.samples]
        valid=[v for v in values if v is not None]
        run=longest=0
        for v in values:
            run=run+1 if v is not None and limit is not None and v<=limit else 0
            longest=max(longest,run)
        # Never relax an absent or clearly shallow hand on 3D alone.
        # Both signals must confirm the same frames, not unrelated minima.
        tolerance_limit=min(self.WORLD_TOLERANCE_MAX,ref-self.WORLD_TOLERANCE_EXCURSION) if ref is not None else None
        tolerance_run=tolerance_longest=0
        for row,v in zip(self.samples,values):
            v2=row.get("angle_"+side)
            raw2=row.get("raw_"+side)
            raw3=row.get("raw3d_"+side)
            hit=(tolerance_limit is not None and v is not None and raw3 is not None
                 and max(v,raw3)<=tolerance_limit and v2 is not None and raw2 is not None
                 and max(v2,raw2)<=self.TOLERANCE_2D_MAX)
            tolerance_run=tolerance_run+1 if hit else 0
            tolerance_longest=max(tolerance_longest,tolerance_run)
        complete=self._peak_observed(side,valid)
        enough=len(valid)>=3 and len(valid)>=self.COVERAGE*len(values)
        tolerance_used=longest<2 and tolerance_longest>=2
        if limit is not None and (longest>=2 or tolerance_used or enough):
            verdict="correct" if longest>=2 or tolerance_used else "incorrect" if complete else "unassessed"
            result={"value":min(valid),"valid":len(valid),"frames":len(values),"run":longest,
                    "limit":limit,"verdict":verdict,"source":"3D"}
        else:
            result=dict(two,source="2D")
        result.update(angle2d_min=two["value"],angle3d_min=min(valid) if valid else None,
                      reference3d=ref,limit3d=limit,valid3d=len(valid),run3d=longest,
                      excursion3d=ref-min(valid) if ref is not None and valid else None,
                      tolerance_limit3d=tolerance_limit,tolerance_run=tolerance_longest,
                      tolerance_used=tolerance_used)
        return result

    def _finish(self, now):
        duration = now-self.rep_started
        mins = [row.get("angle_"+s) for row in self.samples for s in self.SIDES]
        world_attempt=any(self.world_reference[s] is not None and v is not None
                          and self.world_reference[s]-v>=self.WORLD_ATTEMPT_DROP
                          for s in self.SIDES for v in (r.get("angle3d_"+s) for r in self.samples))
        if duration < self.MIN_DURATION or not (world_attempt or any(v is not None and v<=self.MIN_ATTEMPT for v in mins)):
            self.discarded += 1
            self.status = "Movement too short or small - ignored"
        else:
            self.counter += 1
            checks = {"depth_"+s:self._depth(s) for s in self.SIDES}
            checks.update({"elbow_"+s:self._stats("elbow_"+s,self.ELBOW_LIMIT) for s in self.SIDES})
            before = self.errors
            for group, keys in (("depth",("depth_left","depth_right")),("elbows",("elbow_left","elbow_right"))):
                if any(checks[k]["verdict"]=="incorrect" for k in keys):
                    self.log_error(self.ERROR_CODES[group],now)
                    self.current_errors.append(self.MESSAGES[group])
            if all(checks[k]["verdict"]=="correct" for k in ("depth_left","depth_right")):
                self.correct_counter += 1
            self._record_rep_quality(before,all(v["verdict"]=="correct" for v in checks.values()))
            self.last_rep = {"number":self.counter,"duration":duration,"missing":self.rep_missing,
                             "checks":checks,"quality":self.last_rep_quality,"owner":self.owner}
            self.status = "Rep counted - " + self.last_rep_quality
        self.stage = "ready"
        self.pending = 0
        self.pending_side = None
        self.pre_samples.clear()
        self._clear_rep()

    def process(self, landmarks, workout_time, aspect_ratio=1.0, world_landmarks=None):
        self.current_errors=[]
        if self.last_time is not None and not 0<=workout_time-self.last_time<self.LOSS_GRACE:
            self._discard()
        if self.invalid_since is not None and workout_time-self.invalid_since>=self.LOSS_GRACE:
            self._discard()
        rows,tilt=self._measure(landmarks,aspect_ratio,world_landmarks)
        visible={s:r for s,r in rows.items() if r["angle"] is not None}
        world_visible={s:r for s,r in rows.items() if r["angle3d"] is not None}
        if not visible and not world_visible:
            self.tracking_missing(workout_time,"Arms not reliable")
            return None
        self.details,self.torso_tilt=rows,tilt
        self.last_time,self.invalid_since=workout_time,None
        filtered={}
        for s,hist in self.history.items():
            mode=visible.get(s,{}).get("mode")
            if mode!=self.modes[s] or s not in visible:
                hist.clear()
            self.modes[s]=mode
            if s in visible:
                hist.append(visible[s]["angle"])
                if len(hist)==3:
                    filtered[s]=median(hist)
        for s,hist in self.world_history.items():
            v=rows.get(s,{}).get("angle3d")
            if v is None:
                hist.clear()
            else:
                hist.append(v)
        angle=min(filtered.values()) if filtered else None
        wf={s:median(h) for s,h in self.world_history.items() if len(h)==3}
        def down2(s,limit):
            return (s in filtered and min(filtered[s],visible[s]["angle"])>=limit
                    and visible[s]["down"])
        def world_drop(s):
            ref=self.world_reference[s]
            if ref is None or s not in wf or s not in world_visible:
                return None
            return ref-max(wf[s],world_visible[s]["angle3d"])
        def down(s,limit):
            if s in visible:
                return down2(s,limit) and (world_drop(s) is None or world_drop(s)<self.WORLD_START_DROP)
            ref=self.world_reference[s]
            return (ref is not None and s in wf and s in world_visible
                    and world_visible[s]["down"]
                    and min(wf[s],world_visible[s]["angle3d"])>=ref-self.WORLD_RETURN_DROP)
        def starting(s):
            return (s in filtered and max(filtered[s],visible[s]["angle"])<self.START_ANGLE
                    or world_drop(s) is not None and world_drop(s)>=self.WORLD_START_DROP)
        tracked=set(visible)|{s for s in world_visible if self.world_reference[s] is not None}
        if self.stage in ("waiting","ready") and not any(starting(s) for s in self.SIDES):
            # Не обновлять эталон ни одной руки во время начала сгибания.
            for s,hist in self.world_rest.items():
                v=rows.get(s,{}).get("angle3d")
                if down2(s,self.READY_ANGLE) and v is not None and v>=120 and (self.world_reference[s] is None or v>=self.world_reference[s]-15):
                    hist.append(v)
                    if len(hist)==5 and max(hist)-min(hist)<=10:
                        self.world_reference[s]=median(hist)
                else:
                    hist.clear()
        if self.stage=="waiting":
            eligible=(bool(visible) and all(down2(s,self.READY_ANGLE) for s in visible)
                      and tilt is not None and abs(tilt)<=25)
            if eligible:
                self.calibration.append(tilt)
                if len(self.calibration)==5 and max(self.calibration)-min(self.calibration)<=5:
                    self.torso_reference=median(self.calibration)
                    self.stage="ready"
                    self.status="Ready - curl both arms"
            else:
                self.calibration.clear()
            return angle
        if self.stage=="ready":
            candidates=[s for s in self.SIDES if starting(s)]
            side=self.pending_side if self.pending_side in candidates else min(candidates,key=lambda s: filtered.get(s,180-(world_drop(s) or 0))) if candidates else None
            # Keep recent motion frames, not stationary time. Start buffering
            # before confirmation, including 3D-only motion and filter warmup.
            raw_motion=any((s in visible and visible[s]["angle"]<self.START_ANGLE)
                           or (s in world_visible and self.world_reference[s] is not None
                               and self.world_reference[s]-world_visible[s]["angle3d"]>=15)
                           for s in self.SIDES)
            if raw_motion or self.pre_samples and not all(down(s,self.RETURN_ANGLE) for s in tracked):
                self._sample(filtered,rows,tilt)
                self.pre_samples.append(self.samples.pop())
            elif not candidates:
                self.pre_samples.clear()
            self.pending=self.pending+1 if side is not None and side==self.pending_side else int(side is not None)
            self.pending_side=side
            if self.pending<self.CONFIRM:
                self.status="Ready - curl both arms" if len(visible)==2 else "Ready - one arm visible"
                return angle
            self.stage="active"
            pre=list(self.pre_samples)
            self.pre_samples.clear()
            self._clear_rep()
            # Last buffered frame is sampled in active below; avoid duplication.
            self.samples.extend(pre[:-1])
            self.rep_started=workout_time
            self.owner=side
            self.pending=0
            self.pending_side=None
        if self.stage=="active":
            self.rep_missing |= len(tracked)<2 or len(visible)<2
            self._sample(filtered,rows,tilt)
            if self.owner not in tracked:
                if self.owner_missing_since is None:
                    self.owner_missing_since=workout_time
                if workout_time-self.owner_missing_since>=self.LOSS_GRACE:
                    self._discard()
                    self.status="Tracking arm lost - recalibrate"
                    return None
            else:
                self.owner_missing_since=None
            # Не переключаем руку-владельца внутри одного повторения.
            # Если вторая рука видна и ещё согнута, ждём её возврата.
            straight=down(self.owner,self.RETURN_ANGLE) and all(down(s,self.RETURN_ANGLE) for s in tracked)
            self.status="Curl - then lower both arms"
            self.pending=self.pending+1 if straight else 0
            if self.pending>=self.CONFIRM:
                self._finish(workout_time)
        return angle


class BicycleCrunch(BaseExercise):
    """Велосипед: одно подтягивание колена и возврат = один повтор.

    Подсчёт по ногам, техника по верхней фазе. Камера сбоку под углом.
    Поясница, натяжение шеи и контакт с полом не оцениваются.
    """
    VERSION = "bicyclecrunch-technique-v1"
    SIDES = {"left": (11, 13, 23, 25, 27), "right": (12, 14, 24, 26, 28)}
    VISIBILITY = .35
    TECH_VISIBILITY = .45
    START_HIP = 140.
    MIN_HIP = 130.
    RETURN_HIP = 150.
    RETURN_DELTA = 30.
    START_KNEE = 145.
    MIN_DURATION = .20
    LOSS_GRACE = .75
    CONFIRM = 2
    DEPTH_HIP = 105.
    DEPTH_KNEE = 120.
    EXTEND_KNEE = 150.
    CROSS_NEAR = .80
    CROSS_FAR = 1.05
    CROSS_MARGIN = .15
    PEAK_WINDOW = 20.
    COVERAGE = .60
    TECH_RUN = 3
    ERROR_CODES = {"depth": "bicycle_not_deep_enough", "cross": "wrong_side_twist",
                   "extension": "bicycle_leg_not_extended"}
    MESSAGES = {"depth": "Bring knee closer to chest", "cross": "Reach opposite elbow toward knee",
                "extension": "Straighten the other leg"}

    def __init__(self):
        super().__init__()
        self.side_counts = dict.fromkeys(self.SIDES, 0)
        self.same_side_repeats = 0
        self.last_side = None
        self.discarded = 0
        self.last_rep = None
        self.last_debug_state = None
        self.last_debug_time = -2.
        self.last_time = None
        self._clear_tracking()

    def reset(self):
        self.__init__()

    def _clear_tracking(self):
        self.stage = "waiting"
        self.status = "Lie down and extend a leg"
        self.details = {}
        self.hist = {s: {k: deque(maxlen=3) for k in ("2D", "3D")} for s in self.SIDES}
        self.armed = dict.fromkeys(self.SIDES, False)
        self.rest = {s:{} for s in self.SIDES}
        self.pending = dict.fromkeys(self.SIDES, 0)
        self.ready_frames = 0
        self.missing_since = None
        self._clear_rep()

    def _clear_rep(self):
        self.owner = None
        self.source = None
        self.started = None
        self.samples = []
        self.minimum = 180.
        self.return_run = 0
        self.owner_missing = None
        self.rep_missing = False

    @staticmethod
    def _other(side):
        return "right" if side == "left" else "left"

    @staticmethod
    def _norm(v):
        return math.sqrt(sum(x*x for x in v))

    @staticmethod
    def _sub(a,b):
        return tuple(x-y for x,y in zip(a,b))

    @classmethod
    def _angle(cls,a,b,c):
        if any(p is None for p in (a,b,c)):
            return None
        u,v=cls._sub(a,b),cls._sub(c,b)
        n=cls._norm(u)*cls._norm(v)
        if n < 1e-8:
            return None
        return math.degrees(math.acos(max(-1.,min(1.,sum(x*y for x,y in zip(u,v))/n))))

    def _point(self,landmarks,i,aspect,world=None,visibility=None):
        limit=self.VISIBILITY if visibility is None else visibility
        if landmarks is None or len(landmarks)<=i:
            return None
        p=landmarks[i]
        if p is None or (getattr(p,"visibility",0) or 0)<limit:
            return None
        if not (math.isfinite(p.x) and math.isfinite(p.y) and 0<=p.x<=1 and 0<=p.y<=1):
            return None
        if world is None:
            return (p.x*aspect,p.y)
        if len(world)<=i or world[i] is None:
            return None
        q=world[i]
        if (getattr(q,"visibility",0) or 0)<limit:
            return None
        v=(q.x,q.y,q.z)
        return v if all(math.isfinite(x) for x in v) else None

    def _leg(self,landmarks,side,aspect,world=None,visibility=None):
        sh,_,hip,knee,ankle=self.SIDES[side]
        a,b,c,d=[self._point(landmarks,i,aspect,world,visibility) for i in (sh,hip,knee,ankle)]
        if any(p is None for p in (a,b,c)):
            return None
        torso=self._norm(self._sub(a,b)); thigh=self._norm(self._sub(c,b))
        minimum=.08 if world is not None else .025
        if torso<minimum or thigh<minimum or not .25<=thigh/torso<=1.8:
            return None
        k=None
        if d is not None:
            shin=self._norm(self._sub(d,c))
            if shin>=minimum and .25<=shin/thigh<=3:
                k=self._angle(b,c,d)
        return (self._angle(a,b,c),k)

    def _lying(self,landmarks,aspect):
        for sh,_,hip,_,_ in self.SIDES.values():
            a,b=[self._point(landmarks,i,aspect) for i in (sh,hip)]
            if a is None or b is None:
                continue
            d=self._sub(a,b); length=self._norm(d)
            if length>=.035 and abs(d[0])/length>=.65:
                return True
        return False

    def _cross(self,landmarks,world,aspect,side):
        if world is None:
            return None
        sh,el,hip,knee,_=self.SIDES[side]
        osh,oel,ohip,_,_=self.SIDES[self._other(side)]
        a,b,c,d,k,e,f=[self._point(landmarks,i,aspect,world,self.TECH_VISIBILITY)
                       for i in (sh,hip,osh,ohip,knee,el,oel)]
        if any(p is None for p in (a,b,c,d,k,e,f)):
            return None
        scale=(self._norm(self._sub(a,b))+self._norm(self._sub(c,d)))/2
        if scale<.10:
            return None
        return (self._norm(self._sub(k,f))/scale,self._norm(self._sub(k,e))/scale)

    @staticmethod
    def _run(flags):
        best=n=0
        for f in flags:
            n=n+1 if f else 0
            best=max(best,n)
        return best

    def _sample(self,landmarks,world,aspect,raw):
        side=self.owner; other=self._other(side)
        motion=raw.get(side,{}).get(self.source)
        # Keep count source fixed. Technique prefers 3D with separate visibility gate.
        leg=self._leg(landmarks,side,aspect,world,self.TECH_VISIBILITY) if world is not None else None
        free=self._leg(landmarks,other,aspect,world,self.TECH_VISIBILITY) if world is not None else None
        mode="3D" if leg is not None else "2D"
        if mode=="2D":
            leg=self._leg(landmarks,side,aspect,None,self.TECH_VISIBILITY)
            free=self._leg(landmarks,other,aspect,None,self.TECH_VISIBILITY)
        self.samples.append((None if motion is None else motion[0],leg,free,
                             self._cross(landmarks,world,aspect,side),mode))
        if motion is None or motion[1] is None:
            self.rep_missing=True
        else:
            self.minimum=min(self.minimum,motion[0])

    def _check(self,values,good,bad,limit,missing):
        g=self._run([v is not None and good(v) for v in values]); b=self._run([v is not None and bad(v) for v in values])
        valid=sum(v is not None for v in values)
        enough=valid>=self.TECH_RUN and valid>=self.COVERAGE*len(values)
        verdict="correct" if g>=self.TECH_RUN else ("incorrect" if b>=self.TECH_RUN and enough and not missing else "unassessed")
        return {"verdict":verdict,"valid":valid,"frames":len(values),"good_run":g,"bad_run":b,"limit":limit,
                "values": [round(v,3) if isinstance(v,(int,float)) else tuple(round(x,3) for x in v) for v in values if v is not None]}

    def _finish(self,t):
        side=self.owner
        if t-self.started<self.MIN_DURATION or self.minimum>self.MIN_HIP:
            self.discarded+=1
            self._clear_rep();self.stage="ready";self.status="Attempt too small";return
        # Median windows must be contiguous and share coordinate source.
        peak=[i for i,x in enumerate(self.samples) if x[0] is not None and x[0]<=self.minimum+self.PEAK_WINDOW]
        # Retain holes within peak range; no bridging missing measurements.
        ids=range(min(peak),max(peak)+1) if peak else range(0)
        depth=[];extension=[];cross=[]
        for i in ids:
            a=self.samples[i]
            if a[0] is None or a[0]>self.minimum+self.PEAK_WINDOW:
                depth.append(None);extension.append(None);cross.append(None);continue
            depth.append(a[1] if a[0] is not None and a[1] is not None and a[1][1] is not None else None)
            extension.append(a[2][1] if a[0] is not None and a[2] is not None else None)
            cross.append(a[3] if a[0] is not None else None)
        # Prefer one technique coordinate system per rep; don't combine different angles.
        modes=[self.samples[i][4] for i in ids if self.samples[i][1] is not None]
        mode="3D" if "3D" in modes else "2D"
        for j,i in enumerate(ids):
            if self.samples[i][4]!=mode:
                depth[j]=extension[j]=None
        def filt(seq):
            out=[]
            for i,v in enumerate(seq):
                w=seq[max(0,i-1):i+2]
                if len(w)!=3 or any(x is None for x in w):out.append(None)
                elif isinstance(v,tuple):out.append(tuple(median(x[j] for x in w) for j in range(len(v))))
                else:out.append(median(w))
            return out
        depth,extension,cross=map(filt,(depth,extension,cross))
        checks={
            "depth":self._check(depth,lambda v:v[0]<=self.DEPTH_HIP and v[1]<=self.DEPTH_KNEE,
                                lambda v:v[0]>self.DEPTH_HIP or v[1]>self.DEPTH_KNEE,
                                (self.DEPTH_HIP,self.DEPTH_KNEE),self.rep_missing),
            "extension":self._check(extension,lambda v:v>=self.EXTEND_KNEE,lambda v:v<self.EXTEND_KNEE,
                                    self.EXTEND_KNEE,self.rep_missing),
            "cross":self._check(cross,lambda v:v[0]<=self.CROSS_NEAR and v[1]-v[0]>=self.CROSS_MARGIN,
                                lambda v:v[0]>self.CROSS_FAR or (v[0]-v[1]>=self.CROSS_MARGIN and v[1]<=self.CROSS_NEAR),
                                (self.CROSS_NEAR,self.CROSS_FAR,self.CROSS_MARGIN),self.rep_missing)}
        # A shallow knee pull makes elbow-knee proximity ambiguous, not a second error.
        if checks["depth"]["verdict"]!="correct":checks["cross"]["verdict"]="unassessed"
        before=self.errors
        for name,c in checks.items():
            if c["verdict"]=="incorrect":
                self.log_error(self.ERROR_CODES[name],t);self.current_errors.append(self.MESSAGES[name])
            vals=c.pop("values")
            c["range"]=(min(vals),max(vals)) if vals else None
            if name!="cross":c["source"]=mode
        self.counter+=1;self.side_counts[side]+=1
        self.same_side_repeats+=int(self.last_side==side);self.last_side=side
        self._record_rep_quality(before,all(c["verdict"]!="unassessed" for c in checks.values()))
        self.last_rep={"number":self.counter,"side":side,"source":self.source,"duration":t-self.started,
                       "min_hip":self.minimum,"missing":self.rep_missing,"checks":checks,"quality":self.last_rep_quality}
        self._clear_rep();self.stage="ready";self.status="Rep counted - "+self.last_rep_quality

    def tracking_missing(self,t):
        self.current_errors=[];self.details={}
        for h in self.hist.values():
            for q in h.values():q.clear()
        self.pending=dict.fromkeys(self.SIDES,0);self.ready_frames=0
        if self.missing_since is None:self.missing_since=t
        if self.owner is not None:
            self.rep_missing=True;self.samples.append((None,None,None,None,"2D"));self.return_run=0
        if t-self.missing_since>=self.LOSS_GRACE:
            self.discarded+=int(self.owner is not None);self._clear_tracking();self.missing_since=t
        self.status="Pose/legs not reliable - paused";self.last_time=t

    def process(self,landmarks,workout_time,aspect_ratio=1.,world_landmarks=None):
        t=workout_time;self.current_errors=[]
        if self.last_time is not None and t-self.last_time>=self.LOSS_GRACE:
            self.discarded+=int(self.owner is not None);self._clear_tracking()
        self.last_time=t
        if not self._lying(landmarks,aspect_ratio):self.tracking_missing(t);return None
        raw={s:{"2D":self._leg(landmarks,s,aspect_ratio),"3D":self._leg(landmarks,s,aspect_ratio,world_landmarks) if world_landmarks is not None else None} for s in self.SIDES}
        filtered={s:{} for s in self.SIDES}
        for s in self.SIDES:
            for mode,v in raw[s].items():
                q=self.hist[s][mode]
                if v is None or v[1] is None:q.clear();continue
                q.append(v)
                if len(q)==3:filtered[s][mode]=tuple(median(x[j] for x in q) for j in (0,1))
        self.details=raw
        if not any(v is not None for d in raw.values() for v in d.values()):self.tracking_missing(t);return None
        if self.missing_since is not None and t-self.missing_since>=self.LOSS_GRACE:
            self.discarded+=int(self.owner is not None);self._clear_tracking();return None
        self.missing_since=None
        # Prefer world angles where reliable, otherwise use aspect-corrected screen angles.
        best={s:next(((m,filtered[s][m]) for m in ("3D","2D") if m in filtered[s]),None) for s in self.SIDES}
        angle=min((v[1][0] for v in best.values() if v),default=None)
        for s,v in best.items():
            if v and s!=self.owner and v[1][0]>=self.RETURN_HIP:
                self.armed[s]=True
                self.rest[s][v[0]]=v[1][0]
        if self.stage=="waiting":
            self.ready_frames=self.ready_frames+1 if any(self.armed.values()) else 0
            if self.ready_frames<3:return angle
            self.stage="ready";self.status="Ready - alternate knees"
        if self.owner is not None:
            self._sample(landmarks,world_landmarks,aspect_ratio,raw)
            v=filtered[self.owner].get(self.source)
            if v is None:
                self.return_run=0
                if raw[self.owner].get(self.source) is None or raw[self.owner][self.source][1] is None:
                    if self.owner_missing is None:self.owner_missing=t
                    elif t-self.owner_missing>=self.LOSS_GRACE:
                        self.discarded+=1;self._clear_tracking()
                return angle
            self.owner_missing=None
            release=v[0]>=self.RETURN_HIP or (v[0]>=120 and v[0]-self.minimum>=self.RETURN_DELTA)
            self.return_run=self.return_run+1 if release else 0
            if self.return_run>=self.CONFIRM:
                s=self.owner;mode=self.source;released=v[0];self._finish(t)
                self.armed[s]=True;self.rest[s]={mode:released}
                # Start opposite side on the next frames, without double-counting this one.
            else:
                self.status="Active - "+self.owner;return angle
        candidates=[]
        for s,v in best.items():
            eligible=bool(v and self.armed[s] and v[1][0]<=self.START_HIP and v[1][1]<=self.START_KNEE
                          and v[1][0]<=self.rest[s].get(v[0],150.)-18.)
            self.pending[s]=self.pending[s]+1 if eligible else 0
            if self.pending[s]>=self.CONFIRM:candidates.append((v[1][0],s,v[0]))
        if candidates:
            candidates.sort()
            if len(candidates)>1 and candidates[1][0]-candidates[0][0]<12:
                self.status="Alternate one knee at a time";return angle
            _,s,mode=candidates[0];self._clear_rep();self.owner=s;self.source=mode;self.started=t
            self.armed[s]=False;self.pending=dict.fromkeys(self.SIDES,0);self.stage="active";self.status="Active - "+s
            self._sample(landmarks,world_landmarks,aspect_ratio,raw)
        elif not self.current_errors:self.status="Ready - alternate knees"
        return angle
