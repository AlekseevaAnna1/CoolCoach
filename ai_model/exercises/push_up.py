import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class PushUp(BaseExercise):
    """Отжимания сбоку: classic (с носков) или knees (с колен)."""
    START_ANGLE = 150
    DEPTH_ANGLE = 100
    FINISH_ANGLE = 160
    MIN_VISIBILITY = 0.45
    STANDING_FRAMES = 3  # минимум кадров для калибровки
    READY_HOLD_TIME = 0.4  # непрерывное удержание исходной позы, с
    CONFIRM_FRAMES = 2
    MAX_GAP = 1.5
    LOSS_GRACE = 0.65
    MIN_MOVEMENT_TIME = 0.25
    MAX_MOVEMENT_TIME = 6.0
    MIN_VALID_ELBOW_ANGLE = 45.0  # экспериментально, только с колен
    SIDE_SWITCH_MARGIN = 0.15  # экспериментальный запас видимости
    SIDE_SWITCH_FRAMES = 3
    # Предварительные пороги, требуют проверки на реальных видео обоих режимов.
    HIP_HIGH_LIMIT = -10.0
    HIP_SAG_LIMIT = 8.0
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
        self.DEPTH_ANGLE = 130 if mode == "knees" else 100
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
        self.ready_since = None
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
        self.ready_since = None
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

    def _ready_pose(self, landmarks, aspect_ratio, require_hip=True):
        # Калибровка и проверка опоры в конце отжимания с колен.
        # Не используем пороги ошибок таза для определения повторения.
        left = self.side == "left"
        sh_i, wrist_i, hip_i = (11, 15, 23) if left else (12, 16, 24)
        if self.mode == "knees":
            support_i = 25 if left else 26
        else:
            support_i = 27 if left else 28

        def point(i):
            p = landmarks[i]
            if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                    and 0 <= p.x <= 1 and 0 <= p.y <= 1
                    and (getattr(p, "visibility", 0) or 0) >= self.MIN_VISIBILITY):
                return None
            return (p.x * aspect_ratio, p.y)

        sh, wrist, hip, support = map(point, (sh_i, wrist_i, hip_i, support_i))
        if any(p is None for p in (sh, wrist, support)):
            return False
        dx, dy = support[0] - sh[0], support[1] - sh[1]
        length = math.hypot(dx, dy)
        if length < 0.06 or abs(dx) < 0.5 * length:
            return False
        # Кисть ниже плеча, недалеко по горизонтали; опорные точки
        # (кисть и колено/лодыжка) приблизительно на одном уровне.
        if (wrist[1] - sh[1] < 0.12 * length
                or abs(wrist[0] - sh[0]) > 0.55 * length
                or abs(wrist[1] - support[1]) > 0.35 * length):
            return False
        if not require_hip:
            # При завершении проверяем только опору, не положение таза.
            return True
        if hip is None:
            return False
        # Таз должен находиться между плечом и опорным суставом
        # по проекции, без проверки порогов ошибок техники.
        t = ((hip[0] - sh[0]) * dx + (hip[1] - sh[1]) * dy) / (length * length)
        return 0.05 <= t <= 0.95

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
            self.status = "Hold push-up starting position"
            if (self.raw_angle >= self.FINISH_ANGLE
                    and angle >= self.FINISH_ANGLE
                    and self._ready_pose(landmarks, aspect_ratio)):
                if self.ready_since is None:
                    self.ready_since = workout_time
                self.standing_frames += 1
            else:
                self.standing_frames = 0
                self.ready_since = None
            if (self.ready_since is not None
                    and self.standing_frames >= self.STANDING_FRAMES
                    and workout_time - self.ready_since >= self.READY_HOLD_TIME):
                self.stage = "up"
                self.status = "Ready - push up"
                print("[Отжимания] Исходное положение подтверждено")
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
            duration = workout_time - self.rep_started

            # Сбрасываем затянувшееся движение до подсчета повторения.
            if duration > self.MAX_MOVEMENT_TIME:
                print(f"[Отжимания] Сброс по времени: {duration:.2f} с")
                self.tracking_lost()
                self.status = "Rep timed out - straighten arms"
                return angle

            # Экспериментальная защита от ложных повторений при выходе
            # из положения отжиманий с колен (например, лежа на полу).
            # Проверяем и медианный, и исходный угол.
            if (self.mode == "knees"
                    and angle < self.MIN_VALID_ELBOW_ANGLE
                    and self.raw_angle < self.MIN_VALID_ELBOW_ANGLE):
                print(f"[Отжимания] Сброс по углу: {angle:.1f}°")
                self.tracking_lost()
                self.status = "Invalid position - straighten arms"
                return angle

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
            finish_target = None
            if angle >= self.FINISH_ANGLE and self.raw_angle >= self.FINISH_ANGLE:
                # При вставании руки тоже могут выпрямиться. Для режима с
                # колен дополнительно подтверждаем, что опора сохранилась.
                finish_target = "up"
                if (self.mode == "knees" and not self._ready_pose(
                        landmarks, aspect_ratio, require_hip=False)):
                    finish_target = "invalid_finish"
            if self._confirmed(finish_target):
                if finish_target == "invalid_finish":
                    print("[Отжимания] Сброс: выход из положения для отжиманий")
                    self.tracking_lost()
                    self.status = "Invalid finish - return to push-up position"
                    return angle
                if duration >= self.MIN_MOVEMENT_TIME:
                    # Завершенное движение, прошедшее защитные проверки,
                    # считается повторением; ошибки учитываются отдельно.
                    self.counter += 1
                    print(f"[Отжимания] Длительность повторения: {duration:.2f} с")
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
        # Сначала проверяем и считаем движение. Оценка корпуса выполняется
        # отдельно и записывает ошибки только для засчитанного повторения.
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
