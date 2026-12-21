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
// Profile and Workout still have no screen.
// Нижняя плашка вызывает routes.profile и routes.history.
export function navigate(route, params) {
  const nextParams = params ?? {};
  console.log(`navigate: ${route}`, nextParams);
  listeners.forEach((listener) => listener(route, nextParams));
}
