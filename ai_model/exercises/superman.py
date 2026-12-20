import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class Superman(BaseExercise):
    """Bird dog: opposite arm/leg reach from quadruped, one return = one rep."""
    VERSION = "superman-birddog-v5"
    PATCH_VERSION = "superman-birddog-v6"
    READY_SEC = .8
    READY_SHIFT = .12
    READY_SCALE = .15
    FRAME_SHIFT = .30
    FRAME_SCALE = .25
    SIDES = {"left": (11, 13, 15, 23, 25, 27),
             "right": (12, 14, 16, 24, 26, 28)}
    VISIBILITY = .35
    TECH_VISIBILITY = .45
    START = 65.
    RETURN = 74.
    # Experimental tolerances for a side / slightly oblique camera.
    HEIGHT_LIMITS = {"arm": (40., 20.), "leg": (5., 25.)}  # below, above
    # Arm overshoot: wrist above the torso line, corroborated by upper arm.
    # Experimental projected-angle thresholds; do not change low-arm detection.
    ARM_HIGH_WRIST = 12.
    ARM_HIGH_UPPER = 5.
    # Additional evidence for a shallow arm reach, technique only.
    ARM_WEAK_MOTION = 85.
    ARM_WEAK_REACH = .30
    ARM_WEAK_WRIST_REACH = .35
    ARM_WEAK_WRIST_MOTION = 80.
    PEAK_WINDOW = 20.
    HEIGHT_MIN_VALID = 5
    HEIGHT_COVERAGE = .70
    LOSS_GRACE = .8
    MIN_DURATION = .3
    ERROR_CODES = {
        "arm_low": "superman_arm_not_high_enough",
        "arm_high": "superman_arm_too_high",
        "leg_low": "superman_leg_not_high_enough",
        "leg_high": "superman_leg_too_high",
        "cross": "superman_not_crossed",
    }
    MESSAGES = {"arm_low": "Raise arm to torso line", "arm_high": "Lower arm to torso line",
                "leg_low": "Raise leg to torso line", "leg_high": "Lower leg to torso line",
                "cross": "Raise opposite arm and leg"}

    def __init__(self):
        super().__init__()
        self.side_counts = dict.fromkeys(self.SIDES, 0)
        self.same_side_repeats = self.discarded = 0
        self.last_side = self.last_rep = None
        self.tracking_lost()

    def reset(self):
        self.__init__()

    def tracking_lost(self):
        self.stage = "waiting"
        self.status = "Start on hands and knees"
        self.details = {}
        self.current_errors = []
        self.history = {k: deque(maxlen=3) for k in self._keys()}
        self.calibration = deque(maxlen=120)
        self.pose_previous = None
        self.last_time = self.invalid_since = None
        self.pending = self.return_run = 0
        self.rep_started = None
        self.samples = []
        self.moved = set()
        self.move_runs = dict.fromkeys(self._keys(), 0)
        self.active_missing_since = None

    @classmethod
    def _keys(cls):
        return tuple((kind, side) for kind in ("arm", "leg") for side in cls.SIDES)

    @staticmethod
    def _sub(a,b):
        return tuple(x-y for x,y in zip(a,b))

    @staticmethod
    def _dot(a,b):
        return sum(x*y for x,y in zip(a,b))

    @classmethod
    def _unit(cls,v):
        n = math.sqrt(cls._dot(v,v))
        return tuple(x/n for x in v) if n > 1e-8 else None

    @classmethod
    def _angle(cls,a,b):
        u,v = cls._unit(a),cls._unit(b)
        if u is None or v is None:
            return None
        return math.degrees(math.acos(max(-1.,min(1.,cls._dot(u,v)))))

    @classmethod
    def _point(cls,landmarks,i,aspect,world=False,tech=False):
        if landmarks is None or i >= len(landmarks):
            return None
        p = landmarks[i]
        if p is None or (getattr(p,"visibility",0) or 0) < (cls.TECH_VISIBILITY if tech else cls.VISIBILITY):
            return None
        if world:
            v = (p.x,p.y,getattr(p,"z",float('nan')))
        else:
            if not (0 <= p.x <= 1 and 0 <= p.y <= 1):
                return None
            v = (p.x*aspect,p.y)
        return v if all(math.isfinite(x) for x in v) else None

    @classmethod
    def _signed_height(cls, limb, target):
        """Elevation relative to torso, positive above it; ignore lateral yaw.

        Coordinates have y down. Project onto the vertical plane along the
        torso's horizontal direction. No unsigned angle or elbow/knee gate.
        """
        horizontal = tuple(0. if i == 1 else x for i,x in enumerate(target))
        forward = cls._unit(horizontal)
        if forward is None:
            return None
        along = cls._dot(limb, forward)
        if math.hypot(along, limb[1]) < 1e-6 or along <= 0:
            return None  # ambiguous/reversed projection
        elevation = math.degrees(math.atan2(-limb[1], along))
        base = math.degrees(math.atan2(-target[1], cls._dot(target, forward)))
        return elevation - base

    def _measure(self,landmarks,aspect,world):
        p = lambda i: self._point(landmarks,i,aspect)
        w = lambda i: self._point(world,i,1.,True,True)
        rows = {}
        # Use a single projected torso axis for both sides. The 3D pose
        # estimator can introduce a side-dependent depth / roll bias.
        # Keep the old 2D motion signal and FSM completely independent.
        tech = lambda i: self._point(landmarks,i,aspect,tech=True)
        shoulders = [tech(i) for i in (11,12)]
        hips = [tech(i) for i in (23,24)]
        common_axis = None
        if all(q is not None for q in shoulders + hips):
            sh_mid = tuple((x+y)/2 for x,y in zip(*shoulders))
            hip_mid = tuple((x+y)/2 for x,y in zip(*hips))
            candidate = self._sub(sh_mid,hip_mid)
            length = math.hypot(*candidate)
            if length >= .035 and abs(candidate[0]) >= .75*length:
                common_axis = candidate
        for side,(si,ei,wi,hi,ki,ai) in self.SIDES.items():
            sh,hip = p(si),p(hi)
            if sh is None or hip is None or math.dist(sh,hip)<.035:
                continue
            axis = self._sub(sh,hip)
            tilt = math.degrees(math.atan2(axis[1],abs(axis[0])))
            if abs(tilt)>40:
                continue
            for kind,ids,direction in (("arm",(si,ei,wi),1),("leg",(hi,ki,ai),-1)):
                a,b,c = map(p,ids)
                target = tuple(direction*x for x in axis)
                if a is None or b is None or math.dist(a,b)<.018:
                    continue
                motion = self._angle(self._sub(b,a),target)
                # Height is measured in the aspect-corrected image plane.
                # The shoulder/hip-to-endpoint and proximal segment must
                # BOTH reach the body line. A raised foot alone is not enough.
                aa,bb,cc = map(tech,ids)
                height = proximal = endpoint = straight = None
                if common_axis is not None and all(q is not None for q in (aa,bb,cc)) and min(math.dist(aa,bb),math.dist(bb,cc)) >= .018:
                    ax = tuple(direction*x for x in common_axis)
                    proximal = self._signed_height(self._sub(bb,aa),ax)
                    endpoint = self._signed_height(self._sub(cc,aa),ax)
                    if proximal is not None and endpoint is not None:
                        height = min(proximal,endpoint)
                    straight = self._angle(self._sub(aa,bb),self._sub(cc,bb))
                mode = "2D-common"
                wrist_reach = wrist_motion = None
                # Arm technique: use the visible ipsilateral torso as a backup
                # only when the common axis is unavailable and side view is reliable.
                # This does not change the motion / rest signals of the counter.
                if kind == "arm":
                    arm_axis = common_axis
                    if arm_axis is None:
                        tsh, thip = tech(si), tech(hi)
                        if tsh is not None and thip is not None:
                            candidate = self._sub(tsh, thip)
                            length = math.hypot(*candidate)
                            if length >= .035 and abs(candidate[0]) >= .75 * length:
                                arm_axis = candidate
                                mode = "2D-side"
                    if arm_axis is not None:
                        if aa is not None and bb is not None and math.dist(aa,bb) >= .018:
                            proximal = self._signed_height(self._sub(bb,aa),arm_axis)
                        if aa is not None and cc is not None and math.dist(aa,cc) >= .035:
                            endpoint = self._signed_height(self._sub(cc,aa),arm_axis)
                            wrist_reach = math.copysign(1.,arm_axis[0]) * (cc[0]-aa[0]) / math.dist(aa,cc)
                            wrist_motion = self._angle(self._sub(cc,aa),arm_axis)
                        if (proximal is not None and endpoint is not None and bb is not None
                                and cc is not None and math.dist(bb,cc) >= .018):
                            height = min(proximal,endpoint)
                            straight = self._angle(self._sub(aa,bb),self._sub(cc,bb))
                # Support/rest: proximal limb points down, not merely away from torso.
                down = (b[1]-a[1])/math.dist(a,b)
                rows[(kind,side)] = {"motion":motion,"height":height,"proximal_height":proximal,"endpoint_height":endpoint,"straight":straight,"mode":mode,"down":down, "reach":math.copysign(1.,target[0])*(b[0]-a[0])/math.dist(a,b),
                                     "wrist_reach":wrist_reach,"wrist_motion":wrist_motion}
        return rows

    def _pose_geometry(self, landmarks, aspect):
        points = [self._point(landmarks, i, aspect) for i in (11, 12, 23, 24)]
        if any(p is None for p in points):
            return None
        sh = tuple((a+b)/2 for a,b in zip(*points[:2]))
        hip = tuple((a+b)/2 for a,b in zip(*points[2:]))
        scale = math.dist(sh, hip)
        return (sh, hip, scale) if scale >= .035 else None

    @staticmethod
    def _stable_pose(a, b, shift, scale):
        return (a is not None and b is not None
                and abs(b[2]/a[2]-1) <= scale
                and max(math.dist(a[0], b[0]), math.dist(a[1], b[1])) <= shift*a[2])

    def _rest(self,row):
        return row is not None and ((self.RETURN <= row["motion"] <= 130 and row["down"] >= .60) or (row["down"] >= .85 and abs(row["reach"]) <= .30))

    def _moving(self,row):
        return row is not None and row["motion"] <= self.START and row["reach"] >= .32

    def _arm_evidence(self,row):
        # A shallow arm reach must be corroborated by the wrist and elbow;
        # never infer the arm side from the leg side.
        if row is None:
            return False
        if self._moving(row):
            return True
        wr, wm = row.get("wrist_reach"), row.get("wrist_motion")
        return (row["motion"] <= self.ARM_WEAK_MOTION
                and row["reach"] >= self.ARM_WEAK_REACH
                and wr is not None and wm is not None
                and wr >= self.ARM_WEAK_WRIST_REACH
                and wm <= self.ARM_WEAK_WRIST_MOTION)

    def tracking_missing(self,workout_time,reason="Pose missing"):
        self.current_errors=[]
        self.details={}
        self.pending=self.return_run=0
        self.calibration.clear()
        self.pose_previous = None
        if self.stage == "ready":
            self.stage = "waiting"
        for h in self.history.values(): h.clear()
        self.move_runs=dict.fromkeys(self._keys(),0)
        if self.stage=="active": self.samples.append({})
        if self.invalid_since is None: self.invalid_since=workout_time
        if workout_time-self.invalid_since>=self.LOSS_GRACE or (self.last_time is not None and workout_time-self.last_time>=self.LOSS_GRACE):
            if self.stage=="active": self.discarded+=1
            self.tracking_lost()
            self.invalid_since=workout_time
        self.status=reason+" - paused"

    @staticmethod
    def _run(values):
        longest=run=0
        for value in values:
            run=run+1 if value is True else 0
            longest=max(longest,run)
        return longest

    def _finish(self,now):
        samples=self.samples
        votes={k:sum(self._moving(r.get(k)) for r in samples) for k in self._keys()}
        chosen={kind:max(self.SIDES,key=lambda s:votes[(kind,s)]) for kind in ("arm","leg")}
        # A side needs sustained evidence, not a single landmark jump.
        selected={kind:side if votes[(kind,side)]>=3 and votes[(kind,side)]>=votes[(kind,"right" if side=="left" else "left")]+2 else None for kind,side in chosen.items()}
        arm_votes={side:sum(self._arm_evidence(r.get(("arm",side))) for r in samples)
                   for side in self.SIDES}
        arm_source="strong" if selected["arm"] is not None else "unknown"
        if selected["arm"] is None:
            side=max(self.SIDES,key=lambda s:arm_votes[s])
            other="right" if side=="left" else "left"
            evidence=[self._arm_evidence(r.get(("arm",side))) for r in samples]
            if arm_votes[side]>=arm_votes[other]+2 and self._run(evidence)>=3:
                selected["arm"]=side
                arm_source="wrist-supported"
        checks={}
        for kind in ("arm","leg"):
            side=selected[kind]
            if side is None:
                # A reliably stationary limb is a low attempt; hidden limbs are unknown.
                vals=[all((kind,s) in r and self._rest(r[(kind,s)]) for s in self.SIDES) for r in samples]
                known=sum(vals)>=max(5,.75*len(samples))
                stats={"value":None,"valid":sum(vals),"frames":len(samples),"run_high":0}
                checks[kind+"_low"]={**stats,"verdict":"incorrect" if known else "unassessed"}
                checks[kind+"_high"]={**stats,"verdict":"correct" if known else "unassessed"}
                continue
            key=(kind,side)
            # Keep chronological gaps: no median window may bridge rest or occlusion.
            evidence=self._arm_evidence if kind=="arm" else self._moving
            moving=[r.get(key) if evidence(r.get(key)) else None for r in samples]
            motions=[x["motion"] for x in moving if x is not None]
            best_motion=min(motions,default=None)
            # Only assess the vicinity of the most extended proximal segment.
            # No errors for ordinary ascent / descent.
            low_limit, high_limit = self.HEIGHT_LIMITS[kind]
            top_mask=[x is not None and x["motion"]<=best_motion+self.PEAK_WINDOW for x in moving]
            top=[x for x,eligible in zip(moving,top_mask) if eligible]
            valid_top=sum(x["height"] is not None for x in top)
            missing=sum(key not in r for r in samples)
            enough=(len(top)>=self.HEIGHT_MIN_VALID and valid_top>=self.HEIGHT_MIN_VALID
                    and valid_top>=self.HEIGHT_COVERAGE*(len(top)+missing)
                    and (missing==0 or kind=="arm"))
            filtered=[]
            for i in range(len(moving)):
                window=moving[max(0,i-2):i+1]
                # Do not mix the 2D and 3D measurements within a median window.
                if len(window)==3 and all(x is not None and x["height"] is not None for x in window) and len({x["mode"] for x in window})==1:
                    filtered.append(median(x["height"] for x in window))
                else:
                    filtered.append(None)
            # Keep diagnostics and actual decision windows distinct. A median
            # can use adjacent valid moving frames, but its centre must be at
            # the top; the current trailing window is centred at i-1.
            top_filtered=[v if i>=1 and top_mask[i-1] else None
                          for i,v in enumerate(filtered)]
            values=[v for v in top_filtered if v is not None]
            peak=max(values,default=None)
            enough = enough and len(values)>=3
            # Above the upper bound is never part of a normal ascent or
            # descent. Check sustained overshoot across the entire reach.
            high_values=[v for v in filtered if v is not None]
            high_peak=max(high_values,default=None)
            high_flags=[None if v is None else v>high_limit for v in filtered]
            original_high_run=self._run(high_flags)
            arm_high_stats={}
            if kind=="arm":
                # Independent high-arm scan: examine every reliably measured
                # frame for the selected arm, not just the low-reach window.
                # Both upper arm and wrist must corroborate the overshoot.
                high_flags=[]
                wrist_values=[]
                upper_values=[]
                arm_rows=[r.get(key) for r in samples]
                for i in range(len(arm_rows)):
                    window=arm_rows[max(0,i-2):i+1]
                    if (len(window)!=3 or any(x is None or x["height"] is None for x in window)
                            or len({x["mode"] for x in window})!=1):
                        high_flags.append(None)
                        continue
                    upper=median(x["proximal_height"] for x in window)
                    wrist=median(x["endpoint_height"] for x in window)
                    upper_values.append(upper)
                    wrist_values.append(wrist)
                    high_flags.append(wrist>self.ARM_HIGH_WRIST and upper>self.ARM_HIGH_UPPER)
                high_peak=max(wrist_values,default=None)
                high_values=wrist_values
                arm_high_stats={"wrist_peak":high_peak,
                                "upper_peak":max(upper_values,default=None),
                                "wrist_limit":self.ARM_HIGH_WRIST,
                                "upper_limit":self.ARM_HIGH_UPPER,
                                "arm_source":arm_source,"arm_votes":arm_votes}
            high_run=self._run(high_flags)
            # A normal ascent and descent contain low angles. Only the highest
            # sustained reach can establish insufficient height. A sustained
            # overshoot is an error even if the limb also passed through the target.
            low="unassessed"
            if peak is not None and peak>=-low_limit:
                low="correct"
            elif peak is not None and enough:
                low="incorrect"
            high="incorrect" if high_run>=3 else ("correct" if enough and peak is not None and high_peak is not None and not any(flag is True for flag in high_flags) else "unassessed")
            stats={"value":peak,"valid":valid_top,"frames":len(top)+missing,
                   "filtered":len(values),"run_high":original_high_run,
                   "low_limit":low_limit,"high_limit":high_limit,
                   "proximal_peak":max((x["proximal_height"] for x in top if x["proximal_height"] is not None),default=None),
                   "endpoint_peak":max((x["endpoint_height"] for x in top if x["endpoint_height"] is not None),default=None),
                   "straight_max":max((x["straight"] for x in moving if x is not None and x["straight"] is not None),default=None)}
            checks[kind+"_low"]={**stats,"verdict":low}
            checks[kind+"_high"]={**stats,**arm_high_stats,"value":high_peak,"run_high":high_run,"filtered_all":len(high_values),"verdict":high}
        arm,leg=selected["arm"],selected["leg"]
        overlap=[(self._arm_evidence(r.get(("arm",arm))) and self._moving(r.get(("leg",leg)))) if arm and leg and ("arm",arm) in r and ("leg",leg) in r else None for r in samples]
        simultaneous=self._run(overlap)>=3
        cross="unassessed"
        if arm and leg and simultaneous: cross="correct" if arm!=leg else "incorrect"
        checks["cross"]={"verdict":cross,"value":f"{arm}/{leg}","valid":sum(x is not None for x in overlap),"frames":len(overlap),"arm_source":arm_source,"arm_votes":arm_votes}
        before=self.errors
        self.counter+=1
        if arm is not None:
            self.side_counts[arm]+=1
            self.same_side_repeats+=int(arm==self.last_side)
            self.last_side=arm
        for name,d in checks.items():
            if d["verdict"]=="incorrect":
                self.log_error(self.ERROR_CODES[name],now)
                self.current_errors.append(self.MESSAGES[name])
        self._record_rep_quality(before,all(d["verdict"]!="unassessed" for d in checks.values()))
        self.last_rep={"number":self.counter,"arm":arm,"leg":leg,"duration":now-self.rep_started,"checks":checks,"quality":self.last_rep_quality,"votes":votes}

    def process(self,landmarks,workout_time,aspect_ratio=1.0,world_landmarks=None):
        self.current_errors=[]
        if self.last_time is not None and not 0<=workout_time-self.last_time<self.LOSS_GRACE:
            if self.stage=="active": self.discarded+=1
            self.tracking_lost()
        rows=self._measure(landmarks,aspect_ratio,world_landmarks)
        self.details=rows
        if not rows:
            self.tracking_missing(workout_time)
            return None
        geometry = self._pose_geometry(landmarks, aspect_ratio)
        if (geometry is not None and self.pose_previous is not None
                and not self._stable_pose(self.pose_previous, geometry, self.FRAME_SHIFT, self.FRAME_SCALE)):
            if self.stage == "active": self.discarded += 1
            self.tracking_lost()
            self.status = "Camera or torso shifted - recalibrate"
            return None
        self.pose_previous = geometry
        self.invalid_since=None
        self.last_time=workout_time
        for k,h in self.history.items():
            if k in rows: h.append(rows[k]["motion"])
            else: h.clear()
        resting={k for k,r in rows.items() if self._rest(r)}
        neutral=(any(k[0]=="arm" for k in resting) and any(k[0]=="leg" for k in resting) and len(resting)==len(rows))
        moving={k for k,r in rows.items() if len(self.history[k])==3 and median(self.history[k])<=self.START and self._moving(r)}
        angle=min((r["motion"] for r in rows.values()),default=None)
        if self.stage=="waiting":
            if neutral and geometry is not None:
                if self.calibration and not self._stable_pose(self.calibration[0][1], geometry, self.READY_SHIFT, self.READY_SCALE):
                    self.calibration.clear()
                self.calibration.append((workout_time, geometry))
                if len(self.calibration)>=5 and workout_time-self.calibration[0][0]>=self.READY_SEC:
                    self.stage="ready"
                    self.status="Ready - opposite arm and leg"
            else: self.calibration.clear()
            return angle
        if self.stage=="ready":
            self.status="Ready - opposite arm and leg"
            self.pending=self.pending+1 if moving else 0
            if self.pending>=2:
                self.stage="active"
                self.rep_started=workout_time
                self.samples=[]
                self.moved=set()
                self.move_runs=dict.fromkeys(self._keys(),0)
                self.return_run=0
                self.active_missing_since=None
        if self.stage=="active":
            self.status="Extend, then return to hands and knees"
            self.samples.append(rows)
            if self.moved - rows.keys():
                if self.active_missing_since is None:
                    self.active_missing_since=workout_time
                elif workout_time-self.active_missing_since>=1.5:
                    self.discarded+=1
                    self.tracking_lost()
                    self.status="Working limb hidden - recalibrate"
                    return angle
            else:
                self.active_missing_since=None
            for k in self.move_runs:
                self.move_runs[k]=self.move_runs[k]+1 if k in moving else 0
                if self.move_runs[k]>=2: self.moved.add(k)
            # Only close a rep when every reliably moved limb has returned; no guessing hidden joints.
            returned=bool(self.moved) and self.moved<=resting and neutral and all(len(self.history[k])==3 and (median(self.history[k])>=self.RETURN or (rows[k]["down"]>=.85 and abs(rows[k]["reach"])<=.30)) for k in self.moved)
            self.return_run=self.return_run+1 if returned else 0
            if self.return_run>=2:
                # Require sustained evidence of an actual reach, not merely
                # a transient motion signal. One limb is enough: missing or
                # intentionally low opposite limbs remain assessable errors.
                confirmed = any(self._run([
                    (self._arm_evidence(r.get(k)) if k[0] == "arm" else self._moving(r.get(k)))
                    for r in self.samples]) >= 3 for k in self.moved)
                if workout_time-self.rep_started>=self.MIN_DURATION and confirmed:
                    self._finish(workout_time)
                else:
                    self.discarded+=1
                self.stage="ready"
                self.pending=self.return_run=0
                self.samples=[]
                self.status="Rep finished - change sides"
        return angle
