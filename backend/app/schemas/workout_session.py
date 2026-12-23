from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.session_error import SessionErrorCreate, SessionErrorRead


class WorkoutSessionCreate(BaseModel):
    exercise_id: int
    started_at: datetime
    duration_sec: int = Field(ge=0)
    total_reps: int = Field(ge=0)
    correct_reps: int | None = Field(default=None, ge=0)
    incorrect_reps: int | None = Field(default=None, ge=0)
    unassessed_reps: int | None = Field(default=None, ge=0)
    errors: list[SessionErrorCreate] = Field(default_factory=list)

    @model_validator(mode="after")
    def quality_counts_match_total(self) -> "WorkoutSessionCreate":
        values = (self.correct_reps, self.incorrect_reps, self.unassessed_reps)
        if all(value is None for value in values):
            return self
        if any(value is None for value in values):
            raise ValueError(
                "correct_reps, incorrect_reps and unassessed_reps must be sent together"
            )
        if self.correct_reps + self.incorrect_reps + self.unassessed_reps != self.total_reps:
            raise ValueError(
                "correct_reps + incorrect_reps + unassessed_reps must equal total_reps"
            )
        return self


# Ответ сервера после сохранения законченной тренировки.
class WorkoutSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    session_id: int
    user_id: int
    exercise_id: int
    started_at: datetime
    duration_sec: int
    total_reps: int
    correct_reps: int | None = None
    incorrect_reps: int | None = None
    unassessed_reps: int | None = None
    session_errors: list[SessionErrorRead] = Field(default_factory=list)


# Карточка тренировки за выбранный день календаря.
class WorkoutHistoryItem(BaseModel):
    session_id: int
    exercise_name: str
    started_at: datetime
    duration_sec: int = Field(ge=0)
    total_reps: int = Field(ge=0)
    correct_reps: int | None = Field(
        default=None,
        ge=0,
        description="Правильные повторения или хорошие секунды удержания. null, если статистика не сохранена.",
    )
    incorrect_reps: int | None = Field(
        default=None,
        ge=0,
        description="Неправильные повторения или плохие секунды удержания. null, если статистика не сохранена.",
    )
    unassessed_reps: int | None = Field(
        default=None,
        ge=0,
        description="Неоценённые повторения или секунды. null, если статистика не сохранена.",
    )
    error_count: int = Field(ge=0, description="Сумма error_count по всем типам ошибок этой тренировки.")
