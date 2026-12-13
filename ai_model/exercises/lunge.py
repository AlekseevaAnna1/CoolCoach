import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class Lunge(BaseExercise):
    """Выпады сбоку: передняя нога определяется по направлению стоп.

    Подсчет, глубина передней ноги, наклон корпуса и сгибание заднего колена.
    Заднее колено оценивается только в окрестности нижней точки.
    """
    START_ANGLE = 150
    DEPTH_ANGLE = 112
    FINISH_ANGLE = 160
    MIN_VISIBILITY = 0.45
    STANDING_FRAMES = 3
    CONFIRM_FRAMES = 2
    MAX_GAP = 1.5
    LOSS_GRACE = 0.65
    MIN_MOVEMENT_TIME = 0.35
    # Защита только от коротких дублей на той же ноге после выпада.
    DUPLICATE_START_WINDOW = 1.2
    DUPLICATE_MAX_DURATION = 0.45
    DUPLICATE_FRONT_MIN = 120.0
    DUPLICATE_BACK_MIN = 150.0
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
        self.last_rep_finished = None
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

    def _is_short_duplicate(self, workout_time):
        # Не блокируем смену ног и не требуем паузы после каждого выпада.
        # Отбрасываем лишь короткое повторное движение на той же ноге,
        # если передняя нога почти прямая и задняя также не сгибается.
        if (self.last_rep_finished is None or self.side != self.last_rep_side
                or not 0 <= self.rep_started - self.last_rep_finished <= self.DUPLICATE_START_WINDOW
                or workout_time - self.rep_started > self.DUPLICATE_MAX_DURATION
                or self.min_angle < self.DUPLICATE_FRONT_MIN):
            return False
        bottom = self.min_angle + self.BOTTOM_WINDOW
        back = [row[1] for row in self._diagnostics
                if row[0] is not None and row[0] <= bottom and row[1] is not None]
        # При нехватке данных не отменяем настоящее повторение наугад.
        return len(back) >= 3 and median(back) >= self.DUPLICATE_BACK_MIN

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
                print("[Выпады] Исходное положение подтверждено")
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
            duration = workout_time - self.rep_started
            duplicate = self._is_short_duplicate(workout_time)
            if duplicate:
                print(f"[Выпады] Возможный дубль отброшен: {self.side}, "
                      f"{duration:.2f} с, угол {self.min_angle:.1f}°")
                self.status = "Duplicate movement ignored"
            elif duration >= self.MIN_MOVEMENT_TIME:
                before = self.errors
                self.counter += 1
                self.last_rep_finished = workout_time
                print(f"[Выпады] Длительность повторения: {duration:.2f} с")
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
            self.angle_history.clear()
            self._diagnostics = []
        return angle
