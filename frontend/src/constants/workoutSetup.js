// Сервер запускает сессию в момент подключения. Первые секунды — отсчёт
// и не должны попадать в сохранённую тренировку.
export const SETUP_SEC = 5;

const HORIZONTAL_EXERCISE_IDS = new Set([2, 4, 5, 6, 7, 11, 12]);

export function needsHorizontalCamera(exerciseId) {
  return HORIZONTAL_EXERCISE_IDS.has(Number(exerciseId));
}

export function adjustedDuration(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value)) {
    return 0;
  }
  return Math.max(0, Math.round(value) - SETUP_SEC);
}

export function adjustedErrorSecond(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value)) {
    return 0;
  }
  return Math.max(0, Math.round(value) - SETUP_SEC);
}

export function shiftStartedAt(date) {
  const shifted = new Date(date.getTime());
  shifted.setSeconds(shifted.getSeconds() + SETUP_SEC);
  return shifted;
}
