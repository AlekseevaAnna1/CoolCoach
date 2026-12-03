import { useEffect, useState } from 'react';
import { StatusBar } from 'expo-status-bar';
import { routes, subscribe } from './src/navigation/routes';
import ExerciseScreen from './src/screens/ExerciseScreen';
import HistoryScreen from './src/screens/HistoryScreen';
import HomeScreen from './src/screens/HomeScreen';
import LoginScreen from './src/screens/LoginScreen';
import RegisterScreen from './src/screens/RegisterScreen';
import WorkoutResultScreen from './src/screens/WorkoutResultScreen';
import CameraScreen from './src/screens/CameraScreen';

export default function App() {
  const [screen, setScreen] = useState({ route: routes.register, params: {} });

  useEffect(() => subscribe((route, params) => {
    // routes.profile, routes.camera и routes.passwordReset сюда пока не входят.
    // Кнопки уже шлют navigate с этими именами. Экран подключается
    // добавлением ветки на нужный route.
    if (
      route === routes.register
      || route === routes.login
      || route === routes.home
      || route === routes.history
      || route === routes.exercise
      || route === routes.workoutResult
      || route === routes.camera
    ) {
      setScreen({ route, params });
    }
  }), []);

  let current = <RegisterScreen />;
  if (screen.route === routes.login) {
    current = <LoginScreen />;
  } else if (screen.route === routes.home) {
    current = <HomeScreen />;
  } else if (screen.route === routes.history) {
    current = <HistoryScreen />;
  } else if (screen.route === routes.exercise) {
    current = <ExerciseScreen exerciseId={screen.params.exerciseId} />;
  } else if (screen.route === routes.workoutResult) {
  current = (
    <WorkoutResultScreen
      exerciseId={screen.params.exerciseId}
      startedAt={screen.params.startedAt}
      result={screen.params.result}
    />
  );
} else if (screen.route === routes.camera) {
  current = (
    <CameraScreen
      exerciseId={screen.params.exerciseId}
    />
  );
}

  return (
    <>
      {current}
      <StatusBar style="auto" />
    </>
  );
}
