import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from exercises.base import BaseExercise


class BicycleCrunch(BaseExercise):
    """Велосипед: одно подтягивание колена и возврат = один повтор.

    Подсчёт по ногам, техника по верхней фазе. Камера сбоку под углом.
    Поясница, натяжение шеи и контакт с полом не оцениваются.
    """
    VERSION = "bicyclecrunch-technique-v1"
    SIDES = {"left": (11, 13, 23, 25, 27), "right": (12, 14, 24, 26, 28)}
    VISIBILITY = .35
    TECH_VISIBILITY = .45
    START_HIP = 140.
    MIN_HIP = 130.
    RETURN_HIP = 150.
    RETURN_DELTA = 30.
    START_KNEE = 145.
    MIN_DURATION = .20
    LOSS_GRACE = .75
    CONFIRM = 2
    DEPTH_HIP = 105.
    DEPTH_KNEE = 120.
    EXTEND_KNEE = 150.
    CROSS_NEAR = .80
    CROSS_FAR = 1.05
    CROSS_MARGIN = .15
    PEAK_WINDOW = 20.
    COVERAGE = .60
    TECH_RUN = 3
    ERROR_CODES = {"depth": "bicycle_not_deep_enough", "cross": "wrong_side_twist",
                   "extension": "bicycle_leg_not_extended"}
    MESSAGES = {"depth": "Bring knee closer to chest", "cross": "Reach opposite elbow toward knee",
                "extension": "Straighten the other leg"}

    def __init__(self):
        super().__init__()
        self.side_counts = dict.fromkeys(self.SIDES, 0)
        self.same_side_repeats = 0
        self.last_side = None
        self.discarded = 0
        self.last_rep = None
        self.last_debug_state = None
        self.last_debug_time = -2.
        self.last_time = None
        self._clear_tracking()

    def reset(self):
        self.__init__()

    def _clear_tracking(self):
        self.stage = "waiting"
        self.status = "Lie down and extend a leg"
        self.details = {}
        self.hist = {s: {k: deque(maxlen=3) for k in ("2D", "3D")} for s in self.SIDES}
        self.armed = dict.fromkeys(self.SIDES, False)
        self.rest = {s:{} for s in self.SIDES}
        self.pending = dict.fromkeys(self.SIDES, 0)
        self.ready_frames = 0
        self.missing_since = None
        self._clear_rep()

    def _clear_rep(self):
        self.owner = None
        self.source = None
        self.started = None
        self.samples = []
        self.minimum = 180.
        self.return_run = 0
        self.owner_missing = None
        self.rep_missing = False

    @staticmethod
    def _other(side):
        return "right" if side == "left" else "left"

    @staticmethod
    def _norm(v):
        return math.sqrt(sum(x*x for x in v))

    @staticmethod
    def _sub(a,b):
        return tuple(x-y for x,y in zip(a,b))

    @classmethod
    def _angle(cls,a,b,c):
        if any(p is None for p in (a,b,c)):
            return None
        u,v=cls._sub(a,b),cls._sub(c,b)
        n=cls._norm(u)*cls._norm(v)
        if n < 1e-8:
            return None
        return math.degrees(math.acos(max(-1.,min(1.,sum(x*y for x,y in zip(u,v))/n))))

    def _point(self,landmarks,i,aspect,world=None,visibility=None):
        limit=self.VISIBILITY if visibility is None else visibility
        if landmarks is None or len(landmarks)<=i:
            return None
        p=landmarks[i]
        if p is None or (getattr(p,"visibility",0) or 0)<limit:
            return None
        if not (math.isfinite(p.x) and math.isfinite(p.y) and 0<=p.x<=1 and 0<=p.y<=1):
            return None
        if world is None:
            return (p.x*aspect,p.y)
        if len(world)<=i or world[i] is None:
            return None
        q=world[i]
        if (getattr(q,"visibility",0) or 0)<limit:
            return None
        v=(q.x,q.y,q.z)
        return v if all(math.isfinite(x) for x in v) else None

    def _leg(self,landmarks,side,aspect,world=None,visibility=None):
        sh,_,hip,knee,ankle=self.SIDES[side]
        a,b,c,d=[self._point(landmarks,i,aspect,world,visibility) for i in (sh,hip,knee,ankle)]
        if any(p is None for p in (a,b,c)):
            return None
        torso=self._norm(self._sub(a,b)); thigh=self._norm(self._sub(c,b))
        minimum=.08 if world is not None else .025
        if torso<minimum or thigh<minimum or not .25<=thigh/torso<=1.8:
            return None
        k=None
        if d is not None:
            shin=self._norm(self._sub(d,c))
            if shin>=minimum and .25<=shin/thigh<=3:
                k=self._angle(b,c,d)
        return (self._angle(a,b,c),k)

    def _lying(self,landmarks,aspect):
        for sh,_,hip,_,_ in self.SIDES.values():
            a,b=[self._point(landmarks,i,aspect) for i in (sh,hip)]
            if a is None or b is None:
                continue
            d=self._sub(a,b); length=self._norm(d)
            if length>=.035 and abs(d[0])/length>=.65:
                return True
        return False

    def _cross(self,landmarks,world,aspect,side):
        if world is None:
            return None
        sh,el,hip,knee,_=self.SIDES[side]
        osh,oel,ohip,_,_=self.SIDES[self._other(side)]
        a,b,c,d,k,e,f=[self._point(landmarks,i,aspect,world,self.TECH_VISIBILITY)
                       for i in (sh,hip,osh,ohip,knee,el,oel)]
        if any(p is None for p in (a,b,c,d,k,e,f)):
            return None
        scale=(self._norm(self._sub(a,b))+self._norm(self._sub(c,d)))/2
        if scale<.10:
            return None
        return (self._norm(self._sub(k,f))/scale,self._norm(self._sub(k,e))/scale)

    @staticmethod
    def _run(flags):
        best=n=0
        for f in flags:
            n=n+1 if f else 0
            best=max(best,n)
        return best

    def _sample(self,landmarks,world,aspect,raw):
        side=self.owner; other=self._other(side)
        motion=raw.get(side,{}).get(self.source)
        # Keep count source fixed. Technique prefers 3D with separate visibility gate.
        leg=self._leg(landmarks,side,aspect,world,self.TECH_VISIBILITY) if world is not None else None
        free=self._leg(landmarks,other,aspect,world,self.TECH_VISIBILITY) if world is not None else None
        mode="3D" if leg is not None else "2D"
        if mode=="2D":
            leg=self._leg(landmarks,side,aspect,None,self.TECH_VISIBILITY)
            free=self._leg(landmarks,other,aspect,None,self.TECH_VISIBILITY)
        self.samples.append((None if motion is None else motion[0],leg,free,
                             self._cross(landmarks,world,aspect,side),mode))
        if motion is None or motion[1] is None:
            self.rep_missing=True
        else:
            self.minimum=min(self.minimum,motion[0])

    def _check(self,values,good,bad,limit,missing):
        g=self._run([v is not None and good(v) for v in values]); b=self._run([v is not None and bad(v) for v in values])
        valid=sum(v is not None for v in values)
        enough=valid>=self.TECH_RUN and valid>=self.COVERAGE*len(values)
        verdict="correct" if g>=self.TECH_RUN else ("incorrect" if b>=self.TECH_RUN and enough and not missing else "unassessed")
        return {"verdict":verdict,"valid":valid,"frames":len(values),"good_run":g,"bad_run":b,"limit":limit,
                "values": [round(v,3) if isinstance(v,(int,float)) else tuple(round(x,3) for x in v) for v in values if v is not None]}

    def _finish(self,t):
        side=self.owner
        if t-self.started<self.MIN_DURATION or self.minimum>self.MIN_HIP:
            self.discarded+=1
            self._clear_rep();self.stage="ready";self.status="Attempt too small";return
        # Median windows must be contiguous and share coordinate source.
        peak=[i for i,x in enumerate(self.samples) if x[0] is not None and x[0]<=self.minimum+self.PEAK_WINDOW]
        # Retain holes within peak range; no bridging missing measurements.
        ids=range(min(peak),max(peak)+1) if peak else range(0)
        depth=[];extension=[];cross=[]
        for i in ids:
            a=self.samples[i]
            if a[0] is None or a[0]>self.minimum+self.PEAK_WINDOW:
                depth.append(None);extension.append(None);cross.append(None);continue
            depth.append(a[1] if a[0] is not None and a[1] is not None and a[1][1] is not None else None)
            extension.append(a[2][1] if a[0] is not None and a[2] is not None else None)
            cross.append(a[3] if a[0] is not None else None)
        # Prefer one technique coordinate system per rep; don't combine different angles.
        modes=[self.samples[i][4] for i in ids if self.samples[i][1] is not None]
        mode="3D" if "3D" in modes else "2D"
        for j,i in enumerate(ids):
            if self.samples[i][4]!=mode:
                depth[j]=extension[j]=None
        def filt(seq):
            out=[]
            for i,v in enumerate(seq):
                w=seq[max(0,i-1):i+2]
                if len(w)!=3 or any(x is None for x in w):out.append(None)
                elif isinstance(v,tuple):out.append(tuple(median(x[j] for x in w) for j in range(len(v))))
                else:out.append(median(w))
            return out
        depth,extension,cross=map(filt,(depth,extension,cross))
        checks={
            "depth":self._check(depth,lambda v:v[0]<=self.DEPTH_HIP and v[1]<=self.DEPTH_KNEE,
                                lambda v:v[0]>self.DEPTH_HIP or v[1]>self.DEPTH_KNEE,
                                (self.DEPTH_HIP,self.DEPTH_KNEE),self.rep_missing),
            "extension":self._check(extension,lambda v:v>=self.EXTEND_KNEE,lambda v:v<self.EXTEND_KNEE,
                                    self.EXTEND_KNEE,self.rep_missing),
            "cross":self._check(cross,lambda v:v[0]<=self.CROSS_NEAR and v[1]-v[0]>=self.CROSS_MARGIN,
                                lambda v:v[0]>self.CROSS_FAR or (v[0]-v[1]>=self.CROSS_MARGIN and v[1]<=self.CROSS_NEAR),
                                (self.CROSS_NEAR,self.CROSS_FAR,self.CROSS_MARGIN),self.rep_missing)}
        # A shallow knee pull makes elbow-knee proximity ambiguous, not a second error.
        if checks["depth"]["verdict"]!="correct":checks["cross"]["verdict"]="unassessed"
        before=self.errors
        for name,c in checks.items():
            if c["verdict"]=="incorrect":
                self.log_error(self.ERROR_CODES[name],t);self.current_errors.append(self.MESSAGES[name])
            vals=c.pop("values")
            c["range"]=(min(vals),max(vals)) if vals else None
            if name!="cross":c["source"]=mode
        self.counter+=1;self.side_counts[side]+=1
        self.same_side_repeats+=int(self.last_side==side);self.last_side=side
        self._record_rep_quality(before,all(c["verdict"]!="unassessed" for c in checks.values()))
        self.last_rep={"number":self.counter,"side":side,"source":self.source,"duration":t-self.started,
                       "min_hip":self.minimum,"missing":self.rep_missing,"checks":checks,"quality":self.last_rep_quality}
        self._clear_rep();self.stage="ready";self.status="Rep counted - "+self.last_rep_quality

    def tracking_missing(self,t):
        self.current_errors=[];self.details={}
        for h in self.hist.values():
            for q in h.values():q.clear()
        self.pending=dict.fromkeys(self.SIDES,0);self.ready_frames=0
        if self.missing_since is None:self.missing_since=t
        if self.owner is not None:
            self.rep_missing=True;self.samples.append((None,None,None,None,"2D"));self.return_run=0
        if t-self.missing_since>=self.LOSS_GRACE:
            self.discarded+=int(self.owner is not None);self._clear_tracking();self.missing_since=t
        self.status="Pose/legs not reliable - paused";self.last_time=t

    def process(self,landmarks,workout_time,aspect_ratio=1.,world_landmarks=None):
        t=workout_time;self.current_errors=[]
        if self.last_time is not None and t-self.last_time>=self.LOSS_GRACE:
            self.discarded+=int(self.owner is not None);self._clear_tracking()
        self.last_time=t
        if not self._lying(landmarks,aspect_ratio):self.tracking_missing(t);return None
        raw={s:{"2D":self._leg(landmarks,s,aspect_ratio),"3D":self._leg(landmarks,s,aspect_ratio,world_landmarks) if world_landmarks is not None else None} for s in self.SIDES}
        filtered={s:{} for s in self.SIDES}
        for s in self.SIDES:
            for mode,v in raw[s].items():
                q=self.hist[s][mode]
                if v is None or v[1] is None:q.clear();continue
                q.append(v)
                if len(q)==3:filtered[s][mode]=tuple(median(x[j] for x in q) for j in (0,1))
        self.details=raw
        if not any(v is not None for d in raw.values() for v in d.values()):self.tracking_missing(t);return None
        if self.missing_since is not None and t-self.missing_since>=self.LOSS_GRACE:
            self.discarded+=int(self.owner is not None);self._clear_tracking();return None
        self.missing_since=None
        # Prefer world angles where reliable, otherwise use aspect-corrected screen angles.
        best={s:next(((m,filtered[s][m]) for m in ("3D","2D") if m in filtered[s]),None) for s in self.SIDES}
        angle=min((v[1][0] for v in best.values() if v),default=None)
        for s,v in best.items():
            if v and s!=self.owner and v[1][0]>=self.RETURN_HIP:
                self.armed[s]=True
                self.rest[s][v[0]]=v[1][0]
        if self.stage=="waiting":
            self.ready_frames=self.ready_frames+1 if any(self.armed.values()) else 0
            if self.ready_frames<3:return angle
            self.stage="ready";self.status="Ready - alternate knees"
        if self.owner is not None:
            self._sample(landmarks,world_landmarks,aspect_ratio,raw)
            v=filtered[self.owner].get(self.source)
            if v is None:
                self.return_run=0
                if raw[self.owner].get(self.source) is None or raw[self.owner][self.source][1] is None:
                    if self.owner_missing is None:self.owner_missing=t
                    elif t-self.owner_missing>=self.LOSS_GRACE:
                        self.discarded+=1;self._clear_tracking()
                return angle
            self.owner_missing=None
            release=v[0]>=self.RETURN_HIP or (v[0]>=120 and v[0]-self.minimum>=self.RETURN_DELTA)
            self.return_run=self.return_run+1 if release else 0
            if self.return_run>=self.CONFIRM:
                s=self.owner;mode=self.source;released=v[0];self._finish(t)
                self.armed[s]=True;self.rest[s]={mode:released}
                # Start opposite side on the next frames, without double-counting this one.
            else:
                self.status="Active - "+self.owner;return angle
        candidates=[]
        for s,v in best.items():
            eligible=bool(v and self.armed[s] and v[1][0]<=self.START_HIP and v[1][1]<=self.START_KNEE
                          and v[1][0]<=self.rest[s].get(v[0],150.)-18.)
            self.pending[s]=self.pending[s]+1 if eligible else 0
            if self.pending[s]>=self.CONFIRM:candidates.append((v[1][0],s,v[0]))
        if candidates:
            candidates.sort()
            if len(candidates)>1 and candidates[1][0]-candidates[0][0]<12:
                self.status="Alternate one knee at a time";return angle
            _,s,mode=candidates[0];self._clear_rep();self.owner=s;self.source=mode;self.started=t
            self.armed[s]=False;self.pending=dict.fromkeys(self.SIDES,0);self.stage="active";self.status="Active - "+s
            self._sample(landmarks,world_landmarks,aspect_ratio,raw)
        elif not self.current_errors:self.status="Ready - alternate knees"
        return angle
