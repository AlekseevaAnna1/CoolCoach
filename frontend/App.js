import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { VideoView } from 'expo-video';
import { bindCoachPlayer } from './src/audio/coachClips';
import { restoreSession } from './src/api/auth';
import { NO_SERVER_MESSAGE, resetApiUrl, selectApiUrl } from './src/api/client';
import { routes, subscribe } from './src/navigation/routes';
import ExerciseScreen from './src/screens/ExerciseScreen';
import HistoryScreen from './src/screens/HistoryScreen';
import HomeScreen from './src/screens/HomeScreen';
import LoginScreen from './src/screens/LoginScreen';
import ProfileScreen from './src/screens/ProfileScreen';
import PasswordResetScreen from './src/screens/PasswordResetScreen';
import RegisterScreen from './src/screens/RegisterScreen';
import WorkoutResultScreen from './src/screens/WorkoutResultScreen';
import CameraScreen from './src/screens/CameraScreen';

function CoachAudioHost() {
  const [player, setPlayer] = useState(null);

  useEffect(() => bindCoachPlayer(setPlayer), []);

  if (!player) {
    return null;
  }

  return (
      <VideoView
        player={player}
        style={styles.hiddenAudio}
        nativeControls={false}
        surfaceType="textureView"
        pointerEvents="none"
      />
  );
}

export default function App() {
  const [screen, setScreen] = useState({ route: routes.register, params: {} });
  const [serverState, setServerState] = useState('checking');
  const [serverAttempt, setServerAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    selectApiUrl()
      .then(() => restoreSession())
      .then((restored) => {
        if (!active) {
          return;
        }
        if (restored) {
          setScreen({ route: routes.home, params: {} });
        }
        setServerState('ready');
      })
      .catch(() => {
        if (active) {
          setServerState('down');
        }
      });
    return () => {
      active = false;
    };
  }, [serverAttempt]);

  useEffect(() => subscribe((route, params) => {
    // Кнопки уже шлют navigate с этими именами. Экран подключается
    // добавлением ветки на нужный route.
    if (
      route === routes.register
      || route === routes.login
      || route === routes.passwordReset
      || route === routes.home
      || route === routes.profile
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
  } else if (screen.route === routes.passwordReset) {
    current = <PasswordResetScreen />;
  } else if (screen.route === routes.home) {
    current = <HomeScreen />;
  } else if (screen.route === routes.profile) {
    current = <ProfileScreen />;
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

  if (serverState === 'checking') {
    return (
      <View style={styles.boot}>
        <ActivityIndicator color="#22FF00" />
        <StatusBar style="light" />
      </View>
    );
  }

  if (serverState === 'down') {
    return (
      <View style={styles.boot}>
        <Text style={styles.bootText}>{NO_SERVER_MESSAGE}</Text>
        <Pressable
          style={styles.bootButton}
          onPress={() => {
            resetApiUrl();
            setServerState('checking');
            setServerAttempt((attempt) => attempt + 1);
          }}
        >
          <Text style={styles.bootText}>ПОВТОРИТЬ</Text>
        </Pressable>
        <StatusBar style="light" />
      </View>
    );
  }

  return (
    <>
      {current}
      <CoachAudioHost />
      <StatusBar style="auto" />
    </>
  );
}

const styles = StyleSheet.create({
  boot: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 16,
    padding: 24,
    backgroundColor: '#000000',
  },
  bootText: {
    color: '#22FF00',
    fontSize: 16,
    textAlign: 'center',
  },
  bootButton: {
    borderWidth: 1,
    borderColor: '#22FF00',
    paddingVertical: 12,
    paddingHorizontal: 20,
  },
  hiddenAudio: {
    position: 'absolute',
    width: 2,
    height: 2,
    opacity: 0,
  },
});
