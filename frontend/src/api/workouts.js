import { getAccessToken } from './auth';
import { ApiError, request } from './client';

export async function saveWorkout({
  exerciseId,
  startedAt,
  result,
}) {
  const token = getAccessToken();

  if (!token) {
    throw new ApiError(401, 'Войдите в аккаунт');
  }

  return request('/workouts', {
    method: 'POST',
    token,
    body: {
      exercise_id: exerciseId,
      started_at: startedAt,
      duration_sec: result.duration_sec,
      total_reps: result.counter,
      errors: result.errors,
    },
  });
}