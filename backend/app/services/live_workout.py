import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import TypeAdapter, ValidationError

from app.database import SessionLocal
from app.models.user import User
from app.schemas.live_workout import LiveFrame, LivePoint, LiveStart
from app.services.security import read_access_token_subject

AI_MODEL_DIR = Path(__file__).resolve().parents[3] / "ai_model"
POINT_COUNT = 33
ACK_STATES = {"playing", "ended", "error"}


class Landmark:
    def __init__(
        self,
        x: float,
        y: float,
        z: float | None,
        visibility: float | None,
        presence: float | None,
    ) -> None:
        self.x = x
        self.y = y
        self.z = z
        self.visibility = visibility
        self.presence = presence


def _load_ai():
    model_dir = str(AI_MODEL_DIR)
    if model_dir not in sys.path:
        sys.path.append(model_dir)
    from audio.remote_audio import RemoteAudioChannel
    from audio.voice_agent import VoiceCoach
    from core.integration import export_result, local_exercise_id
    from core.workout_session import WorkoutSession

    return WorkoutSession, local_exercise_id, export_result, VoiceCoach, RemoteAudioChannel


def _landmarks(points: list[LivePoint]) -> list[Landmark]:
    return [
        Landmark(point.x, point.y, point.z, point.visibility, point.presence)
        for point in points
    ]


def _counter(result: dict) -> int:
    if result.get("result_type") == "duration":
        return int(result.get("hold_seconds") or 0)
    return int(result.get("total_reps") or 0)


def _aspect_ratio(message: dict) -> float | None:
    width = message.get("width")
    height = message.get("height")
    if width is None and height is None:
        return None
    try:
        width_value = float(width)
        height_value = float(height)
    except (TypeError, ValueError):
        return None
    if width_value <= 0 or height_value <= 0:
        return None
    return width_value / height_value


async def _send_audio(websocket: WebSocket, channel) -> None:
    for event in channel.poll_events():
        await websocket.send_json(event)


def _acknowledge(channel, message: dict) -> bool:
    audio_id = message.get("audio_id")
    state = message.get("state")
    if not isinstance(audio_id, str) or state not in ACK_STATES:
        return False
    channel.acknowledge(audio_id, state)
    return True


async def _token_is_valid(token: str) -> bool:
    subject = read_access_token_subject(token)
    if subject is None or not subject.isdigit():
        return False
    async with SessionLocal() as db:
        user = await db.get(User, int(subject))
    return user is not None


async def _finish(websocket: WebSocket, session, voice, channel, started_at: datetime, export_result) -> None:
    result = session.finish()
    try:
        packet = export_result(result, started_at=started_at)
    except ValueError as error:
        await websocket.send_json({"detail": str(error)})
    else:
        await websocket.send_json(
            {
                "type": "workout_finished",
                "workout": packet["workout"],
                "statistics": packet["statistics"],
            }
        )
    task = asyncio.create_task(asyncio.to_thread(voice.finish, result))
    try:
        while not task.done():
            await _send_audio(websocket, channel)
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            except WebSocketDisconnect:
                channel.close()
                break
            if isinstance(message, dict) and message.get("type") == "ack":
                _acknowledge(channel, message)
        await task
        await _send_audio(websocket, channel)
    finally:
        channel.close()
        voice.close()


# Ведёт одну живую тренировку до сообщения stop или закрытия соединения.
# Позу считает телефон. PoseDetector на сервере не запускается.
async def handle_live_workout(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        raw_start = await websocket.receive_json()
    except WebSocketDisconnect:
        return
    try:
        start = LiveStart.model_validate(raw_start)
    except ValidationError:
        await websocket.send_json({"detail": "Expected token and exercise_id from 1 to 13"})
        await websocket.close(code=1008)
        return
    if not await _token_is_valid(start.token):
        await websocket.send_json({"detail": "Invalid token"})
        await websocket.close(code=1008)
        return

    WorkoutSession, local_exercise_id, export_result, VoiceCoach, RemoteAudioChannel = _load_ai()
    try:
        local_id = local_exercise_id(start.exercise_id)
    except ValueError:
        await websocket.send_json({"detail": "Expected token and exercise_id from 1 to 13"})
        await websocket.close(code=1008)
        return

    session = WorkoutSession(local_id)
    channel = RemoteAudioChannel(session.session_id)
    voice = VoiceCoach(local_id, player_factory=channel.player, on_summary_event=channel.emit)
    points_adapter = TypeAdapter(list[LivePoint])
    try:
        voice.camera()
        started_at = datetime.now(timezone.utc)
        session.start()
        await _send_audio(websocket, channel)
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=0.2)
            except asyncio.TimeoutError:
                await _send_audio(websocket, channel)
                continue
            if not isinstance(message, dict):
                await websocket.send_json({"detail": "Expected a JSON object"})
                continue
            if message.get("type") == "ack":
                if not _acknowledge(channel, message):
                    await websocket.send_json({"detail": "Expected audio_id and state playing, ended or error"})
                await _send_audio(websocket, channel)
                continue
            if message.get("type") == "stop":
                await _finish(websocket, session, voice, channel, started_at, export_result)
                await websocket.close()
                return
            raw_points = message.get("points")
            if raw_points is None or raw_points == []:
                aspect_ratio = _aspect_ratio(message) or 1.0
                update = session.process_landmarks(None, aspect_ratio=aspect_ratio)
                voice.observe(update, False)
                frame = LiveFrame(counter=_counter(update.result), errors=list(update.result.get("current_errors") or []))
                await websocket.send_json(frame.model_dump())
                await _send_audio(websocket, channel)
                continue
            try:
                points = points_adapter.validate_python(raw_points)
            except ValidationError:
                await websocket.send_json({"detail": "Expected 33 points with x and y"})
                continue
            if len(points) != POINT_COUNT:
                await websocket.send_json({"detail": "Expected 33 points with x and y"})
                continue
            aspect_ratio = _aspect_ratio(message)
            if aspect_ratio is None:
                await websocket.send_json({"detail": "Expected width and height of the source frame"})
                continue
            world = None
            if message.get("world_points") is not None:
                try:
                    world_points = points_adapter.validate_python(message["world_points"])
                except ValidationError:
                    await websocket.send_json({"detail": "Expected 33 world points with x and y"})
                    continue
                if len(world_points) != POINT_COUNT:
                    await websocket.send_json({"detail": "Expected 33 world points with x and y"})
                    continue
                world = _landmarks(world_points)
            try:
                update = session.process_landmarks(
                    _landmarks(points),
                    aspect_ratio=aspect_ratio,
                    world_landmarks=world,
                )
            except ValueError as error:
                await websocket.send_json({"detail": str(error)})
                continue
            voice.observe(update, True)
            frame = LiveFrame(
                counter=_counter(update.result),
                errors=list(update.result.get("current_errors") or []),
            )
            await websocket.send_json(frame.model_dump())
            await _send_audio(websocket, channel)
    except WebSocketDisconnect:
        channel.close()
        voice.close()
        return
    finally:
        channel.close()
        voice.close()
