import { API_URL } from './client';
import { getAccessToken } from './auth';

export function connectLiveWorkout({
  exerciseId,
  onOpen,
  onFrame,
  onResult,
  onError,
  onClose,
}) {
  const token = getAccessToken();

  if (!token) {
    throw new Error('Войдите в аккаунт');
  }

  const wsUrl = API_URL.replace(/^http/, 'ws');

  const socket = new WebSocket(
    `${wsUrl}/workouts/live`
  );

  socket.onopen = () => {
    socket.send(JSON.stringify({
      token: token,
      exercise_id: Number(exerciseId),
    }));

    onOpen?.();
  };

  socket.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);

      if (data.detail) {
        onError?.(data.detail);
        return;
      }

      if (typeof data.duration_sec === 'number') {
        onResult?.(data);
      } else {
        onFrame?.(data);
      }
    } catch (error) {
      onError?.('Ошибка обработки ответа сервера');
    }
  };

  socket.onerror = () => {
    onError?.('Ошибка подключения к WebSocket');
  };

  socket.onclose = (event) => {
    onClose?.(event);
  };

  return {
    sendPoints(points) {
      if (
        socket.readyState === WebSocket.OPEN &&
        points.length === 33
      ) {
        socket.send(JSON.stringify({
          points: points.map(point => ({
            x: point.x,
            y: point.y,
          })),
        }));
      }
    },

    stop() {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({
          type: 'stop',
        }));
      }
    },

    close() {
      socket.close();
    },
  };
}