
import { useState, useRef, useEffect } from 'react';
import {
  View,
  Text,
  Pressable,
  StyleSheet,
  Alert,
} from 'react-native';

import {
  CameraView,
  useCameraPermissions,
} from 'expo-camera';

import { navigate, routes } from '../navigation/routes';
import { connectLiveWorkout } from '../api/liveWorkout';
import { getErrorLabel } from '../constants/errorLabels';

export default function CameraScreen({ exerciseId }) {
  const [permission, requestPermission] = useCameraPermissions();
  const [facing, setFacing] = useState('front');

  const [status, setStatus] = useState('idle');
  const [counter, setCounter] = useState(0);
  const [errors, setErrors] = useState([]);

  const connection = useRef(null);
  const startedAt = useRef(null);
  const finished = useRef(false);

  useEffect(() => {
    return () => {
      connection.current?.close();
    };
  }, []);

  const startWorkout = () => {
    if (connection.current) return;

    setStatus('connecting');
    setCounter(0);
    setErrors([]);
    finished.current = false;

    try {
      connection.current = connectLiveWorkout({
        exerciseId,

        onOpen: () => {
          startedAt.current = new Date().toISOString();
          setStatus('running');
        },

        onFrame: (data) => {
          setCounter(data.counter ?? 0);
          setErrors(data.errors ?? []);
        },

        onResult: (data) => {
          finished.current = true;

          navigate(routes.workoutResult, {
            exerciseId,
            startedAt: startedAt.current,
            result: data,
          });
        },

        onError: (message) => {
          Alert.alert('Ошибка тренировки', String(message));
          setStatus('idle');
          connection.current?.close();
          connection.current = null;
        },

        onClose: () => {
          connection.current = null;

          if (!finished.current) {
            setStatus('idle');
          }
        },
      });
    } catch (error) {
      setStatus('idle');
      Alert.alert('Ошибка', error.message);
    }
  };

  const stopWorkout = () => {
    if (status !== 'running') return;

    setStatus('stopping');
    connection.current?.stop();
  };

  if (!permission) {
    return <View style={styles.container} />;
  }

  if (!permission.granted) {
    return (
      <View style={styles.permission}>
        <Text style={styles.text}>
          Разрешите доступ к камере
        </Text>

        <Pressable
          style={styles.button}
          onPress={requestPermission}
        >
          <Text style={styles.text}>РАЗРЕШИТЬ</Text>
        </Pressable>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <Text style={styles.text}>
          {exerciseId === 6 || exerciseId === 7
            ? 'СЕКУНДЫ'
            : 'ПОВТОРЕНИЯ'}
        </Text>

        <Text style={styles.counter}>{counter}</Text>

        <Text style={styles.text}>
          {status === 'idle' && 'ГОТОВ К ТРЕНИРОВКЕ'}
          {status === 'connecting' && 'ПОДКЛЮЧЕНИЕ...'}
          {status === 'running' && 'ТРЕНИРОВКА ИДЁТ'}
          {status === 'stopping' && 'ПОЛУЧЕНИЕ РЕЗУЛЬТАТОВ...'}
        </Text>
      </View>

      <CameraView
        style={styles.camera}
        facing={facing}
      />

      <View style={styles.controls}>
        {errors.map((error, index) => (
          <Text key={index} style={styles.error}>
            {getErrorLabel(error)}
          </Text>
        ))}

        {status === 'idle' && (
          <>
            <Pressable
              style={styles.button}
              onPress={startWorkout}
            >
              <Text style={styles.text}>СТАРТ</Text>
            </Pressable>

            <Pressable
              style={styles.button}
              onPress={() =>
                setFacing(
                  facing === 'front' ? 'back' : 'front'
                )
              }
            >
              <Text style={styles.text}>
                ПЕРЕКЛЮЧИТЬ КАМЕРУ
              </Text>
            </Pressable>

            <Pressable
              style={styles.button}
              onPress={() =>
                navigate(routes.exercise, { exerciseId })
              }
            >
              <Text style={styles.text}>НАЗАД</Text>
            </Pressable>
          </>
        )}

        {status === 'running' && (
          <Pressable
            style={styles.stopButton}
            onPress={stopWorkout}
          >
            <Text style={styles.stopText}>СТОП</Text>
          </Pressable>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#000000',
  },
  camera: {
    flex: 1,
  },
  header: {
    paddingTop: 40,
    paddingBottom: 15,
    alignItems: 'center',
    gap: 8,
  },
  counter: {
    color: '#22FF00',
    fontSize: 48,
    fontWeight: 'bold',
  },
  permission: {
    flex: 1,
    backgroundColor: '#000000',
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  controls: {
    padding: 20,
    gap: 12,
    backgroundColor: '#000000',
  },
  button: {
    borderWidth: 1,
    borderColor: '#22FF00',
    padding: 15,
    alignItems: 'center',
  },
  text: {
    color: '#22FF00',
    fontSize: 16,
    textAlign: 'center',
  },
  stopButton: {
    borderWidth: 1,
    borderColor: '#FF3333',
    padding: 15,
    alignItems: 'center',
  },
  stopText: {
    color: '#FF3333',
    fontSize: 18,
  },
  error: {
    color: '#FF3333',
    fontSize: 16,
    textAlign: 'center',
  },
});
