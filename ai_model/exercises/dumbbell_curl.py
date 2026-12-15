import time
import math
from collections import deque
from statistics import median
from utils import calculate_angle
from .base import BaseExercise


class DumbbellCurl(BaseExercise):
    """Двуручное сгибание: один цикл подъёма и опускания = одно повторение.

    Ракурс сбоку под углом, обе руки видны. Подсчёт независим от диагностики.
    Счётчик использует 2D и резервный 3D с индивидуальным эталоном.
    Амплитуда оценивается независимо для каждой руки.
    """
    VERSION = "dumbbellcurl-technique-v7"
    SIDES = {"left": (11, 13, 15, 23), "right": (12, 14, 16, 24)}
    VISIBILITY = .35
    TECH_VISIBILITY = .45
    START_ANGLE = 140.0
    MIN_ATTEMPT = 135.0
    TARGET_ANGLE = 70.0
    WORLD_TARGET_MAX = 90.0
    WORLD_MIN_EXCURSION = 55.0
    # A small camera-dependent tolerance requires simultaneous 2D evidence.
    WORLD_TOLERANCE_MAX = 98.0
    WORLD_TOLERANCE_EXCURSION = 48.0
    TOLERANCE_2D_MAX = 25.0
    # Supplementary tolerance: paired raw 2D evidence at a measured 3D peak.
    CORROBORATED_3D_MAX = 95.0
    CORROBORATED_EXCURSION = 45.0
    CORROBORATED_2D_MAX = 40.0
    REST_ANGLE = 160.0
    REST_SEC = .25
    REST_SPREAD = 7.0
    REST_DRIFT = 6.0
    SYNC_SEC = .25
    SYNC_DIFF = 28.0
    SYNC_ACTIVE = 30.0
    SYNC_STILL = 15.0
    RETURN_ANGLE = 150.0
    READY_ANGLE = 155.0
    ELBOW_LIMIT = 30.0
    WORLD_START_DROP = 25.0
    WORLD_RETURN_DROP = 12.0
    WORLD_ATTEMPT_DROP = 25.0
    PEAK_GAP_FRAMES = 3
    PEAK_GAP_MARGIN = 12.0
    MIN_DURATION = .25
    LOSS_GRACE = .8
    PARTIAL_GRACE = 1.5
    CONFIRM = 2
    TECH_RUN = 3
    COVERAGE = .60
    ERROR_CODES = {"depth": "curl_not_high_enough", "elbows": "elbows_flared", "sync": "curl_asymmetry"}
    MESSAGES = {"depth": "Curl both arms higher", "elbows": "Keep elbows close to body", "sync": "Curl both arms together"}

    def __init__(self):
        super().__init__()
        self.correct_counter = 0
        self.discarded = 0
        self.last_rep = None
        self.last_debug_state = None
        self.last_debug_time = -2.0
        self._clear_tracking()

    def reset(self):
        self.__init__()

    def _clear_tracking(self):
        self.stage = "waiting"
        self.status = "Stand still with both arms down"
        self.details = {}
        self.torso_tilt = None
        self.torso_reference = None
        self.calibration = deque(maxlen=5)
        self.history = {s: deque(maxlen=3) for s in self.SIDES}
        self.last_time = None
        self.invalid_since = None
        self.partial_since = None
        self.pending = 0
        self.pending_side = None
        self.modes = {s:None for s in self.SIDES}
        self.world_history = {s:deque(maxlen=3) for s in self.SIDES}
        self.world_rest = {s:deque(maxlen=30) for s in self.SIDES}
        self.rest_since = None
        self.world_reference = {s:None for s in self.SIDES}
        self.current_errors = []
        self.pre_samples = deque(maxlen=18)
        self._clear_rep()

    def _clear_rep(self):
        self.rep_started = None
        self.samples = []
        self.rep_missing = False
        self.owner = None
        self.owner_missing_since = None
        self.tech_history = {s: deque(maxlen=3) for s in self.SIDES}

    def _discard(self):
        if self.stage == "active":
            self.discarded += 1
        self._clear_tracking()

    @staticmethod
    def _angle(a, b):
        norm = math.hypot(*a) * math.hypot(*b)
        if norm <= 1e-9:
            return None
        return math.degrees(math.acos(max(-1., min(1., sum(x*y for x,y in zip(a,b))/norm))))

    @classmethod
    def _point(cls, landmarks, idx, aspect, visibility):
        p = landmarks[idx] if idx < len(landmarks) else None
        if p is None or not (math.isfinite(p.x) and math.isfinite(p.y)
                and 0 <= p.x <= 1 and 0 <= p.y <= 1
                and (getattr(p, "visibility", 0) or 0) >= visibility):
            return None
        return (p.x*aspect, p.y)

    def _measure(self, landmarks, aspect, world_landmarks=None):
        def sub(a,b):
            return tuple(x-y for x,y in zip(a,b))
        def world(i):
            if world_landmarks is None or i>=len(world_landmarks):
                return None
            p=world_landmarks[i]
            if p is None or self._point(landmarks,i,aspect,self.VISIBILITY) is None:
                return None
            v=(p.x,p.y,p.z)
            return v if all(math.isfinite(x) for x in v) else None
        rows, torsos = {}, []
        for side, (si, ei, wi, hi) in self.SIDES.items():
            sh, el, wr = [self._point(landmarks, i, aspect, self.VISIBILITY) for i in (si,ei,wi)]
            s, e, h = [self._point(landmarks, i, aspect, self.TECH_VISIBILITY) for i in (si,ei,hi)]
            torso = sub(h,s) if s is not None and h is not None else None
            if torso is not None and math.hypot(*torso) >= .04 and torso[1]>0:
                torsos.append(torso)
            else:
                torso = None
            elbow = None if torso is None or e is None or s is None or math.dist(s,e)<.018 else self._angle(sub(e,s),torso)
            row = {"angle":None,"angle3d":None,"elbow":elbow,"down":False,"mode":None}
            if all(p is not None for p in (sh,el,wr)):
                upper,fore=sub(sh,el),sub(wr,el)
                a,b=math.hypot(*upper),math.hypot(*fore)
                ws,we,ww=[world(i) for i in (si,ei,wi)]
                if all(p is not None for p in (ws,we,ww)):
                    u,f=sub(ws,we),sub(ww,we)
                    aa,bb=math.hypot(*u),math.hypot(*f)
                    if min(aa,bb)>=.06 and .35<=aa/bb<=2.8:
                        row["angle3d"]=self._angle(u,f)
                if min(a,b)>=.018 and .25<=a/b<=4:
                    row.update(angle=self._angle(upper,fore),mode="2D")
                row["down"]=wr[1]>el[1] and el[1]>sh[1]
            if row["angle"] is not None or row["angle3d"] is not None or elbow is not None:
                rows[side]=row
        tilt = None
        if len(torsos)==2:
            dx,dy=(sum(t[i] for t in torsos)/2 for i in (0,1))
            if math.hypot(dx,dy)>=.04:
                tilt=math.degrees(math.atan2(dx,dy))
        return rows,tilt

    def tracking_missing(self, workout_time, reason="Pose missing"):
        self.current_errors = []
        self.details = {}
        self.torso_tilt = None
        self.pending = 0
        self.pending_side = None
        self.calibration.clear()
        self.rest_since = None
        for hist in (*self.history.values(), *self.tech_history.values(), *self.world_history.values(), *self.world_rest.values()):
            hist.clear()
        if self.stage == "active":
            self.samples.append({})
            self.rep_missing = True
        elif self.stage == "ready":
            self.pre_samples.append({})
        if self.invalid_since is None:
            self.invalid_since = workout_time
        if (workout_time-self.invalid_since >= self.LOSS_GRACE or
                self.last_time is not None and workout_time-self.last_time >= self.LOSS_GRACE):
            self._discard()
            self.invalid_since = workout_time
        self.status = reason + " - paused"

    def _sample(self, filtered, rows, tilt, now):
        sample = {"angle_"+s:filtered.get(s) for s in self.SIDES}
        sample["time"] = now
        for s in self.SIDES:
            sample["raw_"+s]=rows.get(s,{}).get("angle")
            sample["mode_"+s]=rows.get(s,{}).get("mode")
            sample["raw3d_"+s]=rows.get(s,{}).get("angle3d")
            hist=self.world_history[s]
            sample["angle3d_"+s]=median(hist) if len(hist)==3 else None
        for name, hist in self.tech_history.items():
            raw = rows.get(name,{}).get("elbow")
            if raw is None:
                hist.clear()
            else:
                hist.append(raw)
            sample["elbow_"+name] = median(hist) if len(hist)==3 else None
        self.samples.append(sample)

    def _peak_observed(self, side, valid):
        # A short missing interval away from a measured peak must not
        # invalidate the whole repetition. Never infer a hidden peak.
        raw=[r.get("raw3d_"+side) for r in self.samples]
        if all(v is not None for v in raw):
            return True
        if not valid:
            return False
        peak=min(valid)
        i=0
        while i<len(raw):
            if raw[i] is not None:
                i+=1
                continue
            start=i
            while i<len(raw) and raw[i] is None:
                i+=1
            if (i-start>self.PEAK_GAP_FRAMES or start==0 or i==len(raw)
                    or min(raw[start-1],raw[i])<peak+self.PEAK_GAP_MARGIN):
                return False
        return True

    def _stats(self, key, limit, low=False):
        values = [row.get(key) for row in self.samples]
        valid = [v for v in values if v is not None]
        run = longest = 0
        for v in values:
            hit = v is not None and (v <= limit if low else v > limit)
            run = run+1 if hit else 0
            longest = max(longest,run)
        enough = len(valid)>=3 and len(valid)>=self.COVERAGE*len(values)
        # Для амплитуды подтверждённое достижение цели достаточно; пропуск
        # кадров не доказывает недоподъём. Для локтей устойчивое нарушение
        # можно зарегистрировать даже при частичном покрытии.
        if low:
            side=key.removeprefix("angle_")
            # Отсутствие второй руки не отменяет измерения первой.
            # Не штрафуем за недоподъём, если у этой руки потеряны кадры
            # или изменился источник угла: верхняя фаза могла быть скрыта.
            raw_complete=all(row.get("raw_"+side) is not None for row in self.samples)
            modes={row.get("mode_"+side) for row in self.samples if row.get("mode_"+side) is not None}
            verdict = "correct" if longest>=2 else "incorrect" if enough and raw_complete and len(modes)==1 else "unassessed"
        else:
            verdict = "incorrect" if longest>=self.TECH_RUN else "correct" if enough else "unassessed"
        return {"value": (min(valid) if low else max(valid)) if valid else None,
                "valid":len(valid), "frames":len(values), "run":longest,
                "limit":limit, "verdict":verdict}

    def _depth(self, side):
        two=self._stats("angle_"+side,self.TARGET_ANGLE,True)
        ref=self.world_reference[side]
        limit=min(self.WORLD_TARGET_MAX,ref-self.WORLD_MIN_EXCURSION) if ref is not None else None
        values=[row.get("angle3d_"+side) for row in self.samples]
        valid=[v for v in values if v is not None]
        run=longest=0
        for v in values:
            run=run+1 if v is not None and limit is not None and v<=limit else 0
            longest=max(longest,run)
        # Never relax an absent or clearly shallow hand on 3D alone.
        # Both signals must confirm the same frames, not unrelated minima.
        tolerance_limit=min(self.WORLD_TOLERANCE_MAX,ref-self.WORLD_TOLERANCE_EXCURSION) if ref is not None else None
        tolerance_run=tolerance_longest=0
        for row,v in zip(self.samples,values):
            v2=row.get("angle_"+side)
            raw2=row.get("raw_"+side)
            raw3=row.get("raw3d_"+side)
            hit=(tolerance_limit is not None and v is not None and raw3 is not None
                 and max(v,raw3)<=tolerance_limit and v2 is not None and raw2 is not None
                 and max(v2,raw2)<=self.TOLERANCE_2D_MAX)
            tolerance_run=tolerance_run+1 if hit else 0
            tolerance_longest=max(tolerance_longest,tolerance_run)
        # Raw 2D may be present for a short time while its median is warming up.
        # Require two consecutive paired frames, including a filtered 3D angle,
        # rather than accepting unrelated minima or a single-frame spike.
        corroborated_limit=min(self.CORROBORATED_3D_MAX,ref-self.CORROBORATED_EXCURSION) if ref is not None else None
        corroborated_run=corroborated_longest=0
        for row,v in zip(self.samples,values):
            raw2=row.get("raw_"+side)
            raw3=row.get("raw3d_"+side)
            hit=(corroborated_limit is not None and v is not None and raw3 is not None
                 and max(v,raw3)<=corroborated_limit and raw2 is not None
                 and raw2<=self.CORROBORATED_2D_MAX)
            corroborated_run=corroborated_run+1 if hit else 0
            corroborated_longest=max(corroborated_longest,corroborated_run)
        complete=self._peak_observed(side,valid)
        enough=len(valid)>=3 and len(valid)>=self.COVERAGE*len(values)
        corroborated_used=longest<2 and tolerance_longest<2 and corroborated_longest>=2
        tolerance_used=longest<2 and (tolerance_longest>=2 or corroborated_used)
        if limit is not None and (longest>=2 or tolerance_used or enough):
            verdict="correct" if longest>=2 or tolerance_used else "incorrect" if complete else "unassessed"
            result={"value":min(valid),"valid":len(valid),"frames":len(values),"run":longest,
                    "limit":limit,"verdict":verdict,"source":"3D"}
        else:
            result=dict(two,source="2D")
        result.update(angle2d_min=two["value"],angle3d_min=min(valid) if valid else None,
                      reference3d=ref,limit3d=limit,valid3d=len(valid),run3d=longest,
                      excursion3d=ref-min(valid) if ref is not None and valid else None,
                      tolerance_limit3d=tolerance_limit,tolerance_run=tolerance_longest,
                      tolerance_used=tolerance_used,corroborated_limit3d=corroborated_limit,
                      corroborated_run=corroborated_longest,corroborated_used=corroborated_used)
        return result

    def _sync(self):
        # Compare both arms in the same frame and relative to their own rest
        # angle. A missing arm is not a stationary arm.
        paired=0
        peak={s:0.0 for s in self.SIDES}
        run_start=previous=None
        longest=0.0
        max_diff=0.0
        leading=None
        for row in self.samples:
            t=row.get("time")
            drops={}
            if all(self.world_reference[s] is not None for s in self.SIDES):
                for s in self.SIDES:
                    raw=row.get("raw3d_"+s); v=row.get("angle3d_"+s)
                    if raw is not None and v is not None:
                        drops[s]=max(0.,self.world_reference[s]-max(raw,v))
            else:
                # Use the 2D fallback only with paired filtered and raw angles.
                for s in self.SIDES:
                    raw=row.get("raw_"+s); v=row.get("angle_"+s)
                    if raw is not None and v is not None:
                        drops[s]=max(0.,180.-max(raw,v))
            if len(drops)!=2 or t is None:
                run_start=previous=leading=None
                continue
            paired+=1
            for s in self.SIDES: peak[s]=max(peak[s],drops[s])
            diff=abs(drops["left"]-drops["right"])
            max_diff=max(max_diff,diff)
            leader=max(drops,key=drops.get)
            hit=max(drops.values())>=self.SYNC_ACTIVE and diff>=self.SYNC_DIFF
            if hit:
                if run_start is None or previous is None or t-previous>.12 or leading!=leader:
                    run_start=t
                longest=max(longest,t-run_start)
                leading=leader
            else:
                run_start=leading=None
            previous=t
        bad=longest>=self.SYNC_SEC
        enough=paired>=3 and paired>=self.COVERAGE*len(self.samples)
        stationary=[s for s in self.SIDES if bad and enough and peak[s]<=self.SYNC_STILL
                    and peak[next(k for k in self.SIDES if k!=s)]>=self.SYNC_ACTIVE]
        return {"value":max_diff if paired else None,"valid":paired,"frames":len(self.samples),
                "limit":self.SYNC_DIFF,"duration":longest,"duration_limit":self.SYNC_SEC,
                "excursion":peak,"stationary":stationary,
                "verdict":"incorrect" if bad else "correct" if enough else "unassessed"}

    def _finish(self, now):
        duration = now-self.rep_started
        mins = [row.get("angle_"+s) for row in self.samples for s in self.SIDES]
        world_attempt=any(self.world_reference[s] is not None and v is not None
                          and self.world_reference[s]-v>=self.WORLD_ATTEMPT_DROP
                          for s in self.SIDES for v in (r.get("angle3d_"+s) for r in self.samples))
        if duration < self.MIN_DURATION or not (world_attempt or any(v is not None and v<=self.MIN_ATTEMPT for v in mins)):
            self.discarded += 1
            self.status = "Movement too short or small - ignored"
        else:
            self.counter += 1
            checks = {"depth_"+s:self._depth(s) for s in self.SIDES}
            checks.update({"elbow_"+s:self._stats("elbow_"+s,self.ELBOW_LIMIT) for s in self.SIDES})
            checks["sync"]=self._sync()
            before = self.errors
            # The stationary hand is already explained by the sync violation.
            # Retain a separate depth error only for a moving hand that was shallow.
            depth_keys=tuple("depth_"+s for s in self.SIDES if s not in checks["sync"]["stationary"])
            for group, keys in (("sync",("sync",)),("depth",depth_keys),("elbows",("elbow_left","elbow_right"))):
                if any(checks[k]["verdict"]=="incorrect" for k in keys):
                    self.log_error(self.ERROR_CODES[group],now)
                    self.current_errors.append(self.MESSAGES[group])
            if all(checks[k]["verdict"]=="correct" for k in ("depth_left","depth_right")):
                self.correct_counter += 1
            self._record_rep_quality(before,all(v["verdict"]=="correct" for v in checks.values()))
            self.last_rep = {"number":self.counter,"duration":duration,"missing":self.rep_missing,
                             "checks":checks,"quality":self.last_rep_quality,"owner":self.owner}
            self.status = "Rep counted - " + self.last_rep_quality
        self.stage = "ready"
        self.pending = 0
        self.pending_side = None
        self.pre_samples.clear()
        self.rest_since=None
        for hist in self.world_rest.values(): hist.clear()
        self._clear_rep()

    def process(self, landmarks, workout_time, aspect_ratio=1.0, world_landmarks=None):
        self.current_errors=[]
        if self.last_time is not None and not 0<=workout_time-self.last_time<self.LOSS_GRACE:
            self._discard()
        if self.invalid_since is not None and workout_time-self.invalid_since>=self.LOSS_GRACE:
            self._discard()
        rows,tilt=self._measure(landmarks,aspect_ratio,world_landmarks)
        visible={s:r for s,r in rows.items() if r["angle"] is not None}
        world_visible={s:r for s,r in rows.items() if r["angle3d"] is not None}
        if not visible and not world_visible:
            self.tracking_missing(workout_time,"Arms not reliable")
            return None
        self.details,self.torso_tilt=rows,tilt
        self.last_time,self.invalid_since=workout_time,None
        filtered={}
        for s,hist in self.history.items():
            mode=visible.get(s,{}).get("mode")
            if mode!=self.modes[s] or s not in visible:
                hist.clear()
            self.modes[s]=mode
            if s in visible:
                hist.append(visible[s]["angle"])
                if len(hist)==3:
                    filtered[s]=median(hist)
        for s,hist in self.world_history.items():
            v=rows.get(s,{}).get("angle3d")
            if v is None:
                hist.clear()
            else:
                hist.append(v)
        angle=min(filtered.values()) if filtered else None
        wf={s:median(h) for s,h in self.world_history.items() if len(h)==3}
        def down2(s,limit):
            return (s in filtered and min(filtered[s],visible[s]["angle"])>=limit
                    and visible[s]["down"])
        def world_drop(s):
            ref=self.world_reference[s]
            if ref is None or s not in wf or s not in world_visible:
                return None
            return ref-max(wf[s],world_visible[s]["angle3d"])
        def down(s,limit):
            if s in visible:
                return down2(s,limit) and (world_drop(s) is None or world_drop(s)<self.WORLD_START_DROP)
            ref=self.world_reference[s]
            return (ref is not None and s in wf and s in world_visible
                    and world_visible[s]["down"]
                    and min(wf[s],world_visible[s]["angle3d"])>=ref-self.WORLD_RETURN_DROP)
        def starting(s):
            return (s in filtered and max(filtered[s],visible[s]["angle"])<self.START_ANGLE
                    or world_drop(s) is not None and world_drop(s)>=self.WORLD_START_DROP)
        tracked=set(visible)|{s for s in world_visible if self.world_reference[s] is not None}
        if self.stage in ("waiting","ready"):
            # Update both references only in an actually stable bilateral rest.
            # A brief near-straight frame on the way up/down must not lower them.
            rest=all(down2(s,self.REST_ANGLE) and s in world_visible
                     and world_visible[s]["angle3d"]>=120
                     and (self.world_reference[s] is None or
                          world_visible[s]["angle3d"]>=self.world_reference[s]-self.REST_DRIFT)
                     for s in self.SIDES) and not any(starting(s) for s in self.SIDES)
            if rest:
                if self.rest_since is None: self.rest_since=workout_time
                for s in self.SIDES: self.world_rest[s].append(world_visible[s]["angle3d"])
                if (workout_time-self.rest_since>=self.REST_SEC
                        and all(len(h)>=5 and max(h)-min(h)<=self.REST_SPREAD for h in self.world_rest.values())):
                    for s,h in self.world_rest.items(): self.world_reference[s]=median(h)
            else:
                self.rest_since=None
                for h in self.world_rest.values(): h.clear()
        if self.stage=="waiting":
            eligible=(len(visible)==2 and all(down2(s,self.READY_ANGLE) for s in self.SIDES)
                      and (len(world_visible)!=2 or all(self.world_reference[s] is not None for s in self.SIDES))
                      and tilt is not None and abs(tilt)<=25)
            if eligible:
                self.calibration.append(tilt)
                if len(self.calibration)==5 and max(self.calibration)-min(self.calibration)<=5:
                    self.torso_reference=median(self.calibration)
                    self.stage="ready"
                    self.status="Ready - curl both arms"
            else:
                self.calibration.clear()
            return angle
        if self.stage=="ready":
            candidates=[s for s in self.SIDES if starting(s)]
            side=self.pending_side if self.pending_side in candidates else min(candidates,key=lambda s: filtered.get(s,180-(world_drop(s) or 0))) if candidates else None
            # Keep recent motion frames, not stationary time. Start buffering
            # before confirmation, including 3D-only motion and filter warmup.
            raw_motion=any((s in visible and visible[s]["angle"]<self.START_ANGLE)
                           or (s in world_visible and self.world_reference[s] is not None
                               and self.world_reference[s]-world_visible[s]["angle3d"]>=15)
                           for s in self.SIDES)
            if raw_motion or self.pre_samples and not all(down(s,self.RETURN_ANGLE) for s in tracked):
                self._sample(filtered,rows,tilt,workout_time)
                self.pre_samples.append(self.samples.pop())
            elif not candidates:
                self.pre_samples.clear()
            self.pending=self.pending+1 if side is not None and side==self.pending_side else int(side is not None)
            self.pending_side=side
            if self.pending<self.CONFIRM:
                self.status="Ready - curl both arms" if len(visible)==2 else "Ready - one arm visible"
                return angle
            self.stage="active"
            self.rest_since=None
            for h in self.world_rest.values(): h.clear()
            pre=list(self.pre_samples)
            self.pre_samples.clear()
            self._clear_rep()
            # Last buffered frame is sampled in active below; avoid duplication.
            self.samples.extend(pre[:-1])
            self.rep_started=workout_time
            self.owner=side
            self.pending=0
            self.pending_side=None
        if self.stage=="active":
            self.rep_missing |= len(tracked)<2 or len(visible)<2
            self._sample(filtered,rows,tilt,workout_time)
            if self.owner not in tracked:
                if self.owner_missing_since is None:
                    self.owner_missing_since=workout_time
                if workout_time-self.owner_missing_since>=self.LOSS_GRACE:
                    self._discard()
                    self.status="Tracking arm lost - recalibrate"
                    return None
            else:
                self.owner_missing_since=None
            # Не переключаем руку-владельца внутри одного повторения.
            # Если вторая рука видна и ещё согнута, ждём её возврата.
            straight=down(self.owner,self.RETURN_ANGLE) and all(down(s,self.RETURN_ANGLE) for s in tracked)
            self.status="Curl - then lower both arms"
            self.pending=self.pending+1 if straight else 0
            if self.pending>=self.CONFIRM:
                self._finish(workout_time)
        return angle
