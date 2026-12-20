import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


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
    POSTURE_VERSION = "revlunge-posture-v4"
    ATTEMPT_ANGLE = 155.0
    MIN_HIP_DROP = .045
    MAX_REAR_LIFT = .12
    MAX_PROFILE_WIDTH = .42
    # Минимальное наблюдаемое сгибание после восстановления видимости.
    ENTRY_RECOVERY_DROP = 10.0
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
        self.base_hip_y = None
        self.base_floor_y = None
        self.attempt_confirmed = False
        self.attempt_frames = 0
        self.back_side = None
        self.facing = None
        self.direction_history = deque(maxlen=5)
        self.full_missing_since = None
        self.rep_has_gap = False
        self.step_has_gap = False
        self.step_recovery_angle = None
        self.step_gap_during_bend = False
        self.rep_entry_gap = False
        self.rep_entry_angle = None
        self.last_depth_verdict = None

    def tracking_missing(self, workout_time, reason="Pose missing", partial=False):
        if self.stage in ("going_down", "down"):
            self._diagnostics.append((None, None, None))
            self.rep_has_gap = True
        elif self.stage == "up":
            # Перекрытие ног в стойке/начале шага не равно потере нижней точки.
            # Но если переднее колено уже сгибалось, сохраняем неопределенность.
            if self.angle_history and min(self.angle_history) < self.START_ANGLE:
                self.step_gap_during_bend = True
            if self.step_recovery_angle is not None and self.step_recovery_angle < self.START_ANGLE:
                self.step_gap_during_bend = True
            self.step_has_gap = True
            self.step_recovery_angle = None
        self.current_errors = []
        self.attempt_frames = 0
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

        # Reject a clearly frontal pose even if the old foot direction survives.
        shoulders = [point(i) for i in (11, 12)]
        hips = [point(i) for i in (23, 24)]
        if all(v is not None for v in shoulders + hips):
            torso = sum(math.dist(a,b) for a,b in zip(shoulders, hips))/2
            if torso > .03 and max(abs(shoulders[0][0]-shoulders[1][0]),
                                   abs(hips[0][0]-hips[1][0])) > self.MAX_PROFILE_WIDTH * torso:
                self.tracking_lost()
                self.status = 'Turn sideways to camera'
                return None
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
            legs[side] = (angle, ankle, thigh+shin, lean, hip, heel, toe)
        if len(legs) != 2:
            self.tracking_missing(workout_time, "Both legs must be visible", partial=bool(legs))
            return None
        self.last_time = workout_time
        self.invalid_since = self.full_missing_since = None
        feet = {s: v[1][0] for s, v in legs.items()}
        scale = max(v[2] for v in legs.values())
        hip_y = sum(v[4][1] for v in legs.values()) / 2
        floor_y = max(v[1][1] for v in legs.values())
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
                self.base_hip_y = hip_y
                self.base_floor_y = floor_y
                self.status = 'Ready - step backward'
            return None
        if self.stage == 'up':
            self.status = 'Ready - step backward'
            if together and straight:
                self.base_feet = feet.copy()
                self.base_hip_y = hip_y
                self.base_floor_y = floor_y
                self.step_has_gap = False
                self.step_recovery_angle = None
                self.step_gap_during_bend = False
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
            if self.step_has_gap and self.step_recovery_angle is None:
                self.step_recovery_angle = self.raw_angle
            self.angle_history.append(self.raw_angle)
            angle = median(self.angle_history)
            if not self._confirmed('going_down' if min(angle, legs[back][0]) < self.START_ANGLE else None):
                return angle
            self.stage = 'going_down'
            self._confirmed(None)
            self.attempt_confirmed = False
            self.attempt_frames = 0
            self.rep_started = workout_time
            # Отдельно учитываем пропуски до старта и внутри самого повтора.
            self.rep_entry_gap = self.step_has_gap
            self.rep_entry_angle = (self.step_recovery_angle
                                    if not self.step_gap_during_bend else None)
            self.rep_has_gap = False
            self.min_angle = angle
            self.raw_min_angle = self.raw_angle
            self._diagnostics = []
        else:
            self.raw_angle = legs[self.side][0]
            self.angle_history.append(self.raw_angle)
            angle = median(self.angle_history)
        rear = legs[self.back_side]
        rear_floor = max([rear[1][1]] + [v[1] for v in rear[5:7] if v is not None])
        plausible = (self.base_hip_y is not None and self.base_floor_y is not None
                     and angle <= self.ATTEMPT_ANGLE and self.raw_angle <= self.ATTEMPT_ANGLE
                     and hip_y - self.base_hip_y >= self.MIN_HIP_DROP * scale
                     and rear_floor >= self.base_floor_y - self.MAX_REAR_LIFT * scale)
        self.attempt_frames = self.attempt_frames + 1 if plausible else 0
        if self.attempt_frames >= self.CONFIRM_FRAMES:
            self.attempt_confirmed = True
        self.min_angle = min(self.min_angle, angle)
        self.raw_min_angle = min(self.raw_min_angle, self.raw_angle)
        self._diagnostics.append((angle, legs[self.back_side][0], legs[self.side][3]))
        if angle <= self.DEPTH_ANGLE:
            self.stage = 'down'
        self.status = 'Depth OK - bring feet together' if self.stage == 'down' else 'Lowering - target 110 deg'
        if self._confirmed('up' if together and straight and angle >= self.FINISH_ANGLE else None):
            if self.attempt_confirmed and workout_time - self.rep_started >= self.MIN_MOVEMENT_TIME:
                before = self.errors
                self.counter += 1
                self.side_counts[self.back_side] += 1
                self.last_rep_side = self.back_side
                self.last_rep_front = self.side
                self.last_rep_min, self.last_rep_raw_min = self.min_angle, self.raw_min_angle
                # Если после перекрытия ног снова видна почти прямая передняя
                # нога и затем наблюдалось ее сгибание, начало считается
                # восстановленным. Пропуск уже внутри повтора не игнорируем.
                entry_complete = (not self.rep_entry_gap or
                                  (self.rep_entry_angle is not None and
                                   self.rep_entry_angle >= self.START_ANGLE and
                                   self.rep_entry_angle - self.min_angle >= self.ENTRY_RECOVERY_DROP))
                unresolved_gap = self.rep_has_gap or not entry_complete
                if self.stage == 'down':
                    self.correct_counter += 1
                    self.last_depth_verdict = 'ok'
                    self.status = 'Rep counted - depth OK'
                elif unresolved_gap:
                    self.last_depth_verdict = 'unassessed'
                    self.status = 'Rep counted - depth unassessed (tracking gap)'
                else:
                    self.last_depth_verdict = 'error'
                    self.log_error('revlunge_not_deep_enough', workout_time)
                    self.current_errors.append('Too shallow')
                    self.status = 'Rep counted - too shallow'
                posture_complete = self._evaluate_posture(workout_time)
                depth_complete = self.last_depth_verdict != 'unassessed'
                self._record_rep_quality(before, checks_complete=(depth_complete and posture_complete and not unresolved_gap))
                print(f"[Обратные выпады, повторение {self.counter}] "
                      f"Depth={self.last_depth_verdict}; "
                      f"entry_gap={self.rep_entry_gap}; "
                      f"entry_angle={self.rep_entry_angle if self.rep_entry_angle is not None else 'N/A'}; "
                      f"entry_complete={entry_complete}; movement_gap={self.rep_has_gap}")
                if self.last_rep_quality == 'incorrect':
                    self.status = 'Rep counted - ' + ', '.join(self.current_errors)
                elif self.last_rep_quality == 'correct':
                    self.status = 'Rep counted - correct technique'
                else:
                    self.status = 'Rep counted - insufficient data'
            if not self.attempt_confirmed:
                self.status = 'Movement ignored - no confirmed reverse lunge'
            self.stage = 'up'
            self._confirmed(None)
            self.rep_started = None
            self._diagnostics = []
            self.base_feet = feet.copy()
            self.base_hip_y = hip_y
            self.base_floor_y = floor_y
            self.step_has_gap = False
            self.step_recovery_angle = None
            self.step_gap_during_bend = False
            self.rep_entry_gap = False
            self.rep_entry_angle = None
            self.side = self.back_side = None
            self.angle_history.clear()
        return angle
