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
        
    def reset(self):
        self.counter = 0
        self.stage = "up"
        self.errors = 0
        self.current_errors = []
        self.error_stats = {}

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
    MIN_FILTERED = 3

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
            if len(vals) < self.MIN_FILTERED:
                continue
            value = aggregate(vals)
            if violates(value):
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
    def __init__(self):
        super().__init__()
        self.wrong_depth_start_time = None
        self.low_angle_reached = False
        self.error_just_counted = False

    def process(self, landmarks, workout_time):
        r_sh, r_el, r_wr = [landmarks[12].x, landmarks[12].y], [landmarks[14].x, landmarks[14].y], [landmarks[16].x, landmarks[16].y]
        l_sh, l_el, l_wr = [landmarks[11].x, landmarks[11].y], [landmarks[13].x, landmarks[13].y], [landmarks[15].x, landmarks[15].y]
        r_hip, l_hip = [landmarks[24].x, landmarks[24].y], [landmarks[23].x, landmarks[23].y]
        nose = [landmarks[0].x, landmarks[0].y]

        angle_r = calculate_angle(r_sh, r_el, r_wr)
        angle_l = calculate_angle(l_sh, l_el, l_wr)
        avg_angle = (angle_r + angle_l) / 2
        back_angle = calculate_angle(r_sh, r_hip, [landmarks[26].x, landmarks[26].y])

        self.current_errors = []
        current_time = time.time()

        if avg_angle < 150 and self.stage == "up":
            self.stage = "going_down"
            self.wrong_depth_start_time = None
            self.low_angle_reached = False
            self.error_just_counted = False

        if avg_angle < 95:
            self.low_angle_reached = True

        if avg_angle > 160 and self.stage in ["down", "going_down"]:
            self.stage = "up"
            self.counter += 1
            if not self.low_angle_reached:
                self.current_errors.append("Опуститесь ниже")
                if not self.error_just_counted:
                    self.log_error("pushup_not_deep_enough", workout_time)
                    self.error_just_counted = True
            self.wrong_depth_start_time = None

        error_happened = False
        if self.stage in ["going_down", "down"]:
            if back_angle > 190 or back_angle < 160:
                 self.current_errors.append("Держите тело прямым")
                 if not self.error_just_counted:
                     self.log_error("body_not_straight", workout_time)
                     self.error_just_counted = True
                     error_happened = True
            if nose[1] > r_sh[1] + 0.05:
                self.current_errors.append("Поднимите голову")
                if not self.error_just_counted:
                    self.log_error("head_down", workout_time)
                    self.error_just_counted = True
                    error_happened = True

        if 95 < avg_angle < 130 and self.stage in ["going_down", "down"]:
            if self.wrong_depth_start_time is None:
                self.wrong_depth_start_time = current_time
            elif current_time - self.wrong_depth_start_time > 1.5:
                if "Опуститесь ниже" not in self.current_errors:
                    self.current_errors.append("Опуститесь ниже")
                    if not self.error_just_counted:
                        self.log_error("pushup_stuck_high", workout_time)
                        self.error_just_counted = True
                        error_happened = True
        else:
            self.wrong_depth_start_time = None

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return avg_angle

class Lunge(BaseExercise):
    def __init__(self):
        super().__init__()
        self.has_started_movement = False
        self.reached_bottom = False
        self.attempted = False
        self.went_up = False # Флаг, что человек начал подниматься

    def process(self, landmarks, workout_time):
        r_hip, r_knee, r_ankle = [landmarks[24].x, landmarks[24].y], [landmarks[26].x, landmarks[26].y], [landmarks[28].x, landmarks[28].y]
        l_hip, l_knee, l_ankle = [landmarks[23].x, landmarks[23].y], [landmarks[25].x, landmarks[25].y], [landmarks[27].x, landmarks[27].y]
        r_sh = [landmarks[12].x, landmarks[12].y]
        l_sh = [landmarks[11].x, landmarks[11].y]

        angle_r = calculate_angle(r_hip, r_knee, r_ankle)
        angle_l = calculate_angle(l_hip, l_knee, l_ankle)
        
        # Угол передней (сильно согнутой) ноги
        front_leg_angle = min(angle_r, angle_l)
        # Угол задней (менее согнутой) ноги
        back_leg_angle = max(angle_r, angle_l)
        
        # Угол наклона корпуса
        torso_angle = max(calculate_angle(r_sh, r_hip, r_knee), calculate_angle(l_sh, l_hip, l_knee))

        self.current_errors = []
        error_happened = False

        # 1. Начало движения (человек пошел вниз)
        if front_leg_angle < 155 and self.stage == "up":
            self.stage = "going_down"
            self.has_started_movement = True
            self.reached_bottom = False
            self.attempted = False
            self.went_up = False
            self.error_just_counted = False

        # 2. Запоминаем, что была попытка присесть
        if front_leg_angle < 135 and self.has_started_movement:
            self.attempted = True

        # 3. Достигли нужной глубины
        if front_leg_angle < 110:
            self.reached_bottom = True

        # 4. Человек начал подниматься (угол увеличился)
        if self.has_started_movement and front_leg_angle > 140:
            self.went_up = True

        # 5. Полное выпрямление (возврат в исходное)
        if front_leg_angle > 165 and self.stage == "going_down":
            self.stage = "up"
            
            if self.reached_bottom:
                self.counter += 1 # Засчитываем повторение
            self.has_started_movement = False
            self.reached_bottom = False
            self.attempted = False
            self.went_up = False

        # --- ОШИБКИ ---
        if self.has_started_movement:
            # Ошибка: Недостаточная глубина (срабатывает, когда пошел наверх, но глубоко не сел)
            if self.went_up and not self.reached_bottom and self.attempted:
                self.current_errors.append("Согните колено глубже")
                error_happened = True
                if not self.error_just_counted:
                    self.log_error("lunge_not_deep_enough", workout_time)
                    self.error_just_counted = True
                    
            # Проверка спины
            if torso_angle < 115:
                self.current_errors.append("Выпрямите спину")
                error_happened = True
                if not self.error_just_counted:
                    self.log_error("torso_not_straight", workout_time)
                    self.error_just_counted = True

            # Проверка задней ноги (должна сгибаться)
            if self.reached_bottom:
                if back_leg_angle > 150: 
                    self.current_errors.append("Опустите заднее колено")
                    error_happened = True
                    if not self.error_just_counted:
                        self.log_error("back_knee_not_bent", workout_time)
                        self.error_just_counted = True

        if not self.current_errors and not error_happened:
            self.error_just_counted = False

        return front_leg_angle
    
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
