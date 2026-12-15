from pydantic import BaseModel, Field


# Первое сообщение живой тренировки: токен и номер упражнения.
class LiveStart(BaseModel):
    token: str
    exercise_id: int = Field(ge=1, le=13)


# Одна точка MediaPipe. Пропущенные z и достоверность не подменяются.
class LivePoint(BaseModel):
    x: float
    y: float
    z: float | None = None
    visibility: float | None = None
    presence: float | None = None


# Ответ на каждый кадр. Голос приходит отдельными событиями audio_offer.
class LiveFrame(BaseModel):
    counter: int
    errors: list[str]
    speech: str = ""


# Ошибка для итогового POST /workouts.
class LiveErrorRecord(BaseModel):
    error_type: str
    error_count: int
    first_occurred_sec: int


# Итог, который приложение сохраняет отдельным HTTP-запросом.
class LiveSummary(BaseModel):
    counter: int
    duration_sec: int
    errors: list[LiveErrorRecord]
