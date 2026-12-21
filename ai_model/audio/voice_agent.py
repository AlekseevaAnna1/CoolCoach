"""Голосовой слой: читает FrameUpdate, не меняет состояние упражнения."""
from collections import Counter, deque
from copy import deepcopy
import io
import hashlib
import json
import os
import random
import threading
import tempfile
import time
from pathlib import Path
from .phrases import CAMERA, COMMON, ERROR_PHRASES, ERROR_LABELS, clip_path
from .fish_tts import synthesize
from agents import llm_agent



# Общая история для последовательных тренировок в одном процессе.
# Приветствие дополнительно запоминаем между запусками в системной temp-папке.
# pygame.mixer.music is process-global, not per _Player.
_audio_gate = threading.Lock()
_audio_finished_at = float('-inf')
VERSION = 'coach-voice-v23-revlunge-fix'
_LIVE_RESERVE = 5.0  # bounded priority for a relevant in-flight correction
_LOSS_NOTICE_DELAY = 4.0
_LOSS_NEUTRAL_TEXT = 'Проверь, что всё тело видно.'
_DYNAMIC_TTL = 12.0
_IDLE_TTL = 6.0
_AUDIO_GAP = 2.0  # real silence after every clip, including live LLM audio
_HOLD_PRAISE = 'длительное правильное удержание'
_HOLD_FIRST = 5
_HOLD_NEXT = 15
_HOLD_STEP = 15
_BALANCE = 'баланс сторон'
_BALANCE_HOLD_GAP = 20
_BALANCE_HOLD_REPEAT = 15
_BALANCE_REP_RUN = 3
_BALANCE_COOLDOWN = 12
_REP_WARNING_GAP = 3.0
_REP_ERROR_COOLDOWN = 6.0
_REP_WARNING_EXPIRY = 6.0


def _final_budget():
    try:
        return max(30.0, min(180.0, float(os.getenv('COACH_FINAL_TIMEOUT', '75'))))
    except (ValueError, TypeError):
        return 75.0

_phrase_lock = threading.Lock()
_last_phrase = {}
_start_cache = Path(tempfile.gettempdir()) / (
    'coolcoach_start_' + hashlib.sha256(str(Path(__file__).resolve()).encode('utf-8')).hexdigest()[:16] + '.txt'
)


def _pick_phrase(group, key, available):
    if not available:
        return None
    identity = (group, key)
    last = _last_phrase.get(identity)
    if last is None and identity == ('common', 'start'):
        try:
            last = _start_cache.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeError):
            pass
    options = [p for p in available if p.name != last] or available
    return random.choice(options)


def _remember_phrase(group, key, path):
    identity = (group, key)
    _last_phrase[identity] = path.name
    if identity == ('common', 'start'):
        try:
            _start_cache.write_text(path.name, encoding='utf-8')
        except OSError:
            # Недоступность временной папки не должна останавливать тренировку.
            pass


def _play_finish_clip(player):
    available = [clip_path('common', 'finish', i, text)
                 for i, text in enumerate(COMMON['finish'])]
    available = [p for p in available if p.is_file() and p.stat().st_size > 0]
    with _phrase_lock:
        path = _pick_phrase('common', 'finish', available)
        if path is not None and player.play_when_ready(path, 4):
            _remember_phrase('common', 'finish', path)
            print(f'[Voice] common/finish: {path.name}', flush=True)
            return True
    return False


def _errors(result):
    return Counter({r['error_type']:r['error_count'] for r in result.get('session_errors',[])})


def _quality(result):
    keys=('good_seconds','bad_seconds','unassessed_seconds') if result.get('result_type')=='duration' else ('correct_reps','incorrect_reps','unassessed_reps')
    return tuple(float(result.get(k,0)) for k in keys)


def _delta_quality(new,old):
    return tuple(max(0,a-b) for a,b in zip(_quality(new),_quality(old)))


def _public_stats(result):
    # Не отправляем кадры, координаты тела, ID сессии или персональные данные.
    keys=('exercise_name','result_type','duration_sec','total_reps','correct_reps','incorrect_reps',
          'unassessed_reps','hold_seconds','good_seconds','bad_seconds','unassessed_seconds',
          'longest_hold','longest_correct_hold','side_counts','side_seconds','mode','same_side_repeats')
    stats={k:result[k] for k in keys if k in result}
    stats['error_registrations']={ERROR_LABELS.get(k,k):v for k,v in _errors(result).items()}
    if 'total_reps' in stats:
        stats['pending_assessment']=max(0,stats['total_reps']-sum(stats.get(k,0) for k in ('correct_reps','incorrect_reps','unassessed_reps')))
    if 'side_seconds' in stats:
        stats['side_seconds_meaning']='время удержания на каждой опорной стороне'
    if 'side_counts' in stats:
        stats['side_counts_meaning']={3:'передняя нога',8:'нога, шагающая назад',12:'поднятая рука'}.get(result.get('exercise_id'),'сторона')
    return stats


def _interval(result,previous):
    a,b,c=_delta_quality(result,previous)
    codes=_errors(result)-_errors(previous)
    return {'correct':round(a,2),'incorrect':round(b,2),'unassessed':round(c,2),
            'error_registrations':{ERROR_LABELS.get(k,k):v for k,v in codes.items()},
            'elapsed_sec':round(max(0,result.get('duration_sec',0)-previous.get('duration_sec',0)),2),
            'unit':'seconds' if result.get('result_type')=='duration' else 'repetitions'}


def _signal(result,previous,earlier):
    recent=_interval(result,previous)
    good,bad,unknown=recent['correct'],recent['incorrect'],recent['unassessed']
    assessed=good+bad
    reasons=[]
    if max(recent['error_registrations'].values(),default=0)>=3:
        reasons.append('повторяющаяся ошибка в последнем интервале')
    if earlier and assessed>=3 and earlier['correct']+earlier['incorrect']>=3:
        old=earlier['correct']/(earlier['correct']+earlier['incorrect'])
        change=good/assessed-old
        if abs(change)>=.30:
            reasons.append('доля правильной оценённой техники выросла' if change>0 else 'доля правильной оценённой техники снизилась')
    key='side_seconds' if 'side_seconds' in result else 'side_counts'
    sides=result.get(key,{})
    if result.get('exercise_id') in (3,7,8,12) and 'left' in sides and 'right' in sides:
        left,right=sides['left'],sides['right']
        old=previous.get(key,{})
        delta=max(0,left-old.get('left',0))+max(0,right-old.get('right',0))
        minimum=10 if key=='side_seconds' else 3
        if delta>=minimum and abs(left-right)>=minimum and abs(left-right)>=.35*(left+right):
            reasons.append('заметная разница между сторонами; не требуй немедленной смены')
    return reasons,recent


class _Player:
    """Exclusive process-wide playback with a pause after actual audio end."""
    def __init__(self):
        self.lock=threading.Lock()
        self.stop=threading.Event()
        self.busy=False
        self.thread=None
        self.completed=False

    def play(self,data,*,gap=_AUDIO_GAP,kind="coach",on_started=None):
        with self.lock:
            if self.stop.is_set() or self.busy: return False
            if not _audio_gate.acquire(blocking=False): return False
            if time.monotonic()-_audio_finished_at < gap:
                _audio_gate.release()
                return False
            self.busy=True
            self.completed=False
            self.thread=threading.Thread(target=self._run,args=(data,on_started),daemon=True)
            try:
                self.thread.start()
            except Exception:
                self.busy=False
                self.thread=None
                _audio_gate.release()
                raise
            return True

    def play_when_ready(self,data,seconds=4,*,kind="coach",on_started=None):
        # Only used on finish, never block the camera loop.
        deadline=time.monotonic()+seconds
        while not self.stop.is_set():
            if self.play(data,kind=kind,on_started=on_started): return True
            if time.monotonic()>=deadline: return False
            self.stop.wait(.03)
        return False

    def _run(self,data,on_started=None):
        global _audio_finished_at
        pygame=None
        played=False
        completed=False
        try:
            import pygame
            if self.stop.is_set(): return
            if not pygame.mixer.get_init(): pygame.mixer.init()
            if self.stop.is_set(): return
            if isinstance(data,Path): pygame.mixer.music.load(str(data))
            else: pygame.mixer.music.load(io.BytesIO(data),'mp3')
            pygame.mixer.music.play()
            played=True
            print("[Voice] Playback started",flush=True)
            if on_started is not None: on_started()
            while pygame.mixer.music.get_busy() and not self.stop.wait(.03): pass
            completed=not self.stop.is_set()
        except Exception as exc:
            print('[Voice] Playback:',type(exc).__name__,flush=True)
        finally:
            try:
                if pygame is not None and pygame.mixer.get_init():
                    pygame.mixer.music.stop(); pygame.mixer.music.unload()
            except Exception: pass
            with self.lock:
                _audio_finished_at=time.monotonic()
                if played:
                    print("[Voice] Playback interrupted" if self.stop.is_set() else "[Voice] Playback ended",flush=True)
                self.completed=completed
                self.busy=False
                _audio_gate.release()

    def close(self):
        self.stop.set()
        with self.lock: thread=self.thread
        if thread: thread.join(3)

    def wait(self,seconds=30):
        with self.lock: thread=self.thread
        if thread: thread.join(seconds)


def _final_comment(payload, deadline):
    """One bounded retry for network failures, only for the actual final report."""
    for attempt in range(2):
        remaining=deadline-time.monotonic()
        # Reserve time for speech, but allow the final LLM more time than mid-session.
        timeout=min(12.0,remaining-10.0)
        if timeout<2.0:
            raise TimeoutError('Недостаточно времени для запроса LLM')
        try:
            return llm_agent.get_comment(payload,allow_fallback=False,request_timeout=timeout,repair=bool(attempt))
        except Exception as exc:
            if attempt or (type(exc).__name__ not in ('APITimeoutError','APIConnectionError','RateLimitError','InternalServerError') and not isinstance(exc,ValueError)) or deadline-time.monotonic()<12:
                raise
            print('[Coach] RouterAI: повторная попытка итогового запроса после',type(exc).__name__,flush=True)


def _final_audio(text, deadline):
    # Retry the same actual LLM text, never replace it with a prerecorded report.
    for attempt in range(2):
        remaining=deadline-time.monotonic()
        if remaining<1:
            raise TimeoutError('Истёк срок подготовки итогового аудио')
        started=time.monotonic()
        try:
            # requests timeouts are socket timeouts; the outer deadline bounds the wait.
            data=synthesize(text,timeout=(min(4,remaining),min(30,remaining)))
            print(f'[Timing] Fish Audio (final): {time.monotonic()-started:.2f} s',flush=True)
            return data
        except Exception as exc:
            transient=type(exc).__name__ in ('ReadTimeout','ConnectTimeout','Timeout','ConnectionError','ChunkedEncodingError')
            if not transient:
                transient=any(f'HTTP {n}' in str(exc) for n in (429,500,502,503,504))
            if attempt or not transient or deadline-time.monotonic()<3:
                raise
            print('[Coach] Fish Audio: повторная попытка итогового синтеза после',type(exc).__name__,flush=True)


class VoiceCoach:
    def __init__(self,exercise_id,*,player_factory=None,on_summary_event=None):
        self.exercise_id=int(exercise_id)
        self._player_factory=player_factory or _Player
        self._on_summary_event=on_summary_event
        self.player=self._player_factory()
        self.closed=threading.Event()
        self.last_spoken=-100.0
        self.last_error={}
        self.rep_error_pending={}
        self.last_result={}
        self.baseline={}
        self.previous_interval=None
        self.last_check=-20.0
        self.last_activity=-100.0
        self.events=deque(maxlen=10)
        self.first_events=[]
        self.event_count=0
        self.event_base={}
        self.last_prepare=-100.0
        self.preview_count=0
        self.prepared=None
        self.preparing_key=None
        self.preparing_done=None
        self.preparing=False
        self.dynamic_started=-100.0
        self.dynamic_busy=False
        self.inflight_error=None
        self.inflight_context=None
        self.ready_dynamic=None
        self.first_interval=None
        self.latest_codes=set()
        self.dynamic_count=0
        # Лимит промежуточных запросов; отдельный итог не входит в лимит.
        try:
            self.dynamic_limit=max(0,min(60,int(os.getenv('COACH_MAX_DYNAMIC','8'))))
        except ValueError:
            self.dynamic_limit=8
        self.history=deque(maxlen=3)
        self.last_comment_result=None
        self.numeric_anchor={}
        self.numeric_previous=None
        self.error_streaks={}
        self.streak_warned={}
        self.last_streak_request=-100.0
        self.detected=False
        self.now=0.0
        self.lock=threading.Lock()
        self.clean_run=0
        self.clean_streak=0
        self.longest_correct_reps=0
        self.longest_same_side_run=0
        self.order_epoch=0
        self.pose_goal=None
        self.pose_since=None
        self.pose_requested=False
        self.pose_last_request=-100.0
        self.pose_epoch=0
        self.pose_was_guided=False
        self.pose_fixed_pending=False
        self.pose_guidance_pending=False
        self.pose_valid_since=None
        self.pose_requests=0
        self.pose_request_limit=2
        self.hold_praise_mark=0
        self.hold_epoch=0
        self.hold_praise_last_request=-100.0
        # Side counts are monotonic session measurements, independent of technique quality.
        self.balance_side=None
        self.balance_run=0
        self.balance_epoch=0
        self.balance_spoken=0
        self.balance_last_request=-100.0
        self.superman_order_at=-100.0
        self.reverse_order_at=-100.0
        self.last_praise=0.0
        self.had_error=False
        self.pending_correction=False
        self.last_quality_clean=False
        self.lost_since=None
        self.loss_said=False
        self.initial_said=False
        self.start_said=False
        self.missing_notice=False

    def __enter__(self): return self
    def __exit__(self,*exc): self.close()

    def _lateral_moving(self):
        name=str(self.last_result.get('exercise_name','')).casefold()
        lateral=('разведение гантел' in name or 'lateral raise' in name or 'lateralraise' in name)
        return lateral and self.last_result.get('stage') in ('going_up','front','side')

    def _legraise_unready(self):
        if self.exercise_id != 11:
            return False
        result = self.last_result
        # A counted height alone is not a completed technique assessment.
        return (result.get('stage') in ('going_up','up','waiting','calibrating')
                or result.get('total_reps',0) > sum(_quality(result)))

    def _pose_instruction(self,result,detected):
        if not detected: return None
        status=str(result.get('status','')).casefold()
        stage=result.get('stage')
        # Only explicit readiness guidance. Do not turn calibration progress,
        # a missing landmark, or ordinary movement into a technique error.
        if stage not in ('waiting','calibrating'): return None
        if any(x in status for x in ('collecting','calibrating bottom','hold position - calibrating','checking stance','stable frames','paused','tracking lost','show ')): return None
        rules=(
            ('straighten arms','Выпрями руки и прими исходное положение для отжиманий.'),
            ('stand tall','Встань ровно, задержись в исходном положении.'),
            ('lie down with knees bent','Ляг на спину, согни колени и поставь стопы на пол.'),
            ('lie flat','Ляг на спину, оставь таз на полу.'),
            ('get into forearm plank','Прими планку на предплечьях.'),
            ('get into side plank','Прими боковую планку с опорой на предплечье.'),
            ('stand flat','Встань на полную стопу и задержись.'),
            ('lower both arms','Опусти обе руки и стой неподвижно.'),
            ('both arms down','Опусти обе руки и стой неподвижно.'),
            ('lower legs','Опусти ноги и ненадолго задержись.'),
            ('hands and knees','Встань на четвереньки, руки и колени на полу.'),
            ('hold push-up starting position','Прими исходное положение для отжиманий и задержись.'),
        )
        for phrase,goal in rules:
            if phrase in status: return goal
        return None

    def _update_pose(self,result,detected,now):
        goal=self._pose_instruction(result,detected)
        if goal!=self.pose_goal:
            if self.pose_goal and self.pose_was_guided and not goal and detected:
                self.pose_guidance_pending=True
            self.pose_goal=goal; self.pose_since=now if goal else None
            self.pose_requested=False; self.pose_epoch+=1; self.pose_was_guided=False
        if not detected:
            self.pose_fixed_pending=False; self.pose_guidance_pending=False; self.pose_valid_since=None
        elif goal or result.get('stage') in ('waiting','calibrating'):
            self.pose_valid_since=None
        elif self.pose_valid_since is None:
            self.pose_valid_since=now
            if self.pose_guidance_pending:
                self.pose_fixed_pending=True; self.pose_guidance_pending=False
        if goal and self.pose_since is not None and now-self.pose_since>=10 and not self.pose_requested and self.pose_requests<self.pose_request_limit and now-self.pose_last_request>=15 and llm_agent.enabled():
            payload={'type':'промежуточный комментарий','focus':'исходное положение','pose_goal':goal,'_pose_epoch':self.pose_epoch,'exercise_id':self.exercise_id,'statistics':{'exercise_name':result.get('exercise_name')},'reasons':[],'recent_interval':self._combine([])}
            if self._dynamic(payload,result):
                self.pose_requested=True; self.pose_last_request=now; self.pose_requests+=1
        elif goal and self.pose_since is not None and now-self.pose_since>=3 and not self.pose_was_guided and not self.pose_requested:
            if self._clip('common','initial',now): self.pose_was_guided=True

    def _movement_active(self):
        # Different FSMs use different names for their resting endpoint.
        stage=self.last_result.get('stage')
        if self.last_result.get('result_type')=='duration': return False
        if self.exercise_id in (1,2,3,8): return stage in ('going_down','down','going_up')
        if self.exercise_id in (4,5,9,11,13): return stage in ('going_up','up','going_down','active')
        if self.exercise_id==12: return stage=='active'
        return self._lateral_moving()

    def _clip(self,group,key,now):
        if group=='camera': values=(CAMERA[key],)
        else: values=(ERROR_PHRASES if group=='errors' else COMMON).get(key,())
        candidates=[clip_path(group,key,i,text) for i,text in enumerate(values)]
        # A failed pose measurement does not establish that the user left the frame.
        # Keep the original MP3 index/hash; do not substitute an accusatory recording.
        if group=='common' and key=='lost':
            candidates=[p for p,text in zip(candidates,values) if text==_LOSS_NEUTRAL_TEXT]
        available=[p for p in candidates if p.is_file() and p.stat().st_size>0]
        if not available:
            if not self.missing_notice:
                print('[Voice] Не все MP3 созданы. Запусти audio.generate_audio.')
                self.missing_notice=True
            return False
        with self.lock:
            gap = _REP_WARNING_GAP if (group=='errors' and self.last_result.get('result_type')!='duration' or group=='common' and key in ('superman_switch','switch')) else 5
            if self.closed.is_set() or now-self.last_spoken<gap: return False
            if self._movement_active() and (group=='errors' or group=='common' and key in ('correction','praise','start','initial','superman_switch','switch')): return False
            if self._legraise_unready() and (group=='errors' or group=='common' and key in ('correction','praise')): return False
            # Do not start a recorded clip in the race between observe() and
            # the LLM worker publishing its completed audio.
            if self.ready_dynamic is not None and self.detected and not (group=='common' and key in ('superman_switch','switch')):
                _,_,payload,snapshot,target,deadline,_=self.ready_dynamic
                if (time.monotonic()<=deadline and not self._obsolete(snapshot,payload,target)
                        and (payload['focus']!=_HOLD_PRAISE or self.last_quality_clean)):
                    return False
            # Keep first/new error warnings, but don't let a repeated recording
            # delay an in-flight LLM correction about that very same error.
            if group=='errors' and key in self.last_error and self.inflight_error:
                context=self.inflight_context
                if context is not None and time.monotonic()-self.dynamic_started<_LIVE_RESERVE:
                    snapshot,payload,target=context
                    if not self._obsolete(snapshot,payload,target): return False
            with _phrase_lock:
                path=_pick_phrase(group,key,available)
                if self.player.play(path):
                    _remember_phrase(group,key,path)
                    self.last_spoken=now
                    print(f'[Voice] {group}/{key}: {path.name}',flush=True)
                    return True
        return False

    def camera(self):
        self._clip('camera',self.exercise_id,-3.0)

    def observe(self,update,detected):
        if self.closed.is_set(): return
        now=update.workout_time
        result=update.result
        good,bad,unknown=_delta_quality(result,self.last_result)
        is_hold=result.get('result_type')=='duration'
        observed_codes=tuple(update.new_errors)
        detector_has_pose=bool(detected)
        status=str(result.get('status','')).casefold()
        if any(x in status for x in ('paused','tracking lost','tracking arm lost','working limb hidden','show shoulder, hip and ankle','show both arms and hips','show legs to camera')):
            detected=False
        if self.exercise_id==11:
            # The detector can still return a skeleton while LegRaise cannot
            # measure the required landmarks. Treat that as lost tracking.
            status=str(result.get('status','')).casefold()
            if 'paused' in status or 'tracking lost' in status or (result.get('stage')=='waiting' and result.get('total_reps',0)>0):
                detected=False
            if good+bad+unknown>0:
                # Height may have been logged before knee/pelvis finalization.
                # Use the entire completed assessment, not just its last frame.
                observed_codes=tuple(dict.fromkeys((*observed_codes,*(_errors(result)-_errors(self.event_base)))))
        # A rep warning is tied to the last assessed movement, not a single frame.
        # Never keep an old warning after a clean or different assessment.
        if not is_hold:
            new_codes=set(observed_codes) | set(_errors(result)-_errors(self.last_result))
            if not detected or (good+unknown>0 and not bad):
                self.rep_error_pending.clear()
            elif bad>0 or new_codes:
                self.rep_error_pending={c:now for c in new_codes if c in ERROR_PHRASES}
            self.rep_error_pending={c:t for c,t in self.rep_error_pending.items()
                                    if now-t<=_REP_WARNING_EXPIRY}
        with self.lock:
            self.latest_codes = set(observed_codes) if (good+bad+unknown>0 or observed_codes) else self.latest_codes
            if self.exercise_id in (3,12) and (not detected or result.get('stage') in ('waiting','calibrating')):
                self._reset_balance()
                side_progress=False
            else:
                side_progress=self._update_balance(result,self.last_result)
            if self.exercise_id in (3,8,12) and side_progress:
                self.longest_same_side_run=max(self.longest_same_side_run,self.balance_run)
                if self.balance_run==3: self.order_epoch+=1
            if self.exercise_id==8 and side_progress:
                self.reverse_order_at=now
            if self.exercise_id==12 and side_progress:
                self.superman_order_at=now
                if self.balance_run==_BALANCE_REP_RUN:
                    print(f'[Coach] Superman: {self.balance_side}, {self.balance_run} повторения подряд - смени сторону',flush=True)
            self.last_result=deepcopy(result)
            self.detected=bool(detected)
            self.now=now
            if bad>0 or unknown>0 or observed_codes:
                self.last_quality_clean=False
            elif good>0:
                self.last_quality_clean=True
        hold_interrupted=is_hold and (not detected or result.get('stage') in ('waiting','calibrating') or now-self.last_activity>1.0)
        if detected and good+bad+unknown>0:
            self.last_activity=now
        # Windows contain completed assessments, not empty wall-clock intervals.
        eg,eb,eu=_delta_quality(result,self.event_base)
        fresh=eg+eb+eu >= (0.99 if is_hold else 1)
        if fresh:
            item=_interval(result,self.event_base)
            self.events.append(item)
            self.event_count+=1
            if len(self.first_events)<5: self.first_events.append(item)
            self.event_base=deepcopy(result)
            self._update_streak(item, detected, is_hold)
        if hold_interrupted:
            if self.clean_streak>0: self.hold_epoch+=1
            self.clean_run=0
            self.clean_streak=0
            self.hold_praise_mark=0
            self.pending_correction=False
        if bad>0 or unknown>0 or observed_codes:
            if self.clean_streak>0: self.hold_epoch+=1
            self.hold_praise_mark=0
            self.clean_run=0
            self.clean_streak=0
            self.pending_correction=False
            if bad>0 or observed_codes:
                self.had_error=True
        elif detected and good>0 and (not is_hold or result.get('stage') not in ('waiting','calibrating')):
            self.clean_run+=good
            self.clean_streak+=good
            if not is_hold: self.longest_correct_reps=max(self.longest_correct_reps,int(self.clean_streak))
            if self.had_error and self.clean_run>=(3 if is_hold else 1):
                self.pending_correction=True
        if not detected:
            with self.lock:
                self.error_streaks.clear(); self.streak_warned.clear()
            self.clean_run=0
            self.clean_streak=0
            self.pending_correction=False
            if self.lost_since is None: self.lost_since=now
        else:
            if self.lost_since is not None and now-self.lost_since>=0.5:
                print(f'[Tracking] t={now:.2f} восстановлено; пауза={now-self.lost_since:.2f} с',flush=True)
            self.lost_since=None; self.loss_said=False
        self._update_pose(result,detected,now)
        if self.pose_fixed_pending and detected and self.pose_valid_since is not None and now-self.pose_valid_since>=.4 and not self._movement_active():
            if self._clip('common','correction',now): self.pose_fixed_pending=False
        # Check only on fresh assessments; cooldown is not a polling grid.
        if detected and llm_agent.enabled() and not self._legraise_unready():
            # Milestones use confirmed fractional time, without waiting for the next window.
            urgent=self._streak_target(now) if fresh else None
            if urgent is not None:
                with self.lock:
                    if self.ready_dynamic is not None and self.ready_dynamic[2]['focus']==_HOLD_PRAISE:
                        self.ready_dynamic=None
                        print('[Coach] Отмена похвалы: приоритет устойчивой ошибки',flush=True)
            milestone=self._hold_milestone(now) if is_hold and not hold_interrupted else 0
            balance=self._balance_target(now) if (fresh or side_progress) else None
            # Do not wait for the ordinary 20-second feedback cooldown.
            # A due strict correction remains first priority.
            if urgent is not None or balance or milestone or (fresh and now-self.last_check>=15):
                self._consider(result,now,urgent,hold_milestone=milestone,balance=balance)
        # Pending correction survives frames where a clip is playing; new errors
        # or uncertain observations cancel it. No stale queue of praise.
        with self.lock:
            if self.ready_dynamic is not None and (not detected or (self.ready_dynamic[2]['focus']!='исходное положение' and now-self.last_activity>_IDLE_TTL) or time.monotonic()>self.ready_dynamic[5]):
                self.ready_dynamic=None
                print('[Coach] Отмена ожидания: нет актуальной позы/движения или истёк срок',flush=True)
        # All ready live replies have priority, without the 3/5-second
        # scheduling cooldowns or a pending recorded correction blocking them.
        # _play_ready still checks relevance and the exclusive audio gate.
        if detected:
            self._play_ready(now)
            self._reverse_order_warning(now)
            self._superman_order_warning(now)
        # Repetition warnings can be played on following frames if the player
        # was busy at the exact moment the rep ended. Choose unheard/new errors first.
        if detected and not is_hold and self.rep_error_pending and now-self.last_spoken>=_REP_WARNING_GAP:
            counts=_errors(result)
            for code in sorted(self.rep_error_pending, key=lambda c:(c in self.last_error,
                    self.last_error.get(c,-100),counts.get(c,0),c)):
                if now-self.last_error.get(code,-100)>=_REP_ERROR_COOLDOWN and self._clip('errors',code,now):
                    self.last_error[code]=now
                    self.rep_error_pending.pop(code,None)
                    break
        if not is_hold and now-self.last_activity>_IDLE_TTL:
            self.pending_correction=False
        if now-self.last_spoken>=5:
            if self.lost_since is not None and now-self.lost_since>=_LOSS_NOTICE_DELAY and not self.loss_said:
                self.loss_said=self._clip('common','lost',now)
                if self.loss_said:
                    print(f'[Tracking] t={now:.2f} пауза={now-self.lost_since:.2f} с; '
                          f'detector_has_pose={detector_has_pose}; stage={result.get("stage")}; '
                          f'status={result.get("status")}',flush=True)
            elif detected and self.pending_correction and not self._superman_order_active() and self._play_correction(now):
                pass
            elif detected and is_hold and observed_codes:
                for code in dict.fromkeys(observed_codes):
                    if now-self.last_error.get(code,-100)>=10 and self._clip('errors',code,now):
                        self.last_error[code]=now; break
            elif detected and not self.start_said and now>=2 and sum(_quality(result))==0 and not result.get('total_reps',0) and result.get('stage') not in ('waiting','calibrating') and not self._movement_active():
                self.start_said=self._clip('common','start',now)
            elif detected and not self._superman_order_active() and not self.dynamic_busy and self.ready_dynamic is None and not self.had_error and self.clean_run>=(10 if is_hold else 4) and now-self.last_praise>=18:
                if self._clip('common','praise',now):
                    self.clean_run=0
                    self.last_praise=now
        # Prepare genuine LLM text while exercising, without preliminary TTS.
        # Dynamic feedback always gets first chance to launch.
        if detected and not self._movement_active() and not self._legraise_unready() and result.get('stage') not in ('waiting','calibrating') and llm_agent.enabled() and now>=25 and now-self.last_prepare>=20 and self.preview_count<3 and not (is_hold and self.last_quality_clean):
            if not self.dynamic_busy and self.ready_dynamic is None and not self.pending_correction:
                if now-self.last_activity>=2.5:
                    if sum(_quality(result)[:2])>=5:
                        self._prepare_final(result,now)

    @staticmethod
    def _combine(items):
        errors=Counter()
        for item in items: errors.update(item['error_registrations'])
        return {**{k:round(sum(i[k] for i in items),2) for k in ('correct','incorrect','unassessed')},
                'error_registrations':dict(errors), 'unit':items[-1]['unit'] if items else 'repetitions'}

    def _update_streak(self,item,detected,is_hold):
        # Count confirmed assessments, not frames or cumulative registrations.
        # If a batched update cannot establish order, reset rather than invent it.
        with self.lock:
            unit=item['correct']+item['incorrect']+item['unassessed']
            valid=(detected and item['correct']==0 and item['unassessed']==0
                   and ((.99<=unit<=1.25) if is_hold else unit==1))
            if not valid:
                self.error_streaks.clear(); self.streak_warned.clear(); return
            codes={code for code in ERROR_LABELS if item['error_registrations'].get(ERROR_LABELS[code],0)>0}
            self.error_streaks={code:self.error_streaks.get(code,0)+1 for code in codes}
            self.streak_warned={code:n for code,n in self.streak_warned.items() if code in codes}

    def _streak_target(self,now):
        with self.lock:
            if not self.detected or self.last_quality_clean: return None
            if now-self.last_check<10: return None
            eligible=[code for code,n in self.error_streaks.items()
                      if n>=3 and (code not in self.streak_warned or
                          (n>=self.streak_warned[code]+3 and now-self.last_streak_request>=20 and now-self.last_check>=20))]
            return max(eligible,key=lambda c:(self.error_streaks[c],c)) if eligible else None

    def _numeric_window(self,result):
        # Anchor only advances after a numerical LLM response is accepted by player.
        anchor=self.numeric_anchor
        hold=result.get('result_type')=='duration'
        key='hold_seconds' if hold else 'total_reps'
        start=anchor.get(key,0); end=result.get(key,0)
        if end<=start: return None
        window=_interval(result,anchor)
        if abs(sum(window[k] for k in ('correct','incorrect','unassessed'))-(end-start))>(.15 if hold else 0): return None
        return {**window,'start':start,'end':end}

    def _hold_milestone(self,now):
        # Confirmed correct seconds, never wall-clock time or total accumulated good time.
        if not self.last_quality_clean or now-self.hold_praise_last_request<8:
            return 0
        seconds=self.clean_streak
        if seconds+1e-6>=_HOLD_NEXT:
            level=_HOLD_NEXT+_HOLD_STEP*int((seconds+1e-6-_HOLD_NEXT)//_HOLD_STEP)
        elif seconds+1e-6>=_HOLD_FIRST:
            level=_HOLD_FIRST
        else:
            return 0
        return level if level>self.hold_praise_mark else 0

    def _balance_key(self):
        if self.exercise_id==7: return 'side_seconds'
        if self.exercise_id in (3,8,12): return 'side_counts'
        return None

    @staticmethod
    def _side_values(result,key):
        sides=result.get(key)
        if not isinstance(sides,dict): return None
        values=tuple(sides.get(s) for s in ('left','right'))
        if not all(isinstance(n,(int,float)) and not isinstance(n,bool) and 0<=n<float('inf') for n in values): return None
        return values

    def _reset_balance(self):
        self.balance_side=None
        self.balance_run=0
        self.balance_spoken=0
        self.balance_epoch+=1

    def _update_balance(self,result,previous):
        # Caller holds self.lock. Never infer leg order from a multi-rep batch.
        key=self._balance_key()
        if key is None: return False
        values=self._side_values(result,key)
        old=self._side_values(previous,key)
        if values is None or (old is None and previous):
            self._reset_balance(); return False
        old=old or (0,0)
        delta=[a-b for a,b in zip(values,old)]
        if any(x < -1e-6 for x in delta):
            self._reset_balance(); return False
        changed=[i for i,x in enumerate(delta) if x>1e-6]
        if self.exercise_id in (3,8,12):
            # A completed repetition with no reliable side breaks the sequence.
            # No inference of the order from aggregate/batched or missing data.
            total=result.get('total_reps')
            old_total=previous.get('total_reps',0)
            if (not isinstance(total,(int,float)) or not isinstance(old_total,(int,float))
                    or total-old_total!=sum(delta) or total-old_total not in (0,1)):
                self._reset_balance(); return False
        if not changed: return False
        if len(changed)!=1 or (key=='side_counts' and delta[changed[0]]!=1):
            self._reset_balance(); return False
        side=('left','right')[changed[0]]
        if key=='side_counts' and 'total_reps' in result:
            if result['total_reps']-previous.get('total_reps',0)!=1:
                self._reset_balance(); return False
        if self.balance_side!=side:
            self._reset_balance()
            self.balance_side=side
        if key=='side_counts': self.balance_run+=1
        return True

    def _balance_state(self):
        key=self._balance_key()
        if key is None or self.balance_side is None: return None
        values=self._side_values(self.last_result,key)
        if values is None: return None
        i=0 if self.balance_side=='left' else 1
        count=int(values[i]-values[1-i]+1e-6) if key=='side_seconds' else self.balance_run
        threshold=_BALANCE_HOLD_GAP if key=='side_seconds' else _BALANCE_REP_RUN
        if count<threshold: return None
        return {'balance_kind':'hold' if key=='side_seconds' else 'superman' if self.exercise_id==12 else 'lunge',
                'balance_side':self.balance_side,'balance_count':count,
                '_balance_epoch':self.balance_epoch}

    def _superman_order_active(self):
        # Read-only; called under self.lock by _obsolete and from observe.
        return (self.exercise_id==12 and self.detected and self.balance_run>=_BALANCE_REP_RUN
                and self.balance_side is not None and self.now-self.superman_order_at<=_REP_WARNING_EXPIRY)

    def _superman_order_warning(self,now):
        # A fast recorded instruction, not an additional error registration.
        # Retain an unsaid warning while audio is busy; drop it after a switch,
        # tracking loss or a long pause. Never interrupt a currently playing clip.
        if not self._superman_order_active(): return False
        if self.last_result.get('stage') in ('active','waiting','calibrating'): return False
        if self.balance_spoken and self.balance_run<self.balance_spoken+_BALANCE_REP_RUN: return False
        if self._clip('common','superman_switch',now):
            self.balance_spoken=self.balance_run
            return True
        return False

    def _reverse_order_warning(self,now):
        # Dedicated recorded reminder; no network dependency. Preserve the
        # completed-rep sequence across tracking gaps, but only speak when ready.
        if self.exercise_id != 8 or not self.detected or self.balance_run < _BALANCE_REP_RUN:
            return False
        if now-self.reverse_order_at > 20 or self.last_result.get('stage') != 'up':
            return False
        if self.balance_spoken and self.balance_run < self.balance_spoken+_BALANCE_REP_RUN:
            return False
        if self._clip('common','switch',now):
            self.balance_spoken=self.balance_run
            return True
        return False

    def _balance_target(self,now):
        # Superman uses a dedicated low-latency clip; lunge/hold LLM unchanged.
        if self.exercise_id in (8,12): return None
        with self.lock:
            if not self.detected or now-self.balance_last_request<_BALANCE_COOLDOWN: return None
            state=self._balance_state()
            if state is None: return None
            repeat=_BALANCE_HOLD_REPEAT if state['balance_kind']=='hold' else _BALANCE_REP_RUN
            if self.balance_spoken and state['balance_count']<self.balance_spoken+repeat: return None
            return state

    def _consider(self,result,now,urgent=None,hold_milestone=0,balance=None):
        items=list(self.events)
        recent=self._combine(items[-5:]); earlier=self._combine(items[-10:-5]) if len(items)>=10 else None
        good,bad=recent['correct'],recent['incorrect']
        if urgent is None and not hold_milestone and not balance and (good+bad<3 or recent['unassessed']>0): return
        is_hold=result.get('result_type')=='duration'
        focus=None; target=None; reasons=[]
        recent_codes=recent['error_registrations']
        eligible=[k for k in self.latest_codes if recent_codes.get(ERROR_LABELS.get(k,k),0)>=2]
        if urgent is not None:
            target=urgent; focus='серия ошибок'; reasons=['одна и та же подтверждённая ошибка подряд; строгая конкретная коррекция']
        elif balance:
            focus=_BALANCE; reasons=['подтверждённый дисбаланс сторон; совет по распределению нагрузки, не ошибка техники']
        elif hold_milestone:
            focus=_HOLD_PRAISE; reasons=['подтверждённый непрерывный отрезок правильного удержания; похвали уже достигнутый результат']
        elif eligible and not self.last_quality_clean:
            target=max(eligible,key=lambda k:recent_codes.get(ERROR_LABELS.get(k,k),0)); focus='ошибка'; reasons=['повторяющаяся ошибка']
        elif not is_hold and self.last_quality_clean and self.clean_streak>=2 and (bad>=1 or (earlier and earlier['incorrect']>=1)):
            focus='улучшение'; reasons=['последние движения правильные после ошибок']
        elif not is_hold and self.last_quality_clean and self.clean_streak>=4 and good>=4 and bad==0:
            focus='стабильная техника'; reasons=['серия правильных оценённых движений']
        elif good>=2 and bad>=2 and (is_hold or not self.last_quality_clean):
            target=max(self.latest_codes,key=lambda c:recent_codes.get(ERROR_LABELS.get(c,c),0),default=None)
            if target:
                focus='ошибка'; reasons=['последнее оценённое движение с подтверждённой ошибкой']
        if focus is None and self._balance_key() is None:
            side_reasons,_=_signal(result,self.baseline,earlier)
            if any('разница между сторонами' in r for r in side_reasons):
                focus='симметрия'; reasons=side_reasons
        if focus is None: return
        if self._superman_order_active() and focus in ('улучшение','стабильная техника','переменная техника','симметрия'): return
        if self.exercise_id==12 and self.balance_run>=3 and focus in ('улучшение','стабильная техника'): return
        if earlier:
            n=earlier['correct']+earlier['incorrect']
            if n and good+bad and abs(good/(good+bad)-earlier['correct']/n)>=.30:
                reasons.append('доля правильной техники выросла между окнами' if good/(good+bad)>earlier['correct']/n else 'доля правильной техники снизилась между окнами')
        with self.lock:
            if self.last_comment_result is not None and self.history:
                after=_interval(result,self.last_comment_result); before=self.history[-1]['before']
                a=after['correct']+after['incorrect']; b=before['correct']+before['incorrect']
                if a>=5 and b>=3 and not after['unassessed'] and not before['unassessed']:
                    change=after['correct']/a-before['correct']/b
                    if abs(change)>=.30: reasons.append('после предыдущей реплики доля правильной техники '+('выросла' if change>0 else 'снизилась'))
        stats=_public_stats(result)
        # Only compact, relevant context for mid-session responses.
        stats={k:v for k,v in stats.items() if k in ('exercise_name','result_type','total_reps','correct_reps','incorrect_reps','unassessed_reps','hold_seconds','good_seconds','bad_seconds','unassessed_seconds','side_counts','side_seconds','side_counts_meaning','side_seconds_meaning')}
        payload={'type':'промежуточный комментарий','focus':focus,'focus_error':ERROR_LABELS.get(target,target),
                 'exercise_id':self.exercise_id,'focus_error_code':target,
                 'reasons':reasons,'recent_interval':recent,'previous_interval':earlier,'statistics':stats}
        with self.lock:
            if focus==_BALANCE:
                payload.update(balance)
            if urgent is not None:
                payload['consecutive_error_count']=self.error_streaks.get(urgent,0)
            if focus==_HOLD_PRAISE:
                payload['confirmed_hold_seconds']=hold_milestone
                payload['_hold_epoch']=self.hold_epoch
            if not is_hold and focus in ('улучшение','стабильная техника'):
                payload['confirmed_correct_streak']=int(self.clean_streak)
            if is_hold and focus in llm_agent.NUMERIC_FOCUS:
                window=self._numeric_window(result)
                # Keep occasional exact interval statistics, not on every praise.
                if window is not None and window['end']-window['start']>=5:
                    payload['quality_interval']=window
                else:
                    window=None
                if window is not None and self.numeric_previous:
                    payload['previous_quality_interval']=deepcopy(self.numeric_previous)
                    old=self.numeric_previous
                    a=window['correct']+window['incorrect']; b=old['correct']+old['incorrect']
                    if a>=3 and b>=3 and not window['unassessed'] and not old['unassessed']:
                        diff=window['correct']/a-old['correct']/b
                        payload['quality_change_percentage_points']=round(100*diff,1)
        if self._dynamic(payload,result,target):
            self.last_check=now; self.baseline=deepcopy(result)
            if focus==_BALANCE:
                self.balance_last_request=now
            if focus==_HOLD_PRAISE:
                self.hold_praise_last_request=now
            if urgent is not None:
                with self.lock:
                    self.last_streak_request=now

    def _play_correction(self,now):
        if not self._clip('common','correction',now): return False
        self.pending_correction=False
        self.had_error=False
        self.clean_run=0
        self.last_praise=now
        return True

    def _play_ready(self,now):
        with self.lock:
            item=self.ready_dynamic
            if item is None: return False
            data,text,payload,at_request,target,deadline,ready_at=item
            reason=self._obsolete(at_request,payload,target)
            if time.monotonic()>deadline: reason='истёк срок актуальности'
            if reason:
                self.ready_dynamic=None
                print('[Coach] Отмена перед озвучкой:',reason,flush=True)
                return False
            # Retrospective praise is true even after a brief mistake, but do not
            # praise while a new error or uncertain pose is being assessed.
            if payload['focus']==_HOLD_PRAISE and not self.last_quality_clean: return False
            # Do not start a delayed lateral-raise comment during the next movement.
            # Recheck relevance on the next frame; discard if the technique changed.
            if self._movement_active() or (payload['focus']!='исходное положение' and self._legraise_unready()): return False
            # All clips share the same real end-of-playback silence.
            if not self.player.play(data,gap=_AUDIO_GAP): return False
            print(f'[Timing] player queue: {time.monotonic()-ready_at:.2f} s; request to playback: {time.monotonic()-deadline+_DYNAMIC_TTL:.2f} s',flush=True)
            self.ready_dynamic=None
            self.last_spoken=now
            if payload['focus']=='исходное положение': self.pose_was_guided=True
            # Dynamic praise counts as praise; don't immediately repeat it with MP3.
            if payload['focus'] in ('улучшение','стабильная техника',_HOLD_PRAISE):
                self.last_praise=now
                self.clean_run=0
                if self.pending_correction and self.last_quality_clean:
                    self.pending_correction=False
                    self.had_error=False
            if payload['focus']==_HOLD_PRAISE:
                if payload.get('_hold_epoch')==self.hold_epoch:
                    self.hold_praise_mark=max(self.hold_praise_mark,payload['confirmed_hold_seconds'])
            if payload['focus']==_BALANCE:
                self.balance_spoken=max(self.balance_spoken,payload['balance_count'])
            # A live correction is already a warning about this exact error.
            if payload['focus'] in ('ошибка','серия ошибок') and target:
                if payload['focus']=='серия ошибок':
                    self.streak_warned[target]=max(self.streak_warned.get(target,0),payload.get('consecutive_error_count',0))
                self.last_error[target]=now
                self.rep_error_pending.pop(target,None)
            prefix=llm_agent._mid_prefix(payload)
            body=text[len(prefix):].strip() if prefix and text.startswith(prefix) else text
            self.history.append({'time_sec':round(now,1),'text':text,'model_body':body,'focus':payload['focus'],'reasons':payload['reasons'],'before':payload['recent_interval']})
            self.last_comment_result=deepcopy(self.last_result)
            if payload.get('quality_interval') and llm_agent._mid_prefix(payload):
                self.numeric_anchor=deepcopy(at_request)
                self.numeric_previous=deepcopy(payload['quality_interval'])
            print('[Coach]',text,flush=True)
            return True

    def _context(self,result):
        # Вызывается под self.lock. Храним не всю историю, а последние 3 реплики.
        context={'previous_comments':list(self.history)}
        if self.last_comment_result is not None:
            context['after_last_comment']=_interval(result,self.last_comment_result)
        return context

    def _obsolete(self,at_request,payload,target):
        if not self.detected: return 'поза потеряна'
        if payload['focus']=='исходное положение':
            if self.pose_goal!=payload.get('pose_goal') or self.pose_epoch!=payload.get('_pose_epoch'): return 'исходное положение изменилось'
            return None
        if self.now-self.last_activity>_IDLE_TTL: return 'нет новых оценённых движений'
        good,bad,unknown=_delta_quality(self.last_result,at_request)
        focus=payload['focus']
        if unknown>0: return 'новая оценка неполная'
        if self.last_result.get('stage') in ('waiting','calibrating'): return 'позиция требует повторной калибровки'
        if (self._superman_order_active() or payload.get('_order_epoch',self.order_epoch)!=self.order_epoch) and focus in ('улучшение','стабильная техника','переменная техника','симметрия'):
            return 'нарушено чередование сторон'
        if focus in ('ошибка','серия ошибок'):
            if good>0: return 'после запроса было правильное движение'
            if target and self.latest_codes and target not in self.latest_codes: return 'ошибка изменилась'
            if focus=='серия ошибок' and self.error_streaks.get(target,0)<3: return 'серия ошибки прервана'
            if bad>0 and self.latest_codes and target not in self.latest_codes: return 'ошибка изменилась'
        elif focus==_HOLD_PRAISE:
            if payload.get('_hold_epoch')!=self.hold_epoch or bad>0 or not self.last_quality_clean:
                return 'серия правильного удержания прервана'
        elif focus in ('улучшение','стабильная техника'):
            if bad>0: return 'после запроса появилась ошибка'
        elif focus=='переменная техника' and self.last_result.get('result_type')!='duration':
            if self.last_quality_clean: return 'последнее повторение исправлено'
        elif focus==_BALANCE:
            state=self._balance_state()
            if state is None or state['_balance_epoch']!=payload.get('_balance_epoch') or state['balance_side']!=payload.get('balance_side'):
                return 'сторона сменилась или баланс восстановлен'
        elif focus=='симметрия':
            key='side_seconds' if 'side_seconds' in self.last_result else 'side_counts'
            sides=self.last_result.get(key,{})
            if sides and abs(sides.get('left',0)-sides.get('right',0)) < .35*sum(sides.values()): return 'разница сторон уменьшилась'
        return None

    def _dynamic(self,payload,result,target=None):
        with self.lock:
            if self.dynamic_busy or self.ready_dynamic is not None or self.dynamic_count>=self.dynamic_limit or self.closed.is_set(): return False
            self.dynamic_busy=True; self.dynamic_count+=1
            self.inflight_error=target if payload['focus'] in ('ошибка','серия ошибок') else None
            payload.update(self._context(result))
            payload['_order_epoch']=self.order_epoch
            at_request=deepcopy(result)
            started=time.monotonic()
            self.dynamic_started=started
            self.inflight_context=(at_request,payload,target) if self.inflight_error else None
        print('[Coach] Запрос LLM:',payload['focus'],payload.get('focus_error') or '',flush=True)
        def worker():
            try:
                try:
                    text=llm_agent.get_comment(payload,request_timeout=7.0)
                except ValueError:
                    # One real model repair, only while the original event is live.
                    # Reserve time for Fish Audio; never extend the original TTL.
                    remaining=_DYNAMIC_TTL-(time.monotonic()-started)
                    with self.lock:
                        if self.closed.is_set() or self._obsolete(at_request,payload,target) or remaining<7:
                            raise
                    print('[Coach] Повтор LLM: короткая реплика после отклонения',flush=True)
                    text=llm_agent.get_comment(payload,request_timeout=min(3.5,remaining-4),repair=True)
                print('[Coach] Текст LLM:',text,flush=True)
                with self.lock:
                    if self.closed.is_set(): return
                    reason=self._obsolete(at_request,payload,target)
                    if time.monotonic()-started>_DYNAMIC_TTL-1: reason='недостаточно времени для синтеза'
                    if reason:
                        print('[Coach] Отмена до синтеза:',reason,flush=True); return
                tts_started=time.monotonic()
                data=synthesize(text,timeout=(4,10))
                print(f'[Timing] Fish Audio (mid): {time.monotonic()-tts_started:.2f} s',flush=True)
                with self.lock:
                    if self.closed.is_set(): return
                    reason=self._obsolete(at_request,payload,target)
                    if time.monotonic()-started>_DYNAMIC_TTL: reason='истёк срок генерации'
                    if reason:
                        print('[Coach] Отмена после синтеза:',reason,flush=True); return
                    # Один ожидающий ответ. Плеер заберёт его, когда освободится.
                    self.ready_dynamic=(data,text,payload,at_request,target,started+_DYNAMIC_TTL,time.monotonic())
                    print('[Coach] MP3 готов, ожидает воспроизведения',flush=True)
            except Exception as exc:
                print('[Coach] Динамическая реплика пропущена:',type(exc).__name__,str(exc) if isinstance(exc,ValueError) else '',flush=True)
            finally:
                with self.lock:
                    self.dynamic_busy=False
                    self.inflight_error=None
                    self.inflight_context=None
        threading.Thread(target=worker,daemon=True).start()
        return True

    def close(self):
        with self.lock: self.closed.set()
        self.player.close()

    def _final_payload(self,result):
        stats=_public_stats(result)
        stats.pop('duration_sec',None)  # idle time is not technique
        stats['exercise_id']=self.exercise_id
        # Include assessments made by session.finish(), e.g. delayed leg raise.
        events=list(self.events); first=list(self.first_events)
        d=_delta_quality(result,self.event_base)
        if sum(d)>1e-6:
            item=_interval(result,self.event_base); events.append(item)
            if len(first)<5: first.append(item)
        # Never compare overlapping windows.
        total_assessed=sum(_quality(result)[:2])
        enough=len(first)>=5 and len(events)>=5 and self.event_count+int(sum(d)>1e-6)>=10 and total_assessed>=10
        return {'type':'итоги тренировки','statistics':stats,
                'first_interval':self._combine(first) if enough else None,
                'last_interval':self._combine(events[-5:]) if enough else None,
                'last_assessment':events[-1] if events else None,
                'error_codes':dict(_errors(result)),
                'longest_correct_reps':max(self.longest_correct_reps,int(self.clean_streak+d[0]) if sum(d)==1 and d[0]==1 else 0),
                'longest_same_side_run':self.longest_same_side_run}

    @staticmethod
    def _final_key(payload):
        return json.dumps({k:payload[k] for k in ('statistics','first_interval','last_interval','last_assessment','error_codes','longest_correct_reps','longest_same_side_run')},ensure_ascii=False,sort_keys=True)

    def _prepare_final(self,result,now):
        with self.lock:
            payload=self._final_payload(result); key=self._final_key(payload)
            if self.preparing or (self.prepared and self.prepared['key']==key): return
            self.preparing=True; self.preparing_key=key; self.last_prepare=now; self.preview_count+=1
            done=threading.Event(); self.preparing_done=done
        def run():
            try:
                t=time.monotonic()
                text=llm_agent.get_comment(payload,allow_fallback=False,request_timeout=5.0)
                print('[Coach] Предварительный итог LLM готов',flush=True)
                with self.lock:
                    self.prepared={'key':key,'text':text,'audio':None}
                    # Preview is text only: avoid competing with live Fish Audio.
                    # The final exact text is synthesized when the workout ends.
                print(f'[Timing] preview total: {time.monotonic()-t:.2f} s',flush=True)
            except Exception as exc:
                print('[Coach] Предварительный итог не готов:',type(exc).__name__,flush=True)
            finally:
                with self.lock: self.preparing=False
                done.set()
        threading.Thread(target=run,daemon=True).start()

    def finish(self,result):
        # Optional event sink: enqueue only; may be called from a player thread.
        session_id=result.get('session_id')
        text_for_event=None
        success=False
        failure='summary_unavailable'
        def emit(kind, **fields):
            if self._on_summary_event is not None:
                try:
                    self._on_summary_event(dict(type=kind, session_id=session_id, **fields))
                except Exception as exc:
                    print('[Coach] Event sink:',type(exc).__name__,flush=True)
        def started():
            emit('summary_audio_started')
        emit('summary_generating')
        start=time.monotonic()
        final=None
        try:
            self.close()
            final=self._player_factory()
            with self.lock:
                payload=self._final_payload(result); key=self._final_key(payload)
                prepared=self.prepared.copy() if self.prepared else None
                pending=self.preparing_done if self.preparing_key==key and self.preparing else None
            print('[Coach] Точные итоги:',llm_agent._final_prefix(payload),flush=True)
            if not llm_agent.enabled() or result.get('duration_sec',0)<=0:
                text_for_event=llm_agent._fallback_final(payload)
                failure='llm_disabled_or_empty_workout'
                print('[Coach] Итоги:',text_for_event,flush=True)
                if _play_finish_clip(final): final.wait(5)
                return
            if prepared and prepared['key']==key and prepared['audio']:
                print('[Coach] Итоги LLM:',prepared['text'],flush=True)
                print(f'[Timing] final ready: {time.monotonic()-start:.2f} s (prepared)',flush=True)
                text_for_event=prepared['text']
                emit('summary_ready',text=text_for_event)
                if final.play_when_ready(prepared['audio'],4,kind='summary',on_started=started):
                    final.wait(45)
                    success=final.completed
                    failure='playback_incomplete'
                    print('[Coach] Итоговое аудио воспроизведено полностью' if final.completed else '[Coach] Итоговое аудио не подтверждено полностью',flush=True)
                else: print('[Voice] Итог не воспроизведён: плеер занят',flush=True)
                return
            # Start immediate local transition while final model request runs.
            budget=_final_budget()
            deadline=start+budget
            print(f'[Coach] Подготовка голосового итога: лимит {budget:g} с',flush=True)
            answer={}; done=threading.Event(); expired=threading.Event()
            def run():
                try:
                    cached=prepared
                    if pending is not None and not (cached and cached['key']==key):
                        pending.wait(min(5,max(0,deadline-time.monotonic()-12)))
                        with self.lock: cached=self.prepared.copy() if self.prepared else cached
                    if cached and cached['key']==key:
                        text=cached['text']; audio=cached['audio']
                        print('[Coach] Использован точный предварительный итог',flush=True)
                    else:
                        text=_final_comment(payload,deadline); audio=None
                    answer['text']=text
                    if expired.is_set(): return
                    print('[Coach] Итоги LLM:',text,flush=True)
                    if audio is None:
                        audio=_final_audio(text,deadline)
                    if not expired.is_set() and time.monotonic()<=deadline:
                        answer['audio']=audio
                except Exception as exc:
                    phase='Fish Audio' if answer.get('text') else 'RouterAI'
                    answer['error']=f'{phase}: {type(exc).__name__}'
                finally: done.set()
            threading.Thread(target=run,daemon=True).start()
            if not done.is_set(): _play_finish_clip(final)
            done.wait(max(0,deadline-time.monotonic()))
            text_for_event=answer.get('text')
            if answer.get('audio'):
                emit('summary_ready',text=text_for_event)
                print(f'[Timing] final ready: {time.monotonic()-start:.2f} s',flush=True)
                final.wait(15)
                if final.play_when_ready(answer['audio'],10,kind='summary',on_started=started):
                    final.wait(60)
                    success=final.completed
                    failure='playback_incomplete'
                    print('[Coach] Итоговое аудио воспроизведено полностью' if final.completed else '[Coach] Итоговое аудио не подтверждено полностью',flush=True)
                else: print('[Voice] Итог не воспроизведён: плеер занят',flush=True)
            else:
                expired.set()
                failure=answer.get('error','generation_timeout')
                if not text_for_event:
                    text_for_event=llm_agent._fallback_final(payload)
                    print('[Coach] Итог при недоступности LLM:',text_for_event,flush=True)
                print('[Coach] Голосовой итог не готов за отведённое время:',answer.get('error','таймаут'),flush=True)
                final.wait(3)
        finally:
            if final is not None: final.close()
            if success:
                emit('summary_audio_finished')
            else:
                emit('summary_failed',reason=failure,text=text_for_event)
