import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class LateralRaise(BaseExercise):
    """Combined front raise, horizontal abduction, then lowering; front/oblique view."""
    VERSION = "lateralraise-shrug-v8"
    SIDES = {"left": (11, 13, 15, 23), "right": (12, 14, 16, 24)}
    VISIBILITY = .45
    START_ANGLE = 25.0
    RETURN_ANGLE = 18.0
    TARGET_ANGLE = 78.0
    DIRECTION_TOLERANCE = 35.0
    WRIST_TOLERANCE = .12  # fraction of shoulder-to-hip length
    FRONT_HEIGHT_MIN = 73.0
    SIDE_HEIGHT_MIN = 75.0
    HEIGHT_WRIST_CONFIRM = .10
    FRONT_TOP_DIRECTION = 45.0  # only after the forward phase has been confirmed
    TOP_SYNC_WINDOW = .22  # seconds; brief left/right timing differences
    SINGLE_ARM_ATTEMPT_ANGLE = 60.0
    MIN_REP_DURATION = .25
    READY_STABLE_SECONDS = .65
    ATTEMPT_MIN_ANGLE = 45.0
    SIDE_ONLY_MIN_ANGLE = 50.0
    SIDE_ONLY_WRIST_LIMIT = .65  # fraction of torso length below shoulder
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
        self.ready_since = None
        self.ready_anchor = None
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
        self.arm_raise_run = {s: 0 for s in self.SIDES}
        self.arm_raised = {s: False for s in self.SIDES}
        self.attempt_run = 0
        self.attempt_confirmed = False
        self.side_attempt_run = {s: 0 for s in self.SIDES}
        self.side_attempt_confirmed = False
        self.arm_top_run = {p: {s: 0 for s in self.SIDES} for p in ("front", "side")}
        self.arm_top_time = {p: {s: None for s in self.SIDES} for p in ("front", "side")}
        self.phase_best = {p: {s: {"angle": None, "wrist": None} for s in self.SIDES}
                           for p in ("front", "side")}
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

    def _collect_phase_heights(self, filtered, rows, workout_time):
        # Confirm each arm independently, but only within the same short phase.
        # The direction of the forward raise may widen slightly into the transition;
        # a purely sideways raise cannot establish forward height.
        for s in self.SIDES:
            f, r = filtered[s], rows[s]
            active = min(f[0], r[0]) >= self.START_ANGLE
            self.arm_raise_run[s] = self.arm_raise_run[s] + 1 if active else 0
            if self.arm_raise_run[s] >= self.CONFIRM_FRAMES:
                self.arm_raised[s] = True
        substantial = any(min(filtered[s][0], rows[s][0]) >= self.ATTEMPT_MIN_ANGLE
                          for s in self.SIDES)
        self.attempt_run = self.attempt_run + 1 if substantial else 0
        if self.attempt_run >= self.CONFIRM_FRAMES:
            self.attempt_confirmed = True
        # A low sideways-only adjustment needs additional evidence of a
        # deliberate lift. Keep forward-led and clear unilateral attempts intact.
        for s in self.SIDES:
            f, r = filtered[s], rows[s]
            side_dir = math.cos(math.radians(self.DIRECTION_TOLERANCE))
            def meaningful(row):
                return row[4] >= side_dir and (
                    row[0] >= self.SIDE_ONLY_MIN_ANGLE or
                    (row[0] >= self.ATTEMPT_MIN_ANGLE and row[1] <= self.SIDE_ONLY_WRIST_LIMIT))
            ok = meaningful(f) and meaningful(r)
            self.side_attempt_run[s] = self.side_attempt_run[s] + 1 if ok else 0
            if self.side_attempt_run[s] >= self.CONFIRM_FRAMES:
                self.side_attempt_confirmed = True
        for phase, idx, lower, allowed, enabled in (
                ("front", 3, self.FRONT_HEIGHT_MIN, self.FRONT_TOP_DIRECTION,
                 self.front_seen and not self.side_seen),
                ("side", 4, self.SIDE_HEIGHT_MIN, self.DIRECTION_TOLERANCE,
                 self.side_seen)):
            if not enabled:
                continue
            strict_dir = math.cos(math.radians(self.DIRECTION_TOLERANCE))
            relaxed_dir = math.cos(math.radians(allowed))
            for s in self.SIDES:
                f, r = filtered[s], rows[s]
                if min(f[idx], r[idx]) >= relaxed_dir and min(f[0], r[0]) >= self.START_ANGLE:
                    best = self.phase_best[phase][s]
                    best["angle"] = f[0] if best["angle"] is None else max(best["angle"], f[0])
                    best["wrist"] = f[1] if best["wrist"] is None else min(best["wrist"], f[1])
                # Keep the original criterion; the lower angle needs stronger
                # wrist evidence. Both raw and median observations must agree.
                def high(row):
                    return ((row[0] >= self.TARGET_ANGLE and row[1] <= self.WRIST_TOLERANCE
                             and row[idx] >= strict_dir)
                            or (row[0] >= lower and row[1] <= self.HEIGHT_WRIST_CONFIRM
                                and row[idx] >= relaxed_dir))
                run = self.arm_top_run[phase]
                run[s] = run[s] + 1 if high(f) and high(r) else 0
                if run[s] >= self.CONFIRM_FRAMES:
                    self.arm_top_time[phase][s] = workout_time
            times = list(self.arm_top_time[phase].values())
            if all(t is not None and 0 <= workout_time-t <= self.TOP_SYNC_WINDOW for t in times):
                # Do not combine an earlier raised arm with a much later lift
                # after it has already dropped substantially.
                if all(min(filtered[s][0], rows[s][0]) >= lower-8
                       and max(filtered[s][1], rows[s][1]) <= .25 for s in self.SIDES):
                    setattr(self, phase + "_height", True)

    def tracking_missing(self, workout_time):
        self.current_errors = []
        self.details = {}
        self.pending = self.top_run = self.transition_run = 0
        self.ready_since = self.ready_anchor = None
        self.attempt_run = 0
        for s in self.SIDES:
            self.side_attempt_run[s] = 0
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
        for s in self.SIDES:
            self.arm_raise_run[s] = 0
            for phase in self.arm_top_run:
                self.arm_top_run[phase][s] = 0
                self.arm_top_time[phase][s] = None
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
        # A small isolated hand adjustment is not a two-arm exercise attempt.
        # A clear high unilateral lift remains assessable as an asymmetry error.
        bilateral = all(self.arm_raised.values())
        clear_unilateral = (max((v or 0.0) for v in self.peaks.values()) >= self.SINGLE_ARM_ATTEMPT_ANGLE
                            and self.tech_longest["asymmetry"] >= self.TECHNIQUE_CONFIRM)
        if not (bilateral or clear_unilateral):
            self.stage = "down"
            self.status = "Isolated arm movement - ignored"
            print("[LateralRaise] Isolated arm movement ignored")
            self._clear_rep()
            return
        # Require actual arm elevation, not just small bilateral stance adjustments.
        if not self.attempt_confirmed:
            self.stage = "down"
            self.status = "Small arm movement - ignored"
            print("[LateralRaise] Small arm movement ignored")
            self._clear_rep()
            return
        if (self.side_seen and not self.front_seen and not clear_unilateral
                and not self.side_attempt_confirmed):
            self.stage = "down"
            self.status = "Small sideways adjustment - ignored"
            print("[LateralRaise] Small sideways adjustment ignored")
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
                          "front_height": self.front_height, "side_height": self.side_height,
                          "phase_best": self.phase_best}
        def fmt(v, scale=1):
            return "N/A" if v is None else f"{v*scale:.1f}"
        for phase, arms in self.phase_best.items():
            detail = " ".join(f"{side}: angle={fmt(d['angle'])} wrist={fmt(d['wrist'], 100)}%"
                              for side, d in arms.items())
            print(f"[LateralRaise] {phase} {detail}; height={getattr(self, phase + '_height')}")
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
            neutral = is_down and all(row[1] >= .65 for data in (filtered, rows)
                                      for row in data.values())
            if not neutral:
                self.ready_since = self.ready_anchor = None
            else:
                stable = self.ready_anchor is not None and all(
                    abs(data[s][0] - self.ready_anchor[s][0]) <= 8.0
                    and abs(data[s][1] - self.ready_anchor[s][1]) <= .15
                    for data in (filtered, rows) for s in self.SIDES)
                if not stable:
                    self.ready_since = workout_time
                    self.ready_anchor = dict(filtered)
            if (neutral and self.ready_since is not None
                    and workout_time - self.ready_since >= self.READY_STABLE_SECONDS):
                self.stage = "down"
                self.pending = 0
                self.ready_since = self.ready_anchor = None
                self.status = "Ready - raise arms"
                print("[LateralRaise] Stable starting position confirmed")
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
            self._collect_phase_heights(filtered, rows, workout_time)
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
