import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from exercises.base import BaseExercise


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
