import { getAccessToken } from './auth';
import { ApiError, request } from './client';

function tokenOrThrow() {
  const token = getAccessToken();
  if (!token) {
    throw new ApiError(401, 'Войдите, чтобы увидеть историю');
  }
  return token;
}

export async function loadStats() {
  return request('/stats', { token: tokenOrThrow() });
}

export async function loadWorkoutsOnDate(date) {
  return request(`/workouts?date=${date}`, { token: tokenOrThrow() });
}

export async function loadWorkoutsOnDates(dates) {
  const token = tokenOrThrow();
  const workouts = [];
  for (let index = 0; index < dates.length; index += 4) {
    const chunk = dates.slice(index, index + 4);
    const lists = await Promise.all(
      chunk.map((date) => request(`/workouts?date=${date}`, { token })),
    );
    lists.forEach((list) => workouts.push(...list));
  }
  return workouts;
}
