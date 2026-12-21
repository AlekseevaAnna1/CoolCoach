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
      errors: workoutErrors(workout.errors),
    },
  });
}