"""Existing KodikRouter adapter, still disabled in the workout runner."""
import os
from pathlib import Path

_cache = {}
_client = None


def _get_client():
    global _client
    if _client is None:
        from openai import OpenAI
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / '.env')
        _client = OpenAI(base_url="https://api.kodikrouter.ru/v1", api_key=os.getenv("KODIK_API_KEY"))
    return _client


def get_feedback(exercise_name, error_text):
    if not error_text:
        return ""
    cache_key = f"{exercise_name}_{error_text}"
    if cache_key in _cache:
        return _cache[cache_key]
    try:
        response = _get_client().chat.completions.create(
            model="openai/gpt-4o-mini",
            messages=[
                {"role": "system", "content": "Ты профессиональный фитнес-тренер. Дай короткую (до 10 слов), четкую и мотивирующую подсказку на русском языке."},
                {"role": "user", "content": f"Упражнение: {exercise_name}. Ошибка: {error_text}"}
            ],
            temperature=0.7,
            max_tokens=30
        )
        text = response.choices[0].message.content.strip()
        _cache[cache_key] = text
        return text
    except Exception as e:
        print(f"\n[!] Ошибка LLM (KodikRouter): {type(e).__name__}")
        return error_text
