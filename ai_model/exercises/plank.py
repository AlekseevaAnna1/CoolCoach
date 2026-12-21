import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class Plank(BaseExercise):
    """Планка на предплечьях, вид сбоку. Одна полная секунда удержания = одно повторение."""
    MIN_VISIBILITY = 0.45
    HIP_SAG_LIMIT = 12.0
    SAG_LOW_HIP_MIN = 8.0
    SAG_FLOOR_LIMIT = 5.0
    SAG_REL_HIP_MIN = 6.0
    SAG_REL_DROP_MIN = 4.0
    SAG_REL_FRACTION = 0.40
    HIP_HIGH_LIMIT = -10.0
    HEAD_ALIGN_LIMIT = 160.0  # Экспериментальный порог для бокового ракурса.
    SECOND_ERROR_MIN = 0.50
    SECOND_GOOD_MIN = 0.50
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
        self._known_states = set()
        self.events = []
        # Секундный блок строится из накопленного времени удержания,
        # а не из общего времени тренировки. Паузы в него не входят.
        self.last_states = None
        self._second_elapsed = 0.0
        self._second_errors = {}
        self._second_good_time = 0.0
        self._second_head_min = None
        self._second_head_down_time = 0.0
        self._second_head_visible_time = 0.0
        self._second_head_candidate_time = 0.0
        self._last_head_signal = (None, None)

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
        self._known_states.clear()
        self.hip_offset = self.head_align = self.body_angle = None
        self.last_quality = None
        self.last_states = None
        self._last_head_signal = (None, None)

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
        # Подтверждаем состояние, но ошибки записываем только за полные секунды.
        if violation is None:
            self.pending.pop(code, None)
            self._known_states.discard(code)
            return None
        if violation == self.active[code]:
            self.pending.pop(code, None)
            self._known_states.add(code)
            return violation
        # При смене состояния сохраняем предыдущую подтвержденную оценку.
        # После пропуска данных не переносим старую оценку без подтверждения.
        old = self.pending.get(code)
        if old is None or old[0] != violation:
            self.pending[code] = (violation, now, 1)
            return self.active[code] if code in self._known_states else None
        target, since, frames = old
        frames += 1
        self.pending[code] = (target, since, frames)
        if frames >= 3 and now - since >= self.CONFIRM_SEC - 1e-9:
            self.active[code] = target
            self.pending.pop(code, None)
            self._known_states.add(code)
            return target
        return self.active[code] if code in self._known_states else None

    def _accumulate_second(self, start, dt, states, head_signal):
        """Один блок = одна полная секунда подтвержденного удержания.

        Для каждого типа ошибки суммируем интервалы предыдущего подтвержденного
        состояния, если текущая проверка тоже достоверна. Порог — 0.5 секунды.
        Если нет засчитанной ошибки, правильной считается секунда с
        >= 0.5 с полностью проверенной правильной техники; иначе N/A.
        Дробный остаток переносится между подходами без учета отдыха.
        """
        eps = 1e-9
        confirmed = [code for code in self.LABELS
                     if self.last_states.get(code) is True and states.get(code) is not None]
        all_good = all(self.last_states.get(code) is False and states.get(code) is not None
                       for code in self.LABELS)
        while dt > eps:
            part = min(dt, 1.0 - self._second_elapsed)
            if part > eps:
                for code in confirmed:
                    first, duration = self._second_errors.get(code, (start, 0.0))
                    self._second_errors[code] = (first, duration + part)
                if all_good:
                    self._second_good_time += part
                # Диагностика до временного подтверждения, отдельно от ошибок.
                if self._last_head_signal[0] is not None and head_signal[0] is not None:
                    self._second_head_visible_time += part
                    if self._last_head_signal[0] and head_signal[0]:
                        self._second_head_down_time += part
                    if self._last_head_signal[1] and head_signal[1]:
                        self._second_head_candidate_time += part
                if self.head_align is not None:
                    self._second_head_min = (self.head_align if self._second_head_min is None
                                             else min(self._second_head_min, self.head_align))
            self._second_elapsed += part
            start += part
            dt -= part
            if self._second_elapsed >= 1.0 - eps:
                errors_before = self.errors
                self.counter += 1
                counted = []
                for code, (first_time, duration) in self._second_errors.items():
                    if duration >= self.SECOND_ERROR_MIN - eps:
                        self.log_error(code, first_time)
                        self.events.append(code)
                        counted.append(code)
                checks_complete = self._second_good_time >= self.SECOND_GOOD_MIN - eps
                self._record_rep_quality(errors_before, checks_complete=checks_complete)
                result = ("bad" if counted else "good" if checks_complete else "unassessed")
                head = ("N/A" if self._second_head_min is None
                        else f"{self._second_head_min:.1f}°")
                times = ", ".join(f"{code}={duration:.2f} с"
                                  for code, (_, duration) in self._second_errors.items()) or "нет"
                print(f"[Планка, секунда {self.counter}] {result} | "
                      f"Head min={head} | Head direction down={self._second_head_down_time:.2f} с "
                      f"| Head candidate={self._second_head_candidate_time:.2f} с "
                      f"| Head visible={self._second_head_visible_time:.2f} с | Good={self._second_good_time:.2f} с | нарушения: {times}")
                self._second_elapsed = 0.0
                self._second_errors.clear()
                self._second_good_time = 0.0
                self._second_head_min = None
                self._second_head_down_time = 0.0
                self._second_head_visible_time = 0.0
                self._second_head_candidate_time = 0.0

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
        head_direction_down = (sum(v[1] for v in self.head_history) >= 2) if head_ready else None
        head_candidate = (self.head_align < self.HEAD_ALIGN_LIMIT and head_direction_down) if head_ready else None
        head_signal = (head_direction_down, head_candidate)
        tests = {
            "plank_hips_sagging": self._check_sag(workout_time),
            "plank_hips_too_high": self.hip_offset < self.HIP_HIGH_LIMIT if hip_ready else None,
            "head_down": head_candidate,
        }
        states = {code: self._check(code, violation, workout_time) for code, violation in tests.items()}
        self.current_errors = [self.LABELS[c] for c, state in states.items() if state is True]
        quality = "bad" if any(v is True for v in states.values()) else (
            "good" if all(v is False for v in states.values()) else "unassessed")
        # Интервал учитывается только между двумя подтвержденными кадрами позы.
        # Интервал относится к предыдущему подтвержденному состоянию,
        # если текущий кадр также содержит достоверную оценку этой проверки.
        if self.stage == "holding" and self.last_time is not None and self.last_quality is not None:
            dt = workout_time - self.last_time
            if 0 <= dt <= self.MAX_GAP:
                if self.last_states is not None:
                    same_error = any(self.last_states.get(c) is True and states.get(c) is not None
                                     for c in self.LABELS)
                    both_good = all(self.last_states.get(c) is False and states.get(c) is not None
                                    for c in self.LABELS)
                    bucket = "bad" if same_error else "good" if both_good else "unassessed"
                else:
                    bucket = "unassessed"
                self.hold_seconds += dt
                self.current_hold += dt
                self.longest_hold = max(self.longest_hold, self.current_hold)
                name = {"good": "good_seconds", "bad": "bad_seconds", "unassessed": "unassessed_seconds"}[bucket]
                setattr(self, name, getattr(self, name) + dt)
                if self.last_states is not None:
                    self._accumulate_second(self.last_time, dt, states, head_signal)
        self.stage = "holding"
        self.last_time, self.last_quality = workout_time, quality
        self.last_states = states.copy()
        self._last_head_signal = head_signal
        self.status = {"good": "Hold - technique OK", "bad": "Correct position",
                       "unassessed": "Hold - checking technique"}[quality]
        return angle
