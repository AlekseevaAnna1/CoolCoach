"""RouterAI: краткая персональная обратная связь по измеренной статистике."""
import json
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / '.env')

SYSTEM = ('Ты виртуальный фитнес-тренер CoolCoach. Говори по-русски, на ты. '
          'Строгий сухой юмор и лёгкая ирония над движением, без оскорблений. '
          'Используй только переданные измерения. Не придумывай повторы, секунды, диагнозы, '
          'усталость, боль или ошибки. Неопределённую технику не называй ошибочной или правильной. '
          'Количество регистраций ошибок не равно числу ошибочных повторов. '
          'Для планки речь о секундах, а не о повторениях. Не задавай целевое число повторов. '
          'Не предлагай делать упражнения через боль. Один конкретный совет, если он обоснован. '
          'Только текст для озвучки, без markdown. Для промежуточного комментария максимум 2 коротких '
          'предложения; для итогов максимум 4 коротких предложения, до 420 символов.')

def enabled():
    return bool(os.getenv('ROUTERAI_API_KEY','').strip() and os.getenv('ROUTERAI_MODEL','').strip())

def get_comment(payload):
    if not enabled():
        raise RuntimeError('RouterAI пока не настроен')
    from openai import OpenAI
    client=OpenAI(api_key=os.environ['ROUTERAI_API_KEY'],base_url='https://routerai.ru/api/v1',timeout=15.0,max_retries=0)
    try:
        response=client.chat.completions.create(model=os.environ['ROUTERAI_MODEL'],
            messages=[{'role':'system','content':SYSTEM},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}],
            max_tokens=220,temperature=.6)
        text=(response.choices[0].message.content or '').strip()
        if not text or len(text)>500:
            raise RuntimeError('Пустой или слишком длинный ответ RouterAI')
        return text
    finally:
        client.close()

def get_feedback(exercise_name,error_text):
    if not error_text: return ''
    try: return get_comment({'type':'подсказка','exercise':exercise_name,'error':error_text})
    except Exception: return error_text
