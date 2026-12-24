import { useEffect, useState } from 'react';
import {
  View,
  Text,
  Pressable,
  StyleSheet,
  Alert,
  ImageBackground,
  ScrollView,
  useWindowDimensions,
} from 'react-native';
import { useFonts } from 'expo-font';
import Svg, { Line } from 'react-native-svg';

import { releaseLiveConnection } from '../api/liveWorkout';
import { saveWorkout } from '../api/workouts';
import RepPie, { CHART_PLAQUE_WIDTH } from '../components/RepPie';
import { getErrorLabel } from '../constants/errorLabels';
import { adjustedDuration } from '../constants/workoutSetup';
import { navigate, routes } from '../navigation/routes';

const background = require('../../assets/home/background.png');
const PLAQUE_BORDER = 2;
const PLAQUE_PAD = 8;
const INFO_SIZE = 22;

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

function Dash() {
  return (
    <Svg width="100%" height={10}>
      <Line
        x1="0"
        y1="5"
        x2="100%"
        y2="5"
        stroke="#41F04A"
        strokeWidth={1.5}
        strokeDasharray="7 5"
      />
    </Svg>
  );
}

export default function WorkoutResultScreen({
  exerciseId,
  startedAt,
  result,
}) {
  const { width } = useWindowDimensions();
  const [fontsLoaded] = useFonts({
    OCRBecker: require('../../assets/fonts/OCRBecker.otf'),
    Monolisk: require('../../assets/fonts/Monolisk-Black.ttf'),
    MonoliskBold: require('../../assets/fonts/Monolisk-Bold.ttf'),
    MonoliskSemi: require('../../assets/fonts/Monolisk-SemiBold.ttf'),
  });
  const ocr = fontsLoaded ? styles.ocr : null;
  const black = fontsLoaded ? styles.black : null;
  const bold = fontsLoaded ? styles.bold : null;
  const [isSaving, setIsSaving] = useState(false);
  const [statsWidth, setStatsWidth] = useState(0);
  const statistics = result?.statistics;
  const workout = result?.workout ?? result ?? {};
  const rows = errorRows(result);
  const duration = adjustedDuration(workout.duration_sec);
  const total = Number(workout.total_reps ?? workout.counter) || 0;
  const unit = statistics?.unit === 'seconds' ? 'сек.' : 'повт.';
  const totalLine = `Всего: ${total} ${unit}`;
  const timeLine = `Время: ${duration} сек.`;
  const titleWidth = Math.min(width - 16, CHART_PLAQUE_WIDTH + 48);
  const finishWidth = statsWidth || titleWidth;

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
        style={styles.scroll}
        contentContainerStyle={styles.container}
        showsVerticalScrollIndicator={false}
      >
        <Text
          numberOfLines={1}
          adjustsFontSizeToFit
          style={[styles.title, black, { width: titleWidth }]}
        >
          ТРЕНИРОВКА ЗАВЕРШЕНА
        </Text>

        <RepPie statistics={statistics} bold={bold} />

        <Text
          numberOfLines={1}
          onTextLayout={(event) => {
            const lineWidth = event.nativeEvent.lines[0]?.width;
            if (lineWidth) {
              setStatsWidth(lineWidth);
            }
          }}
          style={[styles.statsTitle, black]}
        >
          СТАТИСТИКА
        </Text>

        <View style={styles.infoPlaque}>
          <Text style={[styles.infoText, ocr]}>
            {totalLine}
          </Text>
          <Dash />
          <Text style={[styles.infoText, ocr]}>
            {timeLine}
          </Text>
          <Dash />
          {rows.length > 0 ? (
            rows.map((item, index) => (
              <View key={`${item.error_type}-${index}`} style={styles.errorRow}>
                <Text style={[styles.errorName, ocr]}>
                  {`${getErrorLabel(item.error_type)}:`}
                </Text>
                <Text style={[styles.errorCount, ocr]}>
                  {item.error_count}
                </Text>
              </View>
            ))
          ) : (
            <Text style={[styles.infoText, ocr]}>
              Ошибок техники нет
            </Text>
          )}
        </View>

        <Pressable
          style={[styles.finish, { width: finishWidth }]}
          onPress={handleClose}
          disabled={isSaving}
        >
          <Text
            numberOfLines={1}
            adjustsFontSizeToFit
            style={[styles.finishText, ocr, { width: finishWidth }]}
          >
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
  scroll: {
    flex: 1,
    backgroundColor: 'transparent',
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
  container: {
    flexGrow: 1,
    alignItems: 'center',
    paddingHorizontal: 8,
    paddingTop: 48,
    paddingBottom: 48,
  },
  title: {
    color: '#7CFF6B',
    fontSize: 40,
    lineHeight: 48,
    textAlign: 'center',
    marginBottom: 0,
  },
  statsTitle: {
    color: '#7CFF6B',
    fontSize: 40,
    lineHeight: 48,
    textAlign: 'center',
    marginTop: 22,
    marginBottom: 0,
  },
  infoPlaque: {
    width: CHART_PLAQUE_WIDTH,
    backgroundColor: '#072E07',
    borderWidth: PLAQUE_BORDER,
    borderColor: '#41F04A',
    paddingTop: PLAQUE_PAD,
    paddingHorizontal: PLAQUE_PAD,
    paddingBottom: PLAQUE_PAD,
  },
  infoText: {
    color: '#41F04A',
    fontSize: INFO_SIZE,
    lineHeight: INFO_SIZE + 4,
    textAlign: 'left',
    padding: 0,
    includeFontPadding: false,
  },
  errorRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: 8,
  },
  errorName: {
    flex: 1,
    color: '#41F04A',
    fontSize: INFO_SIZE,
    lineHeight: INFO_SIZE + 4,
    textAlign: 'left',
    padding: 0,
    includeFontPadding: false,
  },
  errorCount: {
    color: '#41F04A',
    fontSize: INFO_SIZE,
    lineHeight: INFO_SIZE + 4,
    textAlign: 'right',
    minWidth: 28,
    padding: 0,
    includeFontPadding: false,
  },
  finish: {
    alignItems: 'center',
    paddingTop: 18,
    paddingBottom: 12,
  },
  finishText: {
    color: '#7CFF6B',
    fontSize: 40,
    textAlign: 'center',
  },
});
