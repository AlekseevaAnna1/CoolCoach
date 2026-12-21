import { useEffect, useState } from 'react';
import {
  View,
  Text,
  Pressable,
  StyleSheet,
  Alert,
  ImageBackground,
  ScrollView,
} from 'react-native';
import { useFonts } from 'expo-font';

import { releaseLiveConnection } from '../api/liveWorkout';
import { saveWorkout } from '../api/workouts';
import RepPie from '../components/RepPie';
import { getErrorLabel } from '../constants/errorLabels';
import { adjustedDuration } from '../constants/workoutSetup';
import { navigate, routes } from '../navigation/routes';

const background = require('../../assets/home/background.png');

function errorRows(result) {
  const statisticsErrors = result?.statistics?.session_errors;
  const workoutErrors = result?.workout?.errors ?? result?.errors;
  const source = Array.isArray(statisticsErrors) && statisticsErrors.length
    ? statisticsErrors
    : workoutErrors;
  if (!Array.isArray(source)) {
    return [];
  }
  return source.filter((item) => item && item.error_type);
}

export default function WorkoutResultScreen({
  exerciseId,
  startedAt,
  result,
}) {
  const [fontsLoaded] = useFonts({
    OCRBecker: require('../../assets/fonts/OCRBecker.otf'),
    Monolisk: require('../../assets/fonts/Monolisk-Black.ttf'),
    MonoliskBold: require('../../assets/fonts/Monolisk-Bold.ttf'),
    MonoliskSemi: require('../../assets/fonts/Monolisk-SemiBold.ttf'),
  });
  const ocr = fontsLoaded ? styles.ocr : null;
  const black = fontsLoaded ? styles.black : null;
  const semi = fontsLoaded ? styles.semi : null;
  const bold = fontsLoaded ? styles.bold : null;
  const [isSaving, setIsSaving] = useState(false);
  const statistics = result?.statistics;
  const workout = result?.workout ?? result ?? {};
  const rows = errorRows(result);
  const duration = adjustedDuration(workout.duration_sec);
  const total = Number(workout.total_reps ?? workout.counter) || 0;
  const unit = statistics?.unit === 'seconds' ? 'сек.' : 'повт.';

  useEffect(() => () => {
    releaseLiveConnection();
  }, []);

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
    <ImageBackground source={background} resizeMode="cover" style={styles.screen}>
      <ScrollView
        style={styles.screen}
        contentContainerStyle={styles.container}
        showsVerticalScrollIndicator={false}
      >
        <Text style={[styles.title, black]}>
          ТРЕНИРОВКА ЗАВЕРШЕНА
        </Text>

        <RepPie statistics={statistics} bold={bold} />

        <View style={styles.spacer} />

        <Text style={[styles.text, semi]}>
          Всего: {total} {unit}
        </Text>

        <Text style={[styles.text, semi]}>
          Время: {duration} сек.
        </Text>

        {rows.length > 0 ? (
          <View style={styles.errors}>
            {rows.map((item, index) => (
              <Text key={`${item.error_type}-${index}`} style={[styles.error, semi]}>
                {getErrorLabel(item.error_type)} — {item.error_count}
              </Text>
            ))}
          </View>
        ) : (
          <Text style={[styles.text, semi]}>Ошибок техники нет</Text>
        )}

        <Pressable
          style={styles.finish}
          onPress={handleClose}
          disabled={isSaving}
        >
          <Text style={[styles.finishText, ocr]}>
            {isSaving ? '[СОХРАНЕНИЕ...]' : '[НАЗАД]'}
          </Text>
        </Pressable>
      </ScrollView>
    </ImageBackground>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: '#021601',
  },
  ocr: {
    fontFamily: 'OCRBecker',
  },
  black: {
    fontFamily: 'Monolisk',
  },
  bold: {
    fontFamily: 'MonoliskBold',
  },
  semi: {
    fontFamily: 'MonoliskSemi',
  },
  container: {
    flexGrow: 1,
    alignItems: 'center',
    paddingHorizontal: 20,
    paddingTop: 48,
    paddingBottom: 48,
  },
  title: {
    color: '#7CFF6B',
    fontSize: 35,
    lineHeight: 50,
    textAlign: 'center',
    marginBottom: 1,
    letterSpacing: 2,
    textShadowColor: '#7CFF6B',
    textShadowOffset: { width: 0, height: 0 },
    textShadowRadius: 5,
  },
  text: {
    color: '#7CFF6B',
    fontSize: 35,
    lineHeight: 30,
    marginTop: 20,
    textAlign: 'center',
  },
  errors: {
    alignSelf: 'stretch',
    gap: 10,
    marginTop: 12,
    marginBottom: 8,
  },
  error: {
    color: '#FF3333',
    fontSize: 22,
    lineHeight: 28,
    textAlign: 'center',
  },
  spacer: {
    height: 5,
  },
  finish: {
    alignItems: 'center',
    paddingTop: 15,
    paddingBottom: 12,
  },
  finishText: {
    color: '#7CFF6B',
    fontSize: 40,
  },
});
