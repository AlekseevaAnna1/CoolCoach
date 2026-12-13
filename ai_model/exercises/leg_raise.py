import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class LegRaise(BaseExercise):
    """Supine leg raise, side view. Count and height preserved; independent posture checks on tracked side."""
    VERSION = "legraise-final-v5"
    KNEE_LIMIT = 150.0
    PELVIS_RISE = .10  # fraction of calibrated torso length
    PELVIS_SHOULDER_X = .18
    PELVIS_SHOULDER_Y = .25  # moderate shoulder drift; hip rise still needs two signals
    REFERENCE_REFRESH_Y = .10
    REFERENCE_REFRESH_X = .10
    COMMON_SHIFT_X_MAX = .60
    COMMON_SHIFT_X_TOL = .10
    REFERENCE_TRANSLATION_TOL = .05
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
        self.next_reference = None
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
        self.next_reference = None
        self.calibration = deque(maxlen=self.CALIBRATION_FRAMES)
        self.pending_quality = None
        self.last_finalized = None
        self.finalized_counter = 0

    def _calibrate_floor(self, row):
        # User must initially rest straight legs and heels on the floor.
        # Landmarks alone cannot certify that this is actual floor contact.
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
        candidate = {"side": self.side, "torso": scale,
                          "leg": median(r["leg"] for r in rows),
                          "floor": median(r["heel"][1] for r in rows),
                          "heel_x": median(r["heel"][0] for r in rows),
                          "sh": tuple(median(r["sh"][i] for r in rows) for i in (0,1)),
                          "hip": tuple(median(r["hip"][i] for r in rows) for i in (0,1))}
        if self.reference is None:
            # A new tracking segment can calibrate even after earlier repetitions.
            self.next_reference = candidate
            if self.pending_quality is None:
                self.reference = candidate
                self.next_reference = None
            return
        # Refresh only for a stable bottom pose with a coherent translation of
        # shoulder, hip and heel, not for a raised pelvis or moving legs.
        ref = self.reference
        old_scale = ref["torso"]
        if (ref["side"] != self.side or not .80 <= scale / old_scale <= 1.20
                or not .80 <= candidate["leg"] / ref["leg"] <= 1.20):
            return
        dy_sh = candidate["sh"][1] - ref["sh"][1]
        dy_hip = candidate["hip"][1] - ref["hip"][1]
        dy_floor = candidate["floor"] - ref["floor"]
        dx_sh = candidate["sh"][0] - ref["sh"][0]
        dx_hip = candidate["hip"][0] - ref["hip"][0]
        tol = self.REFERENCE_TRANSLATION_TOL * old_scale
        dx_heel = candidate["heel_x"] - ref["heel_x"]
        if ((abs(dy_sh) >= self.REFERENCE_REFRESH_Y * old_scale
                 or abs(dx_sh) >= self.REFERENCE_REFRESH_X * old_scale)
                and max(dy_sh, dy_hip, dy_floor) - min(dy_sh, dy_hip, dy_floor) <= tol
                and max(dx_sh, dx_hip, dx_heel) - min(dx_sh, dx_hip, dx_heel) <= tol):
            self.next_reference = candidate

    def _apply_next_reference(self):
        if self.next_reference is not None:
            self.reference = self.next_reference
            self.next_reference = None
            self.calibration.clear()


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
        dx_hip = (row["hip"][0] - ref["hip"][0]) / scale
        dx_sh = (row["sh"][0] - ref["sh"][0]) / scale
        # Coherent horizontal translation does not change either vertical rise signal.
        common_x = (max(abs(dx_hip), abs(dx_sh)) <= self.COMMON_SHIFT_X_MAX
                    and abs(dx_hip - dx_sh) <= self.COMMON_SHIFT_X_TOL)
        if abs(dx_hip) > self.REFERENCE_HIP_X and not common_x:
            return "hip_shift"
        if not .80*scale <= row["torso"] <= 1.20*scale:
            return "torso_scale"
        dy = abs(row["sh"][1]-ref["sh"][1])/scale
        if dy > self.PELVIS_SHOULDER_Y:
            return "shoulder_y"
        if abs(dx_sh) > self.PELVIS_SHOULDER_X and not common_x:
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
        self.next_reference = None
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
        if self.stage in ("waiting", "down"):
            self._calibrate_floor(row)
            if self.pending_quality is None:
                self._apply_next_reference()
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
            self._apply_next_reference()
            self.calibration.clear()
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
