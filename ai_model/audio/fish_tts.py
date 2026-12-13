"""Только проверенный пользователем бесплатный endpoint. Без платного fallback."""
import os
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / '.env')

def synthesize(text):
    key = os.getenv('FISH_API_KEY','').strip()
    voice = os.getenv('FISH_VOICE_ID','').strip()
    if not key or not voice:
        raise RuntimeError('Не заполнены FISH_API_KEY / FISH_VOICE_ID')
    if not text.strip() or len(text)>500:
        raise ValueError('Реплика должна содержать от 1 до 500 символов')
    response = requests.post('https://api.fish.audio/v1/tts',
        headers={'Authorization':f'Bearer {key}','Content-Type':'application/json','model':'s3-pro-free'},
        json={'text':text,'reference_id':voice,'format':'mp3'},timeout=(30,90))
    if response.status_code != 200:
        raise RuntimeError(f'Fish Audio HTTP {response.status_code}')
    data = response.content
    if not (data.startswith(b'ID3') or (len(data)>2 and data[0]==255 and data[1]&224==224)):
        raise RuntimeError('Fish Audio не вернул корректный MP3')
    return data
