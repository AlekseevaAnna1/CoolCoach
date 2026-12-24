export const routes = {
  register: 'Register',
  login: 'Login',
  home: 'Home',
  profile: 'Profile',
  history: 'History',
  exercise: 'Exercise',
  workout: 'Workout',
  camera: 'Camera',
  workoutResult: 'WorkoutResult',
  passwordReset: 'PasswordReset',
};

const listeners = new Set();

export function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

// Call sites stay as navigate(routes.*, params).
// Workout still has no screen.
// Нижняя плашка вызывает routes.home и routes.history. Кнопка выхода на главной вызывает routes.login.
export function navigate(route, params) {
  const nextParams = params ?? {};
  console.log(`navigate: ${route}`, nextParams);
  listeners.forEach((listener) => listener(route, nextParams));
}
