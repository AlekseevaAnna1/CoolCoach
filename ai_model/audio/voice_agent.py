"""Голосовой слой: читает FrameUpdate, не меняет состояние упражнения."""
from collections import Counter
from copy import deepcopy
import io
import random
import threading
import time
from pathlib import Path
from .phrases import CAMERA, COMMON, ERROR_PHRASES, ERROR_LABELS, clip_path
from .fish_tts import synthesize
from agents import llm_agent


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
          'longest_hold','side_counts','side_seconds','mode','same_side_repeats')
    stats={k:result[k] for k in keys if k in result}
    stats['error_registrations']={ERROR_LABELS.get(k,k):v for k,v in _errors(result).items()}
    if 'total_reps' in stats:
        stats['pending_assessment']=max(0,stats['total_reps']-sum(stats.get(k,0) for k in ('correct_reps','incorrect_reps','unassessed_reps')))
    if 'side_counts' in stats:
        stats['side_counts_meaning']={3:'передняя нога',8:'нога, шагающая назад',12:'поднятая рука'}.get(result.get('exercise_id'),'сторона')
    return stats


def _interval(result,previous):
    a,b,c=_delta_quality(result,previous)
    codes=_errors(result)-_errors(previous)
    return {'correct':round(a,2),'incorrect':round(b,2),'unassessed':round(c,2),
            'error_registrations':{ERROR_LABELS.get(k,k):v for k,v in codes.items()},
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
    if 'left' in sides and 'right' in sides:
        left,right=sides['left'],sides['right']
        old=previous.get(key,{})
        delta=max(0,left-old.get('left',0))+max(0,right-old.get('right',0))
        if delta>=3 and abs(left-right)>=3 and abs(left-right)>=.35*(left+right):
            reasons.append('заметная разница между сторонами; не требуй немедленной смены')
    return reasons,recent


class _Player:
    """Один поток воспроизведения, без очереди устаревших реплик."""
    def __init__(self):
        self.lock=threading.Lock()
        self.stop=threading.Event()
        self.busy=False
        self.thread=None

    def play(self,data):
        with self.lock:
            if self.stop.is_set() or self.busy: return False
            self.busy=True
            self.thread=threading.Thread(target=self._run,args=(data,),daemon=True)
            self.thread.start()
            return True

    def _run(self,data):
        try:
            import pygame
            if not pygame.mixer.get_init(): pygame.mixer.init()
            if self.stop.is_set(): return
            if isinstance(data,Path): pygame.mixer.music.load(str(data))
            else: pygame.mixer.music.load(io.BytesIO(data),'mp3')
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy() and not self.stop.wait(.03): pass
        except Exception as exc:
            print('[Voice] Playback:',type(exc).__name__)
        finally:
            try:
                if pygame.mixer.get_init():
                    pygame.mixer.music.stop(); pygame.mixer.music.unload()
            except Exception: pass
            with self.lock: self.busy=False

    def close(self):
        self.stop.set()
        with self.lock: thread=self.thread
        if thread: thread.join(3)

    def wait(self,seconds=30):
        with self.lock: thread=self.thread
        if thread: thread.join(seconds)


class VoiceCoach:
    def __init__(self,exercise_id):
        self.exercise_id=int(exercise_id)
        self.player=_Player()
        self.closed=threading.Event()
        self.last_spoken=-100.0
        self.last_error={}
        self.last_result={}
        self.baseline={}
        self.previous_interval=None
        self.last_check=0.0
        self.dynamic_busy=False
        self.dynamic_count=0
        self.lock=threading.Lock()
        self.clean_run=0
        self.last_praise=0.0
        self.had_error=False
        self.lost_since=None
        self.loss_said=False
        self.initial_said=False
        self.start_said=False
        self.last_played={}
        self.missing_notice=False

    def __enter__(self): return self
    def __exit__(self,*exc): self.close()

    def _clip(self,group,key,now):
        if group=='camera': values=(CAMERA[key],)
        else: values=(ERROR_PHRASES if group=='errors' else COMMON).get(key,())
        candidates=[clip_path(group,key,i,text) for i,text in enumerate(values)]
        available=[p for p in candidates if p.is_file() and p.stat().st_size>0]
        if not available:
            if not self.missing_notice:
                print('[Voice] Не все MP3 созданы. Запусти audio.generate_audio.')
                self.missing_notice=True
            return False
        last=self.last_played.get((group,key))
        options=[p for p in available if p!=last] or available
        path=random.choice(options)
        if self.player.play(path):
            self.last_played[(group,key)]=path
            self.last_spoken=now
            return True
        return False

    def camera(self):
        self._clip('camera',self.exercise_id,-3.0)

    def observe(self,update,detected):
        if self.closed.is_set(): return
        now=update.workout_time
        result=update.result
        good,bad,unknown=_delta_quality(result,self.last_result)
        self.last_result=result
        if bad>0 or unknown>0 or update.new_errors:
            self.clean_run=0
            if bad>0 or update.new_errors: self.had_error=True
        elif good>0:
            self.clean_run+=good
        if not detected:
            self.clean_run=0
            if self.lost_since is None: self.lost_since=now
        else:
            self.lost_since=None; self.loss_said=False
        # Каждая подтверждённая ошибка учитывается ядром; голос может пропустить
        # подсказку, если другая реплика уже звучит. Не создаём backlog.
        if now-self.last_spoken>=3:
            if self.lost_since is not None and now-self.lost_since>=2 and not self.loss_said:
                self.loss_said=self._clip('common','lost',now)
            elif detected and update.new_errors:
                for code in dict.fromkeys(update.new_errors):
                    if now-self.last_error.get(code,-100)>=7 and self._clip('errors',code,now):
                        self.last_error[code]=now; break
            elif detected and not self.start_said and now>=2 and now<8:
                self.start_said=self._clip('common','start',now)
            elif detected and not self.initial_said and now>=8 and result.get('stage') in ('waiting','calibrating'):
                self.initial_said=self._clip('common','initial',now)
            elif detected and good>0 and self.clean_run>=(8 if result.get('result_type')=='duration' else 3) and now-self.last_praise>=10:
                if self._clip('common','correction' if self.had_error else 'praise',now):
                    self.clean_run=0; self.had_error=False; self.last_praise=now
        if now-self.last_check>=30:
            reasons,recent=_signal(result,self.baseline,self.previous_interval)
            earlier=self.previous_interval
            self.previous_interval=recent
            self.baseline=deepcopy(result)
            self.last_check=now
            if reasons and detected and llm_agent.enabled():
                self._dynamic({'type':'промежуточный комментарий','reasons':reasons,
                               'recent_interval':recent,'previous_interval':earlier,'statistics':_public_stats(result)})

    def _dynamic(self,payload):
        with self.lock:
            if self.dynamic_busy or self.dynamic_count>=4 or self.closed.is_set(): return
            self.dynamic_busy=True; self.dynamic_count+=1
        started=time.monotonic()
        def worker():
            try:
                text=llm_agent.get_comment(payload)
                if self.closed.is_set() or time.monotonic()-started>15: return
                print('[Coach]',text,flush=True)
                data=synthesize(text)
                if not self.closed.is_set() and time.monotonic()-started<=15:
                    self.player.play(data)
            except Exception as exc:
                print('[Coach] Динамическая реплика пропущена:',type(exc).__name__)
            finally:
                with self.lock: self.dynamic_busy=False
        threading.Thread(target=worker,daemon=True).start()

    def close(self):
        self.closed.set(); self.player.close()

    def finish(self,result):
        # Вызывается после освобождения камеры; никакие вызовы API не блокируют кадры.
        self.close()
        final=_Player()
        try:
            if llm_agent.enabled() and result.get('duration_sec',0)>0:
                try:
                    text=llm_agent.get_comment({'type':'итоги тренировки','statistics':_public_stats(result)})
                    print('\n[Coach] Итоги:',text,flush=True)
                    final.play(synthesize(text)); final.wait(35)
                    return
                except Exception as exc:
                    print('[Coach] Итоговая озвучка недоступна:',type(exc).__name__)
            options=[clip_path('common','finish',i,t) for i,t in enumerate(COMMON['finish'])]
            options=[p for p in options if p.is_file() and p.stat().st_size>0]
            if options: final.play(random.choice(options)); final.wait(15)
        finally: final.close()
