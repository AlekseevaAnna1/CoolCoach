from pydantic import BaseModel, Field


# Первое сообщение живой тренировки: токен и номер упражнения.
class LiveStart(BaseModel):
    token: str
    exercise_id: int = Field(ge=1, le=15)


# Одна точка тела в долях кадра, от 0 до 1.
class LivePoint(BaseModel):
    x: float
    y: float


# Ответ на каждый кадр. speech — фраза тренера по первой ошибке.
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
