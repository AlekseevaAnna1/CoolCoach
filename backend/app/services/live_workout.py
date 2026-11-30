import asyncio
import sys
import time
from pathlib import Path

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import TypeAdapter, ValidationError

from app.database import SessionLocal
from app.models.user import User
from app.schemas.live_workout import LiveErrorRecord, LiveFrame, LivePoint, LiveStart, LiveSummary
from app.services.security import read_access_token_subject

AI_MODEL_DIR = Path(__file__).resolve().parents[3] / "ai_model"
POINT_COUNT = 33
SPEECH_INTERVAL_SEC = 2
EXERCISE_NAMES = {
    1: "Приседания",
    2: "Отжимания",
    3: "Выпады",
    4: "Ягодичный мостик",
    5: "Пресс (подъёмы корпуса)",
    6: "Планка",
    7: "Боковая планка",
    8: "Обратные выпады",
    9: "Подъёмы на носки",
    10: "Разведение гантелей",
    11: "Подъёмы ног лёжа",
    12: "Альпинист",
    13: "Супермен",
    14: "Сгибание рук с гантелями",
    15: "Велосипед",
}


class Landmark:
    def __init__(self, x: float, y: float) -> None:
        self.x = x
        self.y = y


def _exercise_classes() -> dict[int, type]:
    model_dir = str(AI_MODEL_DIR)
    if model_dir not in sys.path:
        sys.path.append(model_dir)
    from exercises import (
        BicycleCrunch,
        CalfRaise,
        Crunch,
        DumbbellCurl,
        GluteBridge,
        LateralRaise,
        LegRaise,
        Lunge,
        MountainClimber,
        Plank,
        PushUp,
        ReverseLunge,
        SidePlank,
        Squat,
        Superman,
    )

    return {
        1: Squat,
        2: PushUp,
        3: Lunge,
        4: GluteBridge,
        5: Crunch,
        6: Plank,
        7: SidePlank,
        8: ReverseLunge,
        9: CalfRaise,
        10: LateralRaise,
        11: LegRaise,
        12: MountainClimber,
        13: Superman,
        14: DumbbellCurl,
        15: BicycleCrunch,
    }


def _coach_phrase(exercise_name: str, error_text: str) -> str:
    model_dir = str(AI_MODEL_DIR)
    if model_dir not in sys.path:
        sys.path.append(model_dir)
    try:
        from llm_agent import get_feedback
    except Exception:
        return error_text
    return get_feedback(exercise_name, error_text)


async def _speech_for(exercise_name: str, errors: list[str], state: dict[str, float | str]) -> str:
    if not errors:
        return ""
    phrase = errors[0]
    now = time.monotonic()
    same_phrase = state.get("phrase") == phrase
    if same_phrase and now - float(state.get("at", 0)) < SPEECH_INTERVAL_SEC:
        return str(state.get("speech", phrase))
    speech = await asyncio.to_thread(_coach_phrase, exercise_name, phrase)
    state["phrase"] = phrase
    state["at"] = now
    state["speech"] = speech
    return speech


async def _token_is_valid(token: str) -> bool:
    subject = read_access_token_subject(token)
    if subject is None or not subject.isdigit():
        return False
    async with SessionLocal() as db:
        user = await db.get(User, int(subject))
    return user is not None


# Ведёт одну живую тренировку до сообщения stop или закрытия соединения.
async def handle_live_workout(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        raw_start = await websocket.receive_json()
    except WebSocketDisconnect:
        return
    try:
        start = LiveStart.model_validate(raw_start)
    except ValidationError:
        await websocket.send_json({"detail": "Expected token and exercise_id from 1 to 15"})
        await websocket.close(code=1008)
        return
    if not await _token_is_valid(start.token):
        await websocket.send_json({"detail": "Invalid token"})
        await websocket.close(code=1008)
        return

    exercise = _exercise_classes()[start.exercise_id]()
    exercise_name = EXERCISE_NAMES[start.exercise_id]
    started = time.monotonic()
    points_adapter = TypeAdapter(list[LivePoint])
    speech_state: dict[str, float | str] = {}
    try:
        while True:
            message = await websocket.receive_json()
            if not isinstance(message, dict):
                await websocket.send_json({"detail": "Expected a JSON object"})
                continue
            if message.get("type") == "stop":
                summary = LiveSummary(
                    counter=exercise.counter,
                    duration_sec=int(time.monotonic() - started),
                    errors=[
                        LiveErrorRecord(
                            error_type=error_type,
                            error_count=stats["count"],
                            first_occurred_sec=int(round(stats["first_sec"])),
                        )
                        for error_type, stats in exercise.error_stats.items()
                    ],
                )
                await websocket.send_json(summary.model_dump())
                await websocket.close()
                return
            if not message.get("points"):
                await websocket.send_json(LiveFrame(counter=exercise.counter, errors=[]).model_dump())
                continue
            try:
                points = points_adapter.validate_python(message["points"])
            except ValidationError:
                await websocket.send_json({"detail": "Expected 33 points with x and y"})
                continue
            if len(points) != POINT_COUNT:
                await websocket.send_json({"detail": "Expected 33 points with x and y"})
                continue
            landmarks = [Landmark(point.x, point.y) for point in points]
            workout_time = time.monotonic() - started
            exercise.process(landmarks, workout_time)
            errors = list(exercise.current_errors)
            speech = await _speech_for(exercise_name, errors, speech_state)
            frame = LiveFrame(counter=exercise.counter, errors=errors, speech=speech)
            await websocket.send_json(frame.model_dump())
    except WebSocketDisconnect:
        return
