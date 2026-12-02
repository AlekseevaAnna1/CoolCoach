import { getSessionUser } from './auth';
import { request } from './client';

// TODO: GET /auth/me → UserRead
export function loadCurrentUser() {
  const sessionUser = getSessionUser();
  if (sessionUser) {
    return sessionUser;
  }
  return {
    user_id: 1,
    email: 'max@example.com',
    name: 'Макс',
    created_at: '2026-01-01T00:00:00Z',
  };
}

// GET /exercises → ExerciseRead[]
export async function loadExercises() {
  const data = await request('/exercises');
  return Array.isArray(data) ? data : [];
}

// GET /exercises/{exercise_id} → ExerciseRead
export async function loadExercise(exerciseId) {
  return request(`/exercises/${exerciseId}`);
}
