import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class SidePlank(BaseExercise):
    """Боковая планка на предплечье, камера перед грудью. Время по опорным сторонам, ошибки по полным секундам удержания."""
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
    SECOND_ERROR_MIN = 0.50
    SECOND_GOOD_MIN = 0.50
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
        self._known_states = set()
        self.events = []
        # Секундные блоки строим по общему времени удержания, без отдыха.
        self.last_states = None
        self._second_elapsed = 0.0
        self._second_errors = {}
        self._second_good_time = 0.0
        self._second_side_time = {"left": 0.0, "right": 0.0}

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
        self._known_states.clear()
        self.hip_offset = self.head_align = self.body_angle = None
        self.last_quality = None
        self.last_states = None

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
        # Подтверждаем состояние; запись ошибок выполняется только в конце секунды.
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

    def _accumulate_second(self, start, dt, states, side):
        """Полная секунда удержания = одно условное повторение.

        Как в Plank: используем предыдущее подтвержденное состояние,
        если текущая проверка тоже достоверна;
        каждый тип ошибки учитывается один раз при >= 0.5 с нарушения.
        При отсутствии ошибки нужно >= 0.5 с полностью правильной техники,
        иначе секунда считается непроверенной. Остатки времени удержания
        суммируются между подходами и сторонами; паузы не учитываются.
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
                self._second_side_time[side] += part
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
                result = "bad" if counted else "good" if checks_complete else "unassessed"
                sides = ", ".join(f"{key}={value:.2f} с"
                                  for key, value in self._second_side_time.items() if value > eps)
                times = ", ".join(f"{code}={duration:.2f} с"
                                  for code, (_, duration) in self._second_errors.items()) or "нет"
                print(f"[Боковая планка, секунда {self.counter}] {result} | "
                      f"{sides} | Good={self._second_good_time:.2f} с | нарушения: {times}")
                self._second_elapsed = 0.0
                self._second_errors.clear()
                self._second_good_time = 0.0
                self._second_side_time = {"left": 0.0, "right": 0.0}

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
                self.side_seconds[side] += dt
                self.current_hold += dt
                self.longest_hold = max(self.longest_hold, self.current_hold)
                name = {"good": "good_seconds", "bad": "bad_seconds", "unassessed": "unassessed_seconds"}[bucket]
                setattr(self, name, getattr(self, name) + dt)
                if self.last_states is not None:
                    self._accumulate_second(self.last_time, dt, states, side)
        self.stage = "holding"
        self.last_time, self.last_quality = workout_time, quality
        self.last_states = states.copy()
        self.status = {"good": "Hold - technique OK", "bad": "Correct position",
                       "unassessed": "Hold - checking technique"}[quality]
        return angle
