import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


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
        self.tech_reference_frames = {side: deque(maxlen=30) for side in self.SIDES}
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
        self.tech_sources = {}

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
        for rows in self.tech_reference_frames.values():
            rows.clear()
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

    def _side_score(self, side, candidate, landmarks, points):
        indices = self.SIDES[side]
        # The points must all belong to the same anatomical side.
        return min(float(landmarks[indices[i]].visibility) for i in points)

    def _calibration_score(self, side, options, landmarks):
        c = options[side]
        # Prefer a complete visible leg, then head, then torso confidence.
        return (c[6] is not None and c[7] is not None,
                c[4] is not None,
                self._side_score(side, c, landmarks, (1, 2)),
                sum(p is not None for p in (c[4], c[6], c[7])))

    def _remember_bottom(self, options, now):
        # Store independent references. Never compare a left ankle to a right ankle.
        for side, rows in self.tech_reference_frames.items():
            c = options.get(side)
            if c is not None and abs(c[1] - self.baseline) <= self.RETURN_DELTA:
                _, _, _, hip, _, length, _, ankle = c
                rows.append((now, hip, ankle, length, self._head_alignment(c)))
            else:
                rows.append((now, None, None, None, None))
            while rows and now - rows[0][0] > 0.5:
                rows.popleft()

    def _build_reference(self, rows):
        status = "not enough stable bottom frames"
        if len(rows) < 5 or rows[-1][0] - rows[0][0] < 0.12:
            return {}, status
        lengths = [r[3] for r in rows if r[3] is not None]
        if len(lengths) < 5 or len(lengths) / len(rows) < 0.6:
            return {}, status
        scale = median(lengths)
        if scale < 0.04:
            return {}, status
        def stable_point(points):
            if len(points) < 5 or len(points) / len(rows) < 0.6:
                return None
            mid = tuple(median(p[i] for p in points) for i in (0, 1))
            return mid if max(math.dist(p, mid) for p in points) <= 0.12 * scale else None
        hip = stable_point([r[1] for r in rows if r[1] is not None])
        ankle = stable_point([r[2] for r in rows if r[2] is not None])
        heads = [r[4] for r in rows if r[4] is not None]
        head0 = None
        status = "head visibility insufficient"
        if len(heads) >= 5 and len(heads) / len(rows) >= 0.6:
            center = median(heads)
            inliers = [v for v in heads if abs(v - center) <= 10.0]
            status = "head reference unstable"
            if len(inliers) >= 5 and len(inliers) / len(rows) >= 0.6:
                head0 = median(inliers)
                status = "OK"
        return {"scale": scale, "hip": hip, "ankle": ankle, "head": head0}, status

    def _freeze_reference(self, now):
        self.tech_reference = {}
        statuses = {}
        for side, samples in self.tech_reference_frames.items():
            rows = [r for r in samples if now - r[0] <= 0.8]
            ref, statuses[side] = self._build_reference(rows)
            self.tech_reference[side] = ref
            samples.clear()
        self.head_reference_status = ("OK" if "OK" in statuses.values()
                                      else statuses.get(self.side, "not enough stable bottom frames"))

    def _choose_source(self, key, candidates, names, runs):
        """Keep one reliable source until unavailable; reset filter on a switch."""
        old = self.tech_sources.get(key)
        side = old if old in candidates else max(candidates, key=candidates.get, default=None)
        if side != old:
            for name in names:
                self.check_history[name].clear()
            for run in runs:
                self.check_run[run] = None
            self.tech_sources[key] = side
        return side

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

    def _sample_checks(self, candidate, now, landmarks, aspect_ratio, options):
        vals = self._hand_distances(landmarks, aspect_ratio, candidate[5])
        # Use only same-side references; independent sources for hip, foot and head.
        for name, key, needs_hip in (("Foot shift", "foot", False), ("Hip lift", "hip", True)):
            available = {}
            for side, c in options.items():
                ref = self.tech_reference.get(side, {})
                if (c[7] is not None and ref.get("scale") is not None
                        and ref.get("ankle") is not None
                        and (not needs_hip or ref.get("hip") is not None)):
                    available[side] = self._side_score(side, c, landmarks, (1, 2, 4))
            side = self._choose_source(key, available, (name,), (key,))
            if side is None:
                continue
            c, ref = options[side], self.tech_reference[side]
            hip, ankle = c[3], c[7]
            scale, h0, a0 = ref["scale"], ref["hip"], ref["ankle"]
            if needs_hip:
                vals[name] = 100 * max(0., min(h0[1] - hip[1],
                    (h0[1] - a0[1]) - (hip[1] - ankle[1]))) / scale
            else:
                vals[name] = 100 * math.dist(ankle, a0) / scale
        low_phase = self.rise is not None and self.RETURN_DELTA < self.rise <= self.HEAD_LOW_RISE
        if low_phase:
            aligns = {side: self._head_alignment(c) for side, c in options.items()}
            available = {side: self._side_score(side, options[side], landmarks, (0, 1, 2))
                         for side, align in aligns.items() if align is not None
                         and self.tech_reference.get(side, {}).get("head") is not None}
            side = self._choose_source("head", available, ("Head low angle", "Head delta"), ("head",))
            if side is not None:
                vals["Head low angle"] = aligns[side]
                vals["Head delta"] = self.tech_reference[side]["head"] - aligns[side]
            else:
                align = self._head_alignment(candidate)
                if align is not None:
                    vals["Head low angle"] = align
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

    def _sample(self, candidate, workout_time, landmarks, aspect_ratio, options):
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
        self._sample_checks(candidate, workout_time, landmarks, aspect_ratio, options)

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
        if self.stage == "waiting" and options:
            bottom = {side: c for side, c in options.items() if abs(c[1]) <= self.CALIBRATION_TILT}
            pool = bottom or options
            preferred = max(pool, key=lambda side: self._calibration_score(side, pool, landmarks))
            # Do not restart calibration on tiny confidence fluctuations.
            if self.side in pool:
                old_score = self._calibration_score(self.side, pool, landmarks)
                new_score = self._calibration_score(preferred, pool, landmarks)
                if old_score[:2] == new_score[:2] and new_score[2] - old_score[2] < 0.12:
                    preferred = self.side
            if preferred != self.side:
                self.side = preferred
                self.history.clear()
                self.calibration.clear()
        elif self.side is None and options:
            self.side = max(options, key=lambda s: options[s][0])
        if self.side not in options:
            self.tracking_missing(workout_time, "Body not reliable")
            return None
        candidate = options[self.side]
        self.invalid_since = None
        self.last_time = workout_time
        self.raw_angle = candidate[1]
        _, _, sh, hip, _, _, knee, ankle = candidate
        legs = {side: c for side, c in options.items() if c[6] is not None and c[7] is not None
                and min(math.dist(c[3], c[6]), math.dist(c[6], c[7])) >= 0.025}
        if legs:
            leg_side = max(legs, key=lambda side: self._side_score(side, legs[side], landmarks, (1, 2, 3, 4)))
            _, _, leg_sh, leg_hip, _, _, leg_knee, leg_ankle = legs[leg_side]
        else:
            leg_sh, leg_hip, leg_knee, leg_ankle = sh, hip, knee, ankle
        self.hip_angle = (float(calculate_angle(leg_sh, leg_hip, leg_knee))
                          if leg_knee is not None and math.dist(leg_hip, leg_knee) >= 0.025 else None)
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
                self._remember_bottom(options, workout_time)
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
                self._sample(candidate, workout_time, landmarks, aspect_ratio, options)
                if self.pending >= 2:
                    self.stage = "going_up"
                    self.pending = 0
            else:
                self.pending = 0
                self.status = "Ready - lift torso"
                if (abs(self.rise) <= self.RETURN_DELTA
                        and abs(self.raw_angle - self.baseline) <= self.RETURN_DELTA):
                    self._remember_bottom(options, workout_time)
        elif self.stage == "going_up":
            self.peak = max(self.peak, self.rise)
            self.raw_peak = max(self.raw_peak, self.raw_angle - self.baseline)
            self._sample(candidate, workout_time, landmarks, aspect_ratio, options)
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
