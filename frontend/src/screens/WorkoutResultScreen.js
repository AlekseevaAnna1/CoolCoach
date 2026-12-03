import { useState } from 'react';
import {
  View,
  Text,
  Pressable,
  StyleSheet,
  Alert,
} from 'react-native';

import { saveWorkout } from '../api/workouts';
import { navigate, routes } from '../navigation/routes';

export default function WorkoutResultScreen({
  exerciseId,
  startedAt,
  result,
}) {
  const [isSaving, setIsSaving] = useState(false);

  const handleClose = async () => {
    if (isSaving) return;

    setIsSaving(true);

    try {
      await saveWorkout({
        exerciseId,
        startedAt,
        result,
      });

      navigate(routes.home);
    } catch (error) {
      Alert.alert(
        'Ошибка',
        error.message || 'Не удалось сохранить тренировку'
      );
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <View style={styles.container}>
      <Text style={styles.title}>
        ТРЕНИРОВКА ЗАВЕРШЕНА
      </Text>

      <Text style={styles.text}>
        Результат: {result.counter}
      </Text>

      <Text style={styles.text}>
        Время: {result.duration_sec} сек.
      </Text>

      <Pressable
        style={styles.button}
        onPress={handleClose}
        disabled={isSaving}
      >
        <Text style={styles.buttonText}>
          {isSaving ? 'СОХРАНЕНИЕ...' : 'ЗАКРЫТЬ'}
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#000000',
    justifyContent: 'center',
    alignItems: 'center',
    padding: 20,
  },
  title: {
    color: '#22FF00',
    fontSize: 24,
    textAlign: 'center',
    marginBottom: 30,
  },
  text: {
    color: '#22FF00',
    fontSize: 18,
    marginBottom: 15,
  },
  button: {
    borderWidth: 1,
    borderColor: '#22FF00',
    padding: 15,
    marginTop: 30,
    width: '100%',
    alignItems: 'center',
  },
  buttonText: {
    color: '#22FF00',
    fontSize: 18,
  },
});