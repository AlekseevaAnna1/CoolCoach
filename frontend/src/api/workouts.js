import { getAccessToken } from './auth';
import { ApiError, request } from './client';
import {
  adjustedDuration,
  adjustedErrorSecond,
  shiftStartedAt,
} from '../constants/workoutSetup';

function pad(value) {
  return String(value).padStart(2, '0');
}

// Сервер ждёт местное время без зоны: 2026-11-30T16:00:00.
export function formatStartedAt(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function workoutErrors(errors) {
  if (!Array.isArray(errors)) {
    return [];
  }
  return errors
    .filter((item) => item && typeof item === 'object')
    .map((item) => ({
      error_type: item.error_type,
      error_count: item.error_count,
      first_occurred_sec: adjustedErrorSecond(item.first_occurred_sec),
    }));
}

function savedStart(value) {
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    return formatStartedAt(shiftStartedAt(value));
  }
  if (typeof value === 'string' && value.trim()) {
    const parsed = new Date(value);
    if (!Number.isNaN(parsed.getTime())) {
      return formatStartedAt(shiftStartedAt(parsed));
    }
  }
  return formatStartedAt(shiftStartedAt(new Date()));
}

function savedRepCount(value) {
  if (value == null || value === '') {
    return null;
  }
  const number = Number(value);
  if (!Number.isFinite(number) || number < 0) {
    return null;
  }
  return Math.round(number);
}

function repQualityPayload(result) {
  const statistics = result?.statistics;
  if (!statistics || typeof statistics !== 'object') {
    return {
      correct_reps: null,
      incorrect_reps: null,
      unassessed_reps: null,
    };
  }
  return {
    correct_reps: savedRepCount(statistics.correct_reps),
    incorrect_reps: savedRepCount(statistics.incorrect_reps),
    unassessed_reps: savedRepCount(statistics.unassessed_reps),
  };
}

export async function saveWorkout({
  exerciseId,
  startedAt,
  result,
}) {
  const token = getAccessToken();

  if (!token) {
    throw new ApiError(401, 'Войдите в аккаунт');
  }

  const workout = result?.workout ?? result ?? {};

  return request('/workouts', {
    method: 'POST',
    token,
    body: {
      exercise_id: Number(workout.exercise_id ?? exerciseId),
      started_at: savedStart(workout.started_at ?? startedAt),
      duration_sec: adjustedDuration(workout.duration_sec),
      total_reps: Number(workout.total_reps ?? workout.counter) || 0,
      ...repQualityPayload(result),
      errors: workoutErrors(workout.errors),
    },
  });
}