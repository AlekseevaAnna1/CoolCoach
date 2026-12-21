import { getApiUrl, NO_SERVER_MESSAGE } from './client';
import { getAccessToken } from './auth';
import { createClipPlayer } from '../audio/coachClips';

let keptConnection = null;

export function keepLiveConnection(connection) {
  keptConnection = connection;
}

export function releaseLiveConnection() {
  const connection = keptConnection;
  keptConnection = null;
  connection?.close();
}

export function connectLiveWorkout({
  exerciseId,
  onOpen,
  onFrame,
  onWorkoutFinished,
  onSummaryFailed,
  onError,
  onClose,
}) {
  const token = getAccessToken();
  const apiUrl = getApiUrl();

  if (!token) {
    throw new Error('Войдите в аккаунт');
  }

  if (!apiUrl) {
    throw new Error(NO_SERVER_MESSAGE);
  }

  const wsUrl = apiUrl.replace(/^http/, 'ws');
  const socket = new WebSocket(`${wsUrl}/workouts/live`);
  let summaryStarted = null;
  let closed = false;

  const player = createClipPlayer((audioId, state) => {
    if (socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({
        type: 'ack',
        audio_id: audioId,
        state,
      }));
    }
  });

  const connection = {
    sendFrame(message) {
      if (socket.readyState !== WebSocket.OPEN || !message) {
        return;
      }
      socket.send(JSON.stringify(message));
    },

    stop() {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: 'stop' }));
      }
    },

    close() {
      if (closed) {
        return;
      }
      closed = true;
      if (keptConnection === connection) {
        keptConnection = null;
      }
      player.close();
      socket.close();
    },
  };

  socket.onopen = () => {
    socket.send(JSON.stringify({
      token,
      exercise_id: Number(exerciseId),
    }));
    onOpen?.();
  };

  socket.onmessage = (event) => {
    let data;
    try {
      data = JSON.parse(event.data);
    } catch {
      onError?.('Ошибка обработки ответа сервера');
      return;
    }

    if (data.detail) {
      onError?.(data.detail);
      return;
    }

    if (data.type === 'audio_offer') {
      player.offer(data, summaryStarted);
      return;
    }

    if (data.type === 'audio_cancel') {
      player.cancel(data.audio_id);
      return;
    }

    if (data.type === 'workout_finished') {
      onWorkoutFinished?.(data);
      return;
    }

    if (data.type === 'summary_failed') {
      console.log('summary_failed', data.reason, data.text ?? '');
      onSummaryFailed?.(data);
      return;
    }

    if (
      data.type === 'summary_generating'
      || data.type === 'summary_ready'
      || data.type === 'summary_audio_started'
      || data.type === 'summary_audio_finished'
    ) {
      return;
    }

    if (typeof data.counter === 'number') {
      onFrame?.(data);
      return;
    }

    if (typeof data.duration_sec === 'number') {
      onWorkoutFinished?.({
        type: 'workout_finished',
        workout: data,
        statistics: null,
      });
    }
  };

  socket.onerror = () => {
    onError?.('Ошибка подключения к WebSocket');
  };

  socket.onclose = () => {
    onClose?.();
  };

  connection.setSummaryStarted = (callback) => {
    summaryStarted = callback;
  };

  return connection;
}
