"""RouterAI: короткие подсказки и отдельный содержательный итог."""
import json
import os
import re
from pathlib import Path
from dotenv import load_dotenv
from core.result_export import prepare_backend_result, rounded_hold, whole_seconds

load_dotenv(Path(__file__).resolve().parents[1] / '.env')
VERSION = 'coach-llm-v23'
SYSTEM = """Ты CoolCoach, вымышленный строгий тренер. По-русски, на ты. Сухая ирония, лаконичный анатомический юмор о движении, не о человеке. Без диагнозов, оскорблений, боли, усталости, причин, которых нет в данных. Не утверждай напряжение конкретной мышцы или перегрузку: камера этого не измеряет. Не требуй двигаться через боль, блокировать суставы или увеличивать амплитуду любой ценой. Не называй чисел: точные факты добавляет программа. Только обычный текст, без разметки, кавычек и JSON. Следуй correction_goal, если он задан. Характер: сухой врачебный юмор про геометрию движения, не диагноз и не оценка личности. Не приписывай суставам здоровье, жалобы, ощущения или состояние. Предпочитай короткую иронию, а не канцелярское «отличный контроль движений»."""
MID = """Одна законченная фраза, 4–8 слов, до 65 символов. Улучшение или стабильная техника: только похвала подтверждённого факта, без но, старых ошибок, новых указаний и утверждений о неизмеренной технике. Переменная техника: конкретная коррекция correction_goal. Никаких выдуманных сравнений. Если не знаешь, за что похвалить, похвали контроль движений. Не повторяй прежние реплики."""
WARNING = """Одна законченная фраза, 5–10 слов, до 85 символов. Конкретная команда, строго совпадающая по смыслу с correction_goal. По возможности добавь короткую сухую иронию о движении (2–3 слова), затем точную команду; команда важнее. Не меняй направление исправления. Исправляй только указанную ошибку: не добавляй команды для других суставов или иных ошибок. Не повторяй название ошибки без команды. Никаких чисел."""
STRICT = WARNING + " За повторение ошибки предпочтительна сухая ирония о движении, без унижения."
HOLD_PRAISE = """Короткая похвала уже достигнутого правильного удержания: 3–6 слов, до 45 символов. Не указывай секунды: программа добавит их сама. Без исправлений положения тела, предположений о мышцах и усталости. Можно сказать «Держи так» или «Так держать» как одобрение текущей позы. Сухая ирония уместна, но только о подтверждённом контроле."""
BALANCE = """Одна короткая ироничная фраза о симметрии, 3–7 слов. Без команд, чисел, названий сторон. Программа добавит точное указание."""
POSE = """Одна короткая подсказка, 5–10 слов, до 85 символов. Переформулируй только correction_goal. Это подготовка к упражнению, не ошибка повторения. Не придумывай неверное положение отдельного сустава."""
FINAL = """Напиши индивидуальную рекомендацию на следующий подход: одно или два законченных предложения, 45–110 символов. Программа уже озвучит числа, главные ошибки, динамику и серию правильных повторений, не повторяй эти факты. Используй correction_goals по главным ошибкам, конкретно укажи безопасное исправление. Если ошибок нет, похвали подтверждённый контроль или скажи, что мало данных (по фактам). При необходимости напомни чередовать стороны. Сухая анатомическая ирония допустима, но не вместо совета. Без общих обещаний здоровья, объяснений пользы и повторного перечисления ошибок. Если есть ошибки, сначала точная команда по главной; остальные кратко, если помещаются. Не противоречь correction_goals."""

# Один HTTP-клиент на процесс: повторные запросы могут использовать соединение.
import threading
import time
_client_lock=threading.Lock()
_client=None

def _get_client():
    global _client
    with _client_lock:
        if _client is None:
            from openai import OpenAI
            _client=OpenAI(api_key=os.environ['ROUTERAI_API_KEY'],base_url=os.getenv('ROUTERAI_BASE_URL','https://routerai.ru/api/v1'),timeout=12.0,max_retries=0)
        return _client


def enabled():
    return bool(os.getenv('ROUTERAI_API_KEY','').strip() and os.getenv('ROUTERAI_MODEL','').strip())


def _final_prefix(payload):
    s=payload.get('statistics',payload)
    if s.get('result_type')=='duration' or 'hold_seconds' in s:
        s=prepare_backend_result(s)
        def sec(k): return whole_seconds(s.get(k,0))
        text=f"Удержание: {sec('hold_seconds')} секунд. Верно: {sec('good_seconds')}. С ошибками: {sec('bad_seconds')}. "
        if sec('unassessed_seconds'): text+=f"Без оценки: {sec('unassessed_seconds')}. "
        sides=s.get('side_seconds',{})
        if s.get('exercise_id')==7 and all(k in sides for k in ('left','right')):
            text+=f"Слева — {whole_seconds(sides['left'])}, справа — {whole_seconds(sides['right'])} секунд. "
        record=whole_seconds(s.get('longest_correct_hold',0))
        if record>=5:
            unit='секунда' if record%10==1 and record%100!=11 else 'секунды' if record%10 in (2,3,4) and record%100 not in (12,13,14) else 'секунд'
            text+=f'Рекорд без ошибок — {record} {unit}. '
        return text
    if 'total_reps' in s and 'correct_reps' in s:
        text=f"Всего повторений: {int(s['total_reps'])}. Правильных: {int(s['correct_reps'])}. С ошибками: {int(s.get('incorrect_reps',0))}. "
        if s.get('unassessed_reps',0): text+=f"Без полной оценки: {int(s['unassessed_reps'])}. "
        sides=s.get('side_counts',{})
        if s.get('exercise_id') in (3,8,12) and all(k in sides for k in ('left','right')):
            limb="рукой" if s.get("exercise_id")==12 else "ногой"
            text+=f"Левой {limb} — {int(sides['left'])}, правой — {int(sides['right'])}. "
        return text
    return ''


# Exact interval boundaries refer to the request snapshot, not playback time.
NUMERIC_FOCUS = ('улучшение','стабильная техника','переменная техника','ухудшение')


def _mid_prefix(payload):
    focus=payload.get('focus')
    if focus=='длительное правильное удержание':
        n=int(payload.get('confirmed_hold_seconds',0))
        return f'{n} секунд подряд без ошибок. ' if n>=5 else ''
    if focus=='баланс сторон':
        n=int(payload.get('balance_count',0))
        if payload.get('balance_kind')=='hold' and n>=20:
            side='Слева' if payload.get('balance_side')=='left' else 'Справа'
            unit='секунду' if n%10==1 and n%100!=11 else 'секунды' if n%10 in (2,3,4) and n%100 not in (12,13,14) else 'секунд'
            return f'{side} дольше на {n} {unit}. '
        if payload.get('balance_kind')=='lunge' and n>=3:
            return f'На одну ногу: {n} раза подряд. ' if n%10 in (2,3,4) and n%100 not in (12,13,14) else f'На одну ногу: {n} раз подряд. '
        return ''
    if focus=='серия ошибок':
        n=payload.get('consecutive_error_count',0)
        if n>=3:
            return (f'Минимум {int(n)} сек. с ошибкой. ' if payload.get('statistics',{}).get('result_type')=='duration' else f'Минимум {int(n)} подряд с ошибкой. ')
        return ''
    if focus not in NUMERIC_FOCUS: return ''
    s=payload.get('statistics',{})
    if s.get('result_type')!='duration':
        streak=int(payload.get('confirmed_correct_streak',0))
        return f'Не меньше {streak} подряд без ошибок. ' if focus=='стабильная техника' and streak>=5 else ''
    window=payload.get('quality_interval')
    if s.get('result_type')=='duration':
        if 'hold_seconds' not in s or 'good_seconds' not in s: return ''
        start=float(window['start']) if window else 0
        total=float(window['end'])-start if window else float(s['hold_seconds'])
        good=float(window['correct']) if window else float(s['good_seconds'])
        unknown=float(window.get('unassessed',0)) if window else float(s.get('unassessed_seconds',0))
        if total<=0 or not 0<=good<=total+1e-6: return ''
        if window:
            rounded=prepare_backend_result({**window,'unit':'seconds'})
            total=rounded['end']-rounded['start']
            good,bad,unknown=(rounded[k] for k in ('correct','incorrect','unassessed'))
        else:
            bad=float(s.get('bad_seconds',max(0,total-good-unknown)))
            total,good,bad,unknown=rounded_hold(total,good,bad,unknown)
        if total<=0: return ''
        extra=f', {unknown} сек. без оценки' if unknown else ''
        return f'За {"следующие " if start else "первые "}{total} сек. удержания — {good} сек. с правильной техникой{extra}. '
    if not all(k in s for k in ('total_reps','correct_reps','incorrect_reps','unassessed_reps')): return ''
    if window:
        start,end=int(window['start']),int(window['end'])
        total=end-start
        good,bad,unknown=(int(window[k]) for k in ('correct','incorrect','unassessed'))
    else:
        start=0
        total,good,bad,unknown=(int(s[k]) for k in ('total_reps','correct_reps','incorrect_reps','unassessed_reps'))
        end=total
    if total<=0 or min(good,bad,unknown)<0 or good+bad+unknown!=total: return ''
    extra=f', {unknown} без полной оценки' if unknown else ''
    if start: return f'Следующий отрезок: {good} из {total} без ошибок{extra}. '
    return f'Первые повторения: {good} из {total} без ошибок{extra}. '

_NUMBER_RE=re.compile(r'\d|\b(?:один|одна|одно|одних|дв[ае]|три|четыре|пять|шесть|семь|восемь|девять|десять|\w+надцать|двадцать|тридцать|сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|девяносто|сто|полтора|половина|процент\w*)\b',re.I)

def _remove_final_count(text):
    # Drop duplicate numerical summaries, never alter the verified prefix.
    parts=re.findall(r'[^.!?…]+[.!?…]+',text)
    return ' '.join(p.strip() for p in parts if not (_NUMBER_RE.search(p) and re.search(r'повтор|присед|отжим|выпад|секунд|правильн|ошиб|косяк|сдела|выполн|удержа',p,re.I)))


def _extract(raw):
    text=raw.strip()
    if text.startswith('```'):
        text=re.sub(r'^```(?:json|text)?\s*|\s*```$', '',text,flags=re.I).strip()
    if text.startswith(('{','[','"')):
        obj=json.loads(text) # неполный JSON не отправляется в TTS
        if isinstance(obj,dict): obj=obj.get('comment') or obj.get('text') or obj.get('feedback')
        if not isinstance(obj,str): raise ValueError('Нет текстового поля в JSON')
        text=obj
    text=' '.join(text.split()).strip('«»"')
    if not text or any(c in text for c in '{}[]`'):
        raise ValueError('Ответ содержит служебную разметку')
    return text


def _complete_text(text,limit,max_sentences):
    if text and len(text)<=limit and text[-1] in '.!?…' and len(re.findall(r'[.!?…]+',text))<=max_sentences:
        return text
    parts=re.findall(r'[^.!?…]+[.!?…]+',text)
    kept=[]
    for part in parts[:max_sentences]:
        candidate=' '.join(kept+[part.strip()])
        if len(candidate)>limit: break
        kept.append(part.strip())
    return ' '.join(kept)


def _short_warning(text, limit, max_words):
    """Keep a complete short correction; drop an overlong opening joke first."""
    def fits(value):
        return (bool(value) and len(value)<=limit and len(value.split())<=max_words
                and not _NUMBER_RE.search(value))
    # A complete final sentence is required, not a truncated model response.
    if not text or text[-1] not in '.!?…':
        return ''
    parts=[p.strip() for p in re.findall(r'[^.!?…]+[.!?…]+',text)]
    if 1<=len(parts)<=2 and fits(text):
        return text
    # The prompt requires the actionable correction to be last. Preserve that
    # complete sentence if the model wrote too much or repeated the count.
    if len(parts)>=2 and fits(parts[-1]):
        return parts[-1]
    return ''


def _balance_instruction(payload):
    kind=payload.get('balance_kind')
    if kind=='hold':
        return 'Опустись, отдохни и смени сторону.'
    if kind=='lunge':
        return 'Чередуй ноги.'
    raise ValueError('Неизвестный тип баланса')


def _balance_comment(text):
    # Optional live commentary must not contradict the mandatory instruction.
    # Keep it short and descriptive; no independent exercise commands.
    text=_complete_text(text,55,1)
    if not text or not 2<=len(text.split())<=8 or _NUMBER_RE.search(text):
        return ''
    if re.search(r'лев\w*|прав[аояуы]\w*|смен\w*|меня\w*|черед\w*|перейд\w*|поменя\w*|переключ\w*|опуст\w*|отдох\w*|передох\w*|продолж\w*|держи\w*|терпи\w*|бол\w*|травм\w*|устал\w*|не надо|не нужно|не стоит|не меняй',text,re.I):
        return ''
    # The short commentary is optional; accept only balance-related wording.
    if not re.search(r'симметр\w*|баланс\w*|равномер\w*|равн\w*|обе\w*|обо\w*|нагруз\w*|сторон\w*|ног\w*|мышц\w*',text,re.I):
        return ''
    return text


def _fallback_final(payload):
    s=payload.get('statistics',payload)
    errors=s.get('error_registrations') or s.get('errors') or {}
    labels=[k.lower() for k,v in sorted(errors.items(),key=lambda kv:kv[1],reverse=True)[:2]]
    text=''
    if labels:
        text='Главное, над чем стоит поработать: '+', '.join(labels)+'. '
        if any('глубин' in k for k in labels): text+='Опускайся чуть глубже, если комфортно. '
        if any('наклон' in k for k in labels): text+='Контролируй наклон корпуса. '
        text+='В следующий раз начни с контроля техники, а не с погони за количеством.'
    elif s.get('correct_reps',0) or s.get('good_seconds',0):
        text='Подтверждённых ошибок нет. Вот теперь анатомия и техника договорились. Сохраняй контроль движений.'
    else: text='Данных для уверенной оценки техники мало. В следующий раз проверь положение камеры и видимость тела.'
    if s.get('unassessed_reps',0) or s.get('unassessed_seconds',0): text+=' Часть движений не удалось полностью оценить.'
    return _final_prefix(payload)+text


# These are correction goals, not pre-recorded or routine LLM responses.
_LUNGE_GOALS={
    'lean':'Держи корпус вертикальнее, уменьши наклон вперёд.',
    'depth':'Опускайся чуть глубже, если комфортно.',
    'back_knee':'Сгибай заднее колено чуть больше, если комфортно.',
}

def _lunge_kind(payload):
    stats=payload.get('statistics',{})
    code=str(payload.get('focus_error_code') or '')
    label=str(payload.get('focus_error') or '').casefold()
    exercise=str(stats.get('exercise_name','')).casefold()
    is_lunge=(payload.get('exercise_id',stats.get('exercise_id')) in (3,8)
              or code.startswith(('lunge_','revlunge_')) or 'выпад' in exercise)
    if not is_lunge: return None
    if 'lean' in code or 'наклон' in label: return 'lean'
    if 'back_knee' in code or ('задн' in label and 'колен' in label): return 'back_knee'
    if 'deep' in code or 'глубин' in label: return 'depth'
    return None

def _lunge_mismatch(text):
    return bool(re.search(r'гамак|провис|перегруз|таз.{0,22}(?:подними|опусти|задира)|(?:подними|опусти).{0,12}таз',text,re.I))

def _lunge_correction_ok(text,kind):
    if not text or _lunge_mismatch(text): return False
    if kind=='lean':
        return bool(re.search(r'(?:корпус|наклон|вертикаль|прямее|ровнее|выпрям)',text,re.I)
                    and re.search(r'держ|контрол|выпрям|выровн|уменьш|сократ|не наклон|меньше|ровнее|вертикальнее|прямее',text,re.I))
    if kind=='depth': return bool(re.search(r'глубж|глубин|ниже|амплитуд',text,re.I))
    if kind=='back_knee': return bool(re.search(r'колен',text,re.I) and re.search(r'сгиб|согни|согнуть',text,re.I))
    return True


GOALS = {'squat_not_deep_enough': ('Приседай глубже в комфортной амплитуде.', 'глубж|ниже|сгиб'),
 'squat_excessive_lean': ('Уменьши наклон корпуса вперёд.', 'корпус|наклон|спин'),
 'squat_upper_body_alignment': ('Держи голову на линии корпуса.', 'голов|ше[яию]|подбород'),
 'pushup_not_deep_enough': ('Опускай грудь чуть ниже, сгибая локти.', 'ниже|глубж|сгиб'),
 'pushup_hips_too_high': ('Опусти таз до линии корпуса.', 'таз|корпус'),
 'pushup_hips_sagging': ('Подними таз до линии корпуса.', 'таз|корпус'),
 'pushup_head_alignment': ('Держи голову на линии корпуса.', 'голов|ше[яию]'),
 'lunge_not_deep_enough': ('Опускай корпус глубже, если комфортно.', 'глубж|ниже|сгиб'),
 'lunge_back_knee_not_bent': ('Сгибай заднее колено чуть больше.', 'колен'),
 'lunge_excessive_lean': ('Уменьши наклон корпуса вперёд.', 'корпус|наклон|вертикаль'),
 'bridge_not_high_enough': ('Подними таз до линии плеч и коленей.', 'таз|ягодиц'),
 'bridge_hips_too_high': ('Опусти таз до линии плеч и коленей.', 'таз|ягодиц'),
 'bridge_knee_position': ('Поправь положение стоп и коленей.', 'стоп|колен'),
 'crunch_not_high_enough': ('Поднимай плечи выше, не тяни шею.', 'плеч|корпус|лопат'),
 'crunch_leg_position': ('Оставь стопы неподвижными на полу.', 'стоп|ног'),
 'crunch_hands_position': ('Держи кисти у головы, не тяни шею.', 'кист|рук'),
 'crunch_head_alignment': ('Не тяни подбородок к груди, держи шею нейтрально.', 'подбород|голов|ше[яию]'),
 'crunch_hips_shift': ('Оставь таз на полу.', 'таз|ягодиц'),
 'plank_hips_sagging': ('Подними таз до прямой линии корпуса.', 'таз|корпус'),
 'plank_hips_too_high': ('Опусти таз до прямой линии корпуса.', 'таз|корпус'),
 'head_down': ('Выровняй голову по линии корпуса.', 'голов|ше[яию]'),
 'sideplank_hips_sagging': ('Подними таз до линии корпуса.', 'таз|корпус'),
 'sideplank_hips_too_high': ('Опусти таз до линии корпуса.', 'таз|корпус'),
 'sideplank_head_alignment': ('Держи голову на линии корпуса.', 'голов|ше[яию]'),
 'sideplank_elbow_position': ('Поставь опорный локоть под плечо.', 'лок[от]|локт'),
 'revlunge_not_deep_enough': ('Опускай корпус глубже, если комфортно.', 'глубж|ниже|сгиб'),
 'revlunge_back_knee_not_bent': ('Сгибай заднее колено чуть больше.', 'колен'),
 'revlunge_excessive_lean': ('Уменьши наклон корпуса вперёд.', 'корпус|наклон|вертикаль'),
 'calfraise_not_high_enough': ('Поднимай пятки выше в комфортной амплитуде.', 'пят|нос[ок]|голеностоп'),
 'calfraise_knees_bent': ('Держи ноги ровнее, не блокируй колени.', 'колен|ног'),
 'calfraise_excessive_lean': ('Держи корпус вертикально при подъёме.', 'корпус|наклон|вертикаль'),
 'lateralraise_not_high_enough': ('Поднимай руки до уровня плеч.', 'рук|плеч'),
 'lateralraise_incomplete_sequence': ('Подними руки вперёд, разведи в стороны, затем опусти.', 'впер[её]д'),
 'lateralraise_asymmetry': ('Поднимай обе руки синхронно.', 'синхрон|вместе|одновременно'),
 'lateralraise_too_high': ('Ограничь подъём рук уровнем плеч.', 'плеч|рук'),
 'lateralraise_elbows_bent': ('Оставь локти слегка согнутыми.', 'локт|локот'),
 'lateralraise_shoulders_raised': ('Опусти плечи, не тяни их к ушам.', 'плеч|трапец'),
 'legraise_not_high_enough': ('Поднимай ноги ближе к вертикали, если комфортно.', 'ног|вертикаль'),
 'legraise_too_high': ('Останавливай ноги у вертикали, не заводи их к голове.', 'ног|вертикал'),
 'legraise_asymmetry': ('Поднимай и опускай обе ноги одновременно.', 'ног'),
 'legraise_knees_bent': ('Держи ноги ровнее, не блокируй колени.', 'колен|ног'),
 'legraise_lower_back_lift': ('Оставь таз на полу при подъёме ног.', 'таз|ягодиц'),
 'superman_arm_not_high_enough': ('Вытягивай руку до линии корпуса.', 'рук'),
 'superman_arm_too_high': ('Опускай руку до линии корпуса.', 'рук'),
 'superman_leg_not_high_enough': ('Вытягивай ногу до линии корпуса.', 'ног'),
 'superman_leg_too_high': ('Опускай ногу до линии корпуса.', 'ног'),
 'superman_not_crossed': ('Поднимай противоположные руку и ногу.', 'противополож|перекр[её]ст'),
 'curl_not_high_enough': ('Сгибай обе руки полнее в комфортной амплитуде.', 'сгиб|гантел|амплитуд'),
 'curl_asymmetry': ('Сгибай обе руки синхронно.', 'синхрон|вместе|одновременно'),
 'elbows_flared': ('Держи локти ближе к корпусу.', 'локт|локот')}

# These are constraints for actual LLM requests, not canned mid-session output.
_BAD = re.compile(r'устал|халтур|ленишь|диагноз|травм|через боль|не жалей колен|больн|пациент|перегруз|на шпагате|прыжок бедра|гамак|спина рада|суставы в порядке|суставы здоров|позвоночник не жалуется|кости довольны|гарантир|безопасно для сустав', re.I)
_COMMAND = re.compile(r'останавл|останов|держ|подним|подними|опуска|опусти|выровн|выпрям|сгиб|согни|контрол|уменьш|сократ|остав|постав|поправ|перестав|черед|развед|развод|огранич|вытяг|вытян|не тяни|не задирай|ровнее|ниже|выше|глубже|синхрон|вместе|одновременно|расслаб|задерж|покажи|поверн|ложись|ляг|встань|выравн|сохраня|начни|стой|смотри|направ', re.I)

def _goal_valid(text, code):
    if not code or code not in GOALS: return bool(_COMMAND.search(text))
    if not re.search(GOALS[code][1],text,re.I) or not _COMMAND.search(text): return False
    if code=='lateralraise_incomplete_sequence':
        return bool(re.search(r'впер[её]д.*сторон.*(?:вниз|опуст)',text,re.I))
    if code in ('curl_asymmetry','lateralraise_asymmetry') and re.search(r'поочер[её]д|по очереди|одной рук',text,re.I): return False
    if code.endswith('back_knee_not_bent') and not (re.search(r'задн',text,re.I) and re.search(r'сгиб|согни|ниже',text,re.I)): return False
    if code.endswith('hips_sagging') and re.search(r'опуст[иь]|опускай|таз ниже',text,re.I) and not re.search(r'не опус',text,re.I): return False
    if code in ('pushup_hips_too_high','plank_hips_too_high','sideplank_hips_too_high','bridge_hips_too_high') and re.search(r'подними таз|таз выше|поднимай таз',text,re.I) and not re.search(r'не подним',text,re.I): return False
    if code.endswith('not_high_enough') or code.endswith('hips_sagging'):
        if re.search(r'(?:опусти|опускай|ниже)',text,re.I) and not re.search(r'выше|подним|вытяг|вытян|вертикал|сгиб',text,re.I): return False
    if code.endswith('too_high') and re.search(r'выше|подними|поднимай',text,re.I) and not re.search(r'не выше|не подним|опуст|ниже|огранич|останавливай|не завод',text,re.I): return False
    if code.endswith('excessive_lean') and (_lunge_mismatch(text) or re.search(r'наклонись|наклоняйся сильнее',text,re.I)): return False
    if code.endswith('knees_bent') and re.search(r'согни|сгибай|блокируй',text,re.I) and not re.search(r'не блокируй|не сгибай',text,re.I): return False
    if code.startswith('superman_') and code.endswith(('not_high_enough','too_high')) and re.search(r'выше корпуса|выше линии корпуса',text,re.I) and not re.search(r'не выше',text,re.I): return False
    if code=='elbows_flared' and re.search(r'разведи локти|локти шире|отводи локти',text,re.I) and not re.search(r'не отвод',text,re.I): return False
    if code=='legraise_not_high_enough' and re.search(r'до вертикали|к вертикали|у вертикали',text,re.I) and re.search(r'подним|останавл|останов|доводи',text,re.I): return True
    if code=='legraise_asymmetry' and (not re.search(r'вместе|одновременно|синхрон',text,re.I) or re.search(r'поочер[её]д|по очереди|одну ног',text,re.I)): return False
    if code=='legraise_too_high':
        if not re.search(r'вертикал|не завод|не тяни.*голов|не выше',text,re.I): return False
        if re.search(r'(?<!не )заводи\w*.*к голов|(?<!не )поднимай\w*.*выше вертикал|(?<!не )подними\w*.*выше вертикал',text,re.I): return False
    if code=='legraise_lower_back_lift' and re.search(r'подними таз|оторви таз',text,re.I) and not re.search(r'не подним|не отры',text,re.I): return False
    if code=='superman_not_crossed' and not re.search(r'противополож|перекр[её]ст',text,re.I): return False
    if code=='lateralraise_shoulders_raised' and re.search(r'подними плечи|плечи выше|плечи к ушам',text,re.I) and not re.search(r'не подним|не тяни',text,re.I): return False
    return True

def _pose_valid(text, goal):
    if not _COMMAND.search(text): return False
    rules=(('отжиман',r'рук|отжиман|локт'),('четвереньк',r'четвереньк|колен.*рук|рук.*колен'),('боковую планку',r'бок|предплеч'),('планку',r'планк|предплеч'),('стопу',r'стоп|пятк'),('руки',r'рук'),('ноги',r'ног'),('ляг',r'ляг|ложись|спин|пол'),('встань',r'встан|стой|выпрям'))
    for word,pattern in rules:
        if word in goal.casefold(): return bool(re.search(pattern,text,re.I))
    return False

def _top_errors(payload):
    codes=payload.get('error_codes',{})
    ranked=[c for c,n in sorted(codes.items(),key=lambda kv:(-kv[1],kv[0])) if n>0 and c in GOALS]
    priority=[c for c in ('legraise_too_high','legraise_asymmetry') if c in ranked]
    return (priority+[c for c in ranked if c not in priority])[:3]

def _final_facts(payload):
    s=payload.get('statistics',{}); text=_final_prefix(payload)
    errors=s.get('error_registrations',{})
    labels=[str(k).lower() for k,v in sorted(errors.items(),key=lambda kv:-kv[1]) if v>0][:3]
    if labels: text+='Главные ошибки: '+ '; '.join(labels)+'. '
    elif sum(s.get(k,0) for k in ('correct_reps','good_seconds'))>0: text+='Подтверждённых ошибок нет. '
    if s.get('result_type')!='duration':
        record=int(payload.get('longest_correct_reps',0))
        if record>=3: text+=f'Лучшая серия по технике — {record} подряд. '
    if payload.get('longest_same_side_run',0)>=3 and s.get('exercise_id') in (3,8,12):
        text+=f"До {int(payload['longest_same_side_run'])} подряд одной стороной. "
    elif s.get('exercise_id') in (3,8,12):
        sides=s.get('side_counts',{})
        if abs(sides.get('left',0)-sides.get('right',0))>=3: text+='Стороны распределены неравномерно. '
    a,b=payload.get('first_interval'),payload.get('last_interval')
    if a and b:
        na=a['correct']+a['incorrect']; nb=b['correct']+b['incorrect']
        if na>=3 and nb>=3 and not a['unassessed'] and not b['unassessed']:
            d=b['correct']/nb-a['correct']/na
            if d>=.20: text+='К концу доля верной техники выросла. '
            elif d<=-.20: text+='К концу доля верной техники снизилась. '
    last=payload.get('last_assessment') or {}
    if last.get('incorrect',0)==0 and last.get('unassessed',0)==0 and last.get('correct',0)>0 and s.get('result_type')!='duration': text+='Последнее движение верное. '
    # Stay below Fish Audio's 500-character input; leave room for genuine advice.
    return _complete_text(text.strip(),350,12)+' '

def _clean_reply(raw, finish_reason, limit, sentences):
    text=_extract(raw)
    if finish_reason=='length':
        # A clipped sentence can change the direction of a correction.
        raise ValueError('Незавершённый ответ LLM')
    if text[-1] not in '.!?…' and len(text)<=limit: text+='.'
    text=_complete_text(text,limit,sentences)
    if not text or _BAD.search(text) or _NUMBER_RE.search(text):
        raise ValueError('Ответ не соответствует фактам или формату')
    return text

# Topic cues guide live generation, not canned voice responses.
_STYLE_TOPICS={1:'колени, амплитуда, корпус',2:'локти, линия корпуса',3:'колени, баланс',4:'таз, линия корпуса',5:'корпус, амплитуда',6:'геометрия корпуса, таз',7:'симметрия, линия корпуса',8:'колени, баланс',9:'пятки, голеностоп',10:'плечи, траектория рук',11:'вертикаль, синхронность ног',12:'перекрёстное движение, симметрия',13:'бицепсы, локти, амплитуда'}


def _advice_covers(text, code):
    # Avoid treating a mention in a different sentence as a correction.
    return any(_goal_valid(p,code) for p in re.findall(r'[^.!?…]+[.!?…]+',text))


def get_comment(payload, *, allow_fallback=True, request_timeout=None, repair=False):
    if not enabled(): raise RuntimeError('RouterAI пока не настроен')
    final=payload.get('type')=='итоги тренировки'
    focus=payload.get('focus'); code=payload.get('focus_error_code')
    stats=payload.get('statistics',{})
    request={'exercise_id':payload.get('exercise_id',stats.get('exercise_id')),'exercise_name':stats.get('exercise_name',payload.get('exercise')),'focus':focus}
    prefix=''; goal_codes=[]
    if final:
        prefix=_final_facts(payload); goal_codes=_top_errors(payload)
        request.update(type='итоги тренировки',statistics=stats,correction_goals=[GOALS[c][0] for c in goal_codes],longest_same_side_run=payload.get('longest_same_side_run',0),longest_correct_reps=payload.get('longest_correct_reps',0),last_assessment=payload.get('last_assessment'))
        prompt=FINAL; limit=min(115,500-len(prefix)); tokens=70
        if repair: prompt+=' Напиши только конкретную короткую команду по первой цели, без объяснений и метафор.'
        if stats.get('exercise_id')==11:
            prompt+=' Для подъёмов ног лёжа обе ноги двигаются одновременно, верхняя точка — вертикаль, не к голове. Не советуй чередовать ноги.'
        if any(c.startswith(('plank_hips_','sideplank_hips_')) for c in goal_codes):
            prompt+=' Для таза ориентир — прямая линия тела, не произвольная комфортная высота. Если таз и провисал, и поднимался, достаточно одной команды выровнять его.'
    elif focus=='исходное положение':
        request['correction_goal']=payload['pose_goal']; prompt=POSE; limit=85; tokens=48
    elif focus in ('ошибка','серия ошибок','переменная техника'):
        request['focus_error']=payload.get('focus_error'); request['correction_goal']=GOALS.get(code,(payload.get('focus_error') or 'Сохраняй контроль движения.',))[0]; request['focus_error_code']=code
        prefix=_mid_prefix(payload) if focus=='серия ошибок' else ''
        prompt=STRICT if focus=='серия ошибок' else WARNING; limit=85; tokens=50
    elif focus=='баланс сторон':
        prefix=_mid_prefix(payload); request['balance_kind']=payload.get('balance_kind'); prompt=BALANCE; limit=55; tokens=42
    else:
        # Positive comments cannot see old errors or cumulative statistics.
        request['confirmed_fact']='правильное удержание' if focus=='длительное правильное удержание' else 'последние оценённые движения правильные'
        if focus=='длительное правильное удержание': prefix=_mid_prefix(payload)
        if focus in ('улучшение','стабильная техника'):
            prefix=_mid_prefix(payload)
        # Count is occasional and refers to a completed interval, never guessed by LLM.
        prompt=HOLD_PRAISE if focus=='длительное правильное удержание' else MID; limit=45 if focus=='длительное правильное удержание' else (55 if prefix else 65); tokens=42
    if not final:
        request['style_topic']=_STYLE_TOPICS.get(request['exercise_id'],'геометрия движения')
        if focus in ('улучшение','стабильная техника','длительное правильное удержание'):
            prompt+=' Предпочитай сухую короткую похвалу о движении, без обещаний здоровья. Не повторяй недавнюю похвалу.'
        previous=[i.get('text','') for i in payload.get('previous_comments',[]) if isinstance(i,dict)]
        # Past criticism must not leak into positive commentary.
        if focus in ('ошибка','серия ошибок') and code:
            previous=[x for x in previous if _goal_valid(x,code)]
        elif focus in ('улучшение','стабильная техника','длительное правильное удержание'):
            previous=[i.get('model_body',i.get('text','')) for i in payload.get('previous_comments',[]) if isinstance(i,dict) and i.get('focus') in ('улучшение','стабильная техника','длительное правильное удержание') and not _NUMBER_RE.search(i.get('model_body',i.get('text','')))]
        else: previous=[]
        if previous: request['avoid_repeating']=previous[-1:]
        if focus in ('улучшение','стабильная техника'):
            request['confirmed_fact']='последние движения выполнены без зарегистрированных ошибок; оцени только их, не весь подход'
        # Budget applies to the entire spoken message, including verified counts.
        if focus not in ('баланс сторон','длительное правильное удержание'):
            limit=min(limit, max(20, (90 if prefix else 70)-len(prefix)))
    if not final and focus=='серия ошибок' and stats.get('result_type')=='duration':
        prompt=STRICT+' Длительность добавляет программа. Короткая ирония допустима, если вся команда помещается. Без времени и чисел.'
        limit=min(limit,55)
    if repair and not final:
        prompt+=' Предыдущий ответ не прошёл проверку. Сейчас ответь проще: одна фраза, 3–6 слов, без чисел, без метафор. При похвале только одобрение, при ошибке только точная команда из correction_goal.'
        tokens=32
    client=_get_client(); started=time.monotonic()
    try:
        response=client.chat.completions.create(model=os.environ['ROUTERAI_MODEL'],messages=[{'role':'system','content':SYSTEM+'\n'+prompt},{'role':'user','content':json.dumps(prepare_backend_result(request),ensure_ascii=False,separators=(',',':'))}],max_tokens=tokens,temperature=.45,**({'timeout':request_timeout} if request_timeout is not None else {}))
        print(f'[Timing] RouterAI ({"final" if final else "mid"}): {time.monotonic()-started:.2f} s',flush=True)
        usage=getattr(response,'usage',None)
        if usage is not None: print(f'[LLM] input={usage.prompt_tokens}; output={usage.completion_tokens}; total={usage.total_tokens}',flush=True)
        choice=response.choices[0]
        raw=choice.message.content or ''
        reason=getattr(choice,'finish_reason',None)
        # A complete two-sentence joke + command may be shortened to its command.
        # Never salvage truncated output or drop a clause that reverses meaning.
        sentence_limit=2 if final else 1
        if not final and focus in ('ошибка','серия ошибок','переменная техника') and reason=='stop':
            full=_extract(raw)
            if full[-1] not in '.!?…': full+='.'
            parts=re.findall(r'[^.!?…]+[.!?…]+',full)
            if len(parts)==2 and not _BAD.search(full) and not _COMMAND.search(parts[0]):
                tail=parts[-1].strip()
                if _goal_valid(tail,code) and not _NUMBER_RE.search(tail):
                    if len(full)<=limit and len((prefix+full).split())<=(12 if prefix else 10) and not _NUMBER_RE.search(full):
                        raw=full; sentence_limit=2
                    else: raw=tail
        text=_clean_reply(raw,reason,limit,sentence_limit)
        if final:
            if not goal_codes and not (stats.get('correct_reps',0) or stats.get('good_seconds',0)) and re.search(r'отличн|молодец|прекрасн|без ошибок|верно|правильно',text,re.I):
                raise ValueError('Нет подтверждённых правильных движений')
            # The verified core is always present; the advice is generated by LLM.
            if (stats.get('exercise_id')==11 or 'подъём' in str(stats.get('exercise_name','')).casefold() and 'ног' in str(stats.get('exercise_name','')).casefold()) and re.search(r'чередуй ноги|чередуй стороны|поочер[её]дно|по очереди|по одной ноге',text,re.I):
                raise ValueError('Для подъёмов ног требуется одновременное движение')
            if stats.get('exercise_id')==11 and re.search(r'(?<!не )заводи\w*.*к голов|(?<!не )поднимай\w*.*выше вертикал|(?<!не )подними\w*.*выше вертикал',text,re.I):
                raise ValueError('Противоречивое направление подъёма ног')
            if goal_codes and not any(_advice_covers(text,c) for c in goal_codes): raise ValueError('Итог без конкретной коррекции подтверждённых ошибок')
            for other_code in goal_codes:
                if not _advice_covers(text,other_code):
                    # Preserve genuine model wording; add only missing verified cues.
                    extra=' '+GOALS[other_code][0]
                    if len(prefix+text+extra)<=500: text+=extra
            if payload.get('error_codes',{}).get('head_down',0)>0 and not re.search(r'голов|ше[яию]|подбород',text,re.I):
                advice=' Голову держи на линии корпуса.'
                if len(prefix+text+advice)<=500: text+=advice
            if stats.get('exercise_id') in (3,8,12) and (payload.get('longest_same_side_run',0)>=3 or abs(stats.get('side_counts',{}).get('left',0)-stats.get('side_counts',{}).get('right',0))>=3):
                if not re.search(r'черед|смен|равномер',text,re.I):
                    advice=' Чередуй противоположные руку и ногу.' if stats.get('exercise_id')==12 else ' Чередуй ноги.'
                    if len(prefix+text+advice)<=500: text+=advice
            if stats.get('exercise_id')==7 and abs(stats.get('side_seconds',{}).get('left',0)-stats.get('side_seconds',{}).get('right',0))>=20:
                advice=' Распредели время на обе стороны, отдыхая между ними.'
                if len(prefix+text+advice)<=500 and not re.search(r'равномер|обе сторон',text,re.I): text+=advice
        elif focus=='баланс сторон':
            if not prefix: raise ValueError('Нет подтверждённого баланса')
            text=_balance_instruction(payload)+(' '+_balance_comment(text) if _balance_comment(text) else '')
        elif focus in ('ошибка','серия ошибок','переменная техника'):
            if code=='curl_not_high_enough' and re.search(r'локт|локот',text,re.I) and re.search(r'отвод|держ|не двиг|прижм|фиксир|не развод',text,re.I):
                # A short independent amplitude command may be kept, never a second
                # correction about elbows when only amplitude was detected.
                first=re.split(r'[,;—]',text,maxsplit=1)[0].strip()+'.'
                if re.search(r'локт|локот',first,re.I) or not _goal_valid(first,code):
                    raise ValueError('Лишняя коррекция локтей')
                text=first
            if not _goal_valid(text,code):
                raise ValueError('Реплика не соответствует направлению коррекции')
            if code in ('plank_hips_sagging','sideplank_hips_sagging','plank_hips_too_high','sideplank_hips_too_high'):
                if re.search(r'голов|ше[яию]|колен|локт|плечи подним',text,re.I):
                    raise ValueError('Лишняя коррекция другого сустава')
                direction=r'подним|приподним|выше' if code.endswith('sagging') else r'опуст|опуска|ниже'
                if not re.search(direction+r'|выровн|выравн|прямую линию|линию корпуса',text,re.I):
                    raise ValueError('Нет направления коррекции таза')
        elif focus=='исходное положение' and not _pose_valid(text,payload['pose_goal']): raise ValueError('Нет конкретной подсказки для исходной позы')
        elif focus in ('улучшение','стабильная техника','длительное правильное удержание'):
            # Neutral continuation is not a new biomechanical correction.
            check=re.sub(r'\b(?:держи так|так держать|продолжай так|сохраняй эту позу)\b','',text,flags=re.I)
            if re.search(r'\bно\b|ошиб|неправиль|не расслаб|выше|ниже|согнут|устал|следи|держи|не забывай|подним|опуст|выровн|выпрям|согни|напряги|не прогиб|поправ|контролируй|дыши|не задерж',check,re.I): raise ValueError('Похвала содержит неподтверждённую коррекцию')
        if not final and focus not in ('баланс сторон','длительное правильное удержание'):
            max_words=12 if prefix else (8 if focus in ('улучшение','стабильная техника') else 10)
            # A long or incomplete instruction is not passed to Fish Audio.
            if len((prefix+text).split())>max_words or len(prefix+text)>(90 if prefix else 70):
                raise ValueError('Слишком длинная голосовая реплика')
        if not final and focus=='длительное правильное удержание' and (len(text.split())>6 or len((prefix+text).split())>11 or len(prefix+text)>85):
            raise ValueError('Слишком длинная похвала удержания')
        return (prefix+text).strip()
    except Exception as exc:
        print('[LLM] Ответ отклонён:',type(exc).__name__,str(exc) if isinstance(exc,ValueError) else '',flush=True)
        if final and allow_fallback: return _fallback_final(payload)
        raise

def get_feedback(exercise_name,error_text):
    if not error_text: return ''
    try: return get_comment({'type':'подсказка','exercise':exercise_name,'focus':'ошибка','focus_error':error_text})
    except Exception: return error_text
