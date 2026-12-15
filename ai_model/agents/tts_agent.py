"""Existing gTTS/pygame adapter; not activated by the workout runner.
Audio initialization is lazy; playback serialized to avoid mixer conflicts.
The final queue/cooldown/cache and provider will be implemented separately.
"""
import io
import threading

_audio_lock = threading.Lock()


def _speak_worker(text):
    try:
        from gtts import gTTS
        import pygame
        with _audio_lock:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            tts = gTTS(text=text, lang='ru')
            fp = io.BytesIO()
            tts.write_to_fp(fp)
            fp.seek(0)
            pygame.mixer.music.load(fp)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                pygame.time.Clock().tick(10)
    except Exception as e:
        print(f"Ошибка озвучки: {type(e).__name__}")


def speak(text):
    if not text:
        return
    thread = threading.Thread(target=_speak_worker, args=(text,), daemon=True)
    thread.start()
