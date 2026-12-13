from exercises import (
    Squat, PushUp, Lunge, GluteBridge, Crunch, Plank, SidePlank, ReverseLunge, CalfRaise, LateralRaise, LegRaise, Superman, DumbbellCurl
)

EXERCISES = [
    ("1",  "Приседания",                 Squat),
    ("2",  "Отжимания",                  PushUp),
    ("3",  "Выпады",                     Lunge),
    ("4",  "Ягодичный мостик",           GluteBridge),
    ("5",  "Пресс (подъёмы корпуса)",    Crunch),
    ("6",  "Планка",                     Plank),
    ("7",  "Боковая планка",             SidePlank),
    ("8",  "Обратные выпады",            ReverseLunge),
    ("9",  "Подъёмы на носки",           CalfRaise),
    ("10", "Разведение гантелей",        LateralRaise),
    ("11", "Подъёмы ног лёжа",           LegRaise),
    ("12", "«Супермен»",                 Superman),
    ("13", "Сгибание рук с гантелями",   DumbbellCurl),
]


def create_exercise(exercise_id, *, pushup_mode="classic", posture_enabled=True):
    """ID локального каталога (сопоставление с БД пока не согласовано)."""
    selected = next((item for item in EXERCISES if item[0] == str(exercise_id)), None)
    if selected is None:
        raise ValueError(f"Unknown exercise ID: {exercise_id}")
    _, name, cls = selected
    exercise = cls(mode=pushup_mode) if cls is PushUp else cls()
    if isinstance(exercise, Squat):
        exercise.posture_enabled = posture_enabled
    return name, exercise
