import { useEffect, useRef, useState } from 'react';
import { useFonts } from 'expo-font';
import { StatusBar } from 'expo-status-bar';
import {
  Image,
  ImageBackground,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { ApiError } from '../api/client';
import { loadStats, loadWorkoutsOnDate } from '../api/history';
import BottomBar, { TAB_BAR_HEIGHT_RATIO } from '../components/BottomBar';
import { getErrorLabel } from '../constants/errorLabels';

const background = require('../../assets/home/background.png');
const growthArt = require('../../assets/history/growth.png');
const LIME = '#8BEA87';
const INK = '#012D04';

const WEEKDAYS = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'];
const MONTHS = [
  'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
  'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
];
const MONTHS_OF = [
  'января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
  'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря',
];
function pad(value) {
  return String(value).padStart(2, '0');
}

function dateKey(year, monthIndex, day) {
  return `${year}-${pad(monthIndex + 1)}-${pad(day)}`;
}

function parseKey(key) {
  const [year, month, day] = key.split('-').map(Number);
  return { year, monthIndex: month - 1, day };
}

function latestKey(calendar) {
  const keys = Object.keys(calendar).sort();
  return keys.length ? keys[keys.length - 1] : null;
}

function monthCells(year, monthIndex) {
  const firstWeekday = (new Date(year, monthIndex, 1).getDay() + 6) % 7;
  const days = new Date(year, monthIndex + 1, 0).getDate();
  const cells = Array.from({ length: firstWeekday }, () => null);
  for (let day = 1; day <= days; day += 1) {
    cells.push(day);
  }
  while (cells.length % 7 !== 0) {
    cells.push(null);
  }
  return cells;
}

function shiftMonth(year, monthIndex, delta) {
  const date = new Date(year, monthIndex + delta, 1);
  return { year: date.getFullYear(), monthIndex: date.getMonth() };
}

function formatDayLabel(key) {
  const { day, monthIndex } = parseKey(key);
  return `${day} ${MONTHS_OF[monthIndex]}`;
}

function formatClock(startedAt) {
  const match = String(startedAt).match(/(\d{2}):(\d{2})/);
  return match ? `${match[1]}:${match[2]}` : '';
}

function errorPercent(workout) {
  const correct = workout.correct_reps;
  const incorrect = workout.incorrect_reps;
  if (correct == null || incorrect == null) {
    return null;
  }
  const assessed = Number(correct) + Number(incorrect);
  if (!Number.isFinite(assessed) || assessed <= 0) {
    return null;
  }
  return Math.round((Number(incorrect) / assessed) * 100);
}

function sortWorkouts(workouts) {
  return [...workouts].sort((left, right) => String(right.started_at).localeCompare(String(left.started_at)));
}

function messageFrom(error) {
  if (error instanceof ApiError && error.message) {
    return error.message;
  }
  return 'Не удалось загрузить историю';
}

export default function HistoryScreen() {
  const { width } = useWindowDimensions();
  const tabBarHeight = Math.round(width * TAB_BAR_HEIGHT_RATIO);
  const [fontsLoaded] = useFonts({
    OCRBecker: require('../../assets/fonts/OCRBecker.otf'),
    MonoliskBold: require('../../assets/fonts/Monolisk-Bold.ttf'),
  });
  const ocr = fontsLoaded ? styles.ocr : null;
  const monthFont = fontsLoaded ? styles.monthFont : null;
  const today = new Date();
  const [calendar, setCalendar] = useState({});
  const [streak, setStreak] = useState(0);
  const [errorRate, setErrorRate] = useState(null);
  const [topErrorType, setTopErrorType] = useState(null);
  const [year, setYear] = useState(today.getFullYear());
  const [monthIndex, setMonthIndex] = useState(today.getMonth());
  const [selectedDate, setSelectedDate] = useState(null);
  const [workouts, setWorkouts] = useState([]);
  const [status, setStatus] = useState('Загрузка…');
  const requestId = useRef(0);

  useEffect(() => {
    const id = requestId.current + 1;
    requestId.current = id;
    let active = true;
    loadStats()
      .then((stats) => {
        if (!active || id !== requestId.current) {
          return null;
        }
        const nextCalendar = stats.calendar && typeof stats.calendar === 'object' ? stats.calendar : {};
        const lastDay = latestKey(nextCalendar);
        setCalendar(nextCalendar);
        setStreak(stats.streak_days ?? 0);
        setErrorRate(stats.error_rate_percent);
        setTopErrorType(stats.top_error_type);
        if (lastDay) {
          const parsed = parseKey(lastDay);
          setYear(parsed.year);
          setMonthIndex(parsed.monthIndex);
          setSelectedDate(lastDay);
          return loadWorkoutsOnDate(lastDay);
        }
        setStatus('');
        return null;
      })
      .then((list) => {
        if (!active || !list || id !== requestId.current) {
          return;
        }
        setWorkouts(sortWorkouts(list));
        setStatus('');
      })
      .catch((error) => {
        if (active && id === requestId.current) {
          setStatus(messageFrom(error));
        }
      });
    return () => {
      active = false;
    };
  }, []);

  function openMonth(delta) {
    const next = shiftMonth(year, monthIndex, delta);
    setYear(next.year);
    setMonthIndex(next.monthIndex);
  }

  async function openDay(day) {
    const key = dateKey(year, monthIndex, day);
    const id = requestId.current + 1;
    requestId.current = id;
    setSelectedDate(key);
    if (!calendar[key]) {
      setWorkouts([]);
      setStatus('');
      return;
    }
    setStatus('Загрузка…');
    try {
      const list = await loadWorkoutsOnDate(key);
      if (id !== requestId.current) {
        return;
      }
      setWorkouts(sortWorkouts(list));
      setStatus('');
    } catch (error) {
      if (id !== requestId.current) {
        return;
      }
      setWorkouts([]);
      setStatus(messageFrom(error));
    }
  }

  const cells = monthCells(year, monthIndex);
  const zoneLabel = topErrorType ? getErrorLabel(topErrorType) : 'нет данных';

  return (
    <ImageBackground source={background} resizeMode="cover" style={styles.screen}>
      <StatusBar style="light" />
      <ScrollView contentContainerStyle={[styles.content, { paddingBottom: tabBarHeight + 16 }]}>
        <Text style={[styles.monthTitle, monthFont]}>
          {`${MONTHS[monthIndex].toLowerCase()} ${year}`}
        </Text>

        <View style={styles.calendarRow}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Предыдущий месяц"
            onPress={() => openMonth(-1)}
            style={styles.arrowHit}
          >
            <Text style={[styles.arrow, ocr]}>{'<'}</Text>
          </Pressable>
          <View style={styles.calendarShadow}>
            <View style={styles.calendarShadowBlock} />
            <View style={styles.calendar}>
              <View style={styles.weekRow}>
                {WEEKDAYS.map((label) => (
                  <Text key={label} style={[styles.weekday, ocr]}>{label}</Text>
                ))}
              </View>
              <View style={styles.grid}>
                {cells.map((day, index) => {
                  if (!day) {
                    return <View key={`empty-${index}`} style={styles.day} />;
                  }
                  const key = dateKey(year, monthIndex, day);
                  const trained = Number(calendar[key]) > 0;
                  return (
                    <Pressable
                      key={key}
                      accessibilityRole="button"
                      onPress={() => openDay(day)}
                      style={styles.day}
                    >
                      <View style={styles.dayShadowHost}>
                        {trained ? <View style={styles.dayShadowBlock} /> : null}
                        <View style={[styles.dayMark, trained && styles.daySelected]}>
                          <Text style={[styles.dayText, ocr, trained && styles.dayTextSelected]}>{day}</Text>
                        </View>
                      </View>
                    </Pressable>
                  );
                })}
              </View>
            </View>
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Следующий месяц"
            onPress={() => openMonth(1)}
            style={styles.arrowHit}
          >
            <Text style={[styles.arrow, ocr]}>{'>'}</Text>
          </Pressable>
        </View>

        <View style={styles.summaryRow}>
          <View style={styles.discipline}>
            <Text style={[styles.cardLabel, ocr]}>дисциплина</Text>
            <Text style={[styles.streak, ocr]}>{streak}</Text>
            <Text style={[styles.cardLabel, ocr]}>дней подряд</Text>
          </View>
          <View style={styles.errorsCard}>
            <Text style={[styles.errorsTitle, ocr]}>ошибки</Text>
            <Text
              numberOfLines={1}
              adjustsFontSizeToFit
              style={[styles.errorsValue, ocr]}
            >
              {errorRate == null ? '—' : `${errorRate}%`}
            </Text>
          </View>
        </View>
        
        <View style={[styles.growth, { width: width - 32 }]}>
    <Image
        source={growthArt}
        resizeMode="stretch"
        style={[
            styles.growthArt,
            {
                width: width - 32,
                height: (width - 32) * 362 / 845,
            },
        ]}
    />

    <View style={styles.growthDark}>
        <Text
            numberOfLines={2}
            adjustsFontSizeToFit
            style={[styles.growthBody, ocr]}
        >
            {zoneLabel}
        </Text>
     </View>
    </View>

        <Text style={[styles.listTitle, monthFont]}>упражнения</Text>
        {status ? <Text style={[styles.status, ocr]}>{status}</Text> : null}
        {workouts.map((workout) => {
          const percent = errorPercent(workout);
          const dayKey = String(workout.started_at).slice(0, 10);
          return (
            <View key={workout.session_id} style={styles.workout}>
              <Text style={[styles.workoutName, ocr]}>{String(workout.exercise_name).toUpperCase()}</Text>
              <View style={styles.workoutFoot}>
                <View style={styles.chips}>
                  <View style={styles.chipShadow}>
                    <View style={styles.chipShadowBlock} />
                    <Text style={[styles.chip, ocr]}>{formatDayLabel(dayKey)}</Text>
                  </View>
                  <View style={styles.chipShadow}>
                    <View style={styles.chipShadowBlock} />
                    <Text style={[styles.chip, ocr]}>{formatClock(workout.started_at)}</Text>
                  </View>
                  <View style={styles.chipShadow}>
                    <View style={styles.chipShadowBlock} />
                    <Text style={[styles.chip, ocr]}>{`${workout.total_reps} повтора`}</Text>
                  </View>
                </View>
                {percent == null ? null : (
                  <View style={styles.errorBlock}>
                    <Text style={[styles.errorPercent, ocr]}>{`${percent}%`}</Text>
                    <Text style={[styles.errorCaption, ocr]}>ошибок</Text>
                  </View>
                )}
              </View>
            </View>
          );
        })}
      </ScrollView>
      <BottomBar />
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
  monthFont: {
    fontFamily: 'MonoliskBold',
  },
  content: {
    paddingHorizontal: 16,
    paddingTop: 28,
    gap: 14,
  },
  monthTitle: {
    color: LIME,
    fontSize: 42,
    lineHeight: 48,
    textAlign: 'center',
    marginTop: 12,
  },
  calendarRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  arrowHit: {
    padding: 4,
  },
  arrow: {
    color: LIME,
    fontSize: 28,
  },
  calendarShadow: {
    flex: 1,
    marginRight: 6,
    marginBottom: 6,
  },
  calendarShadowBlock: {
    position: 'absolute',
    left: 6,
    top: 6,
    right: -6,
    bottom: -6,
    backgroundColor: '#000000',
  },
  calendar: {
    zIndex: 1,
    backgroundColor: '#053D07',
    borderWidth: 1,
    borderColor: LIME,
    paddingVertical: 10,
    paddingHorizontal: 6,
  },
  weekRow: {
    flexDirection: 'row',
    marginBottom: 6,
  },
  weekday: {
    width: '14.28%',
    color: LIME,
    fontSize: 13,
    textAlign: 'center',
  },
  grid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  day: {
    width: '14.28%',
    height: 36,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dayShadowHost: {
    width: 26,
    height: 26,
  },
  dayShadowBlock: {
    position: 'absolute',
    left: 3,
    top: 3,
    width: 26,
    height: 26,
    backgroundColor: '#000000',
  },
  dayMark: {
    zIndex: 1,
    width: 26,
    height: 26,
    alignItems: 'center',
    justifyContent: 'center',
  },
  daySelected: {
    backgroundColor: LIME,
  },
  dayText: {
    color: LIME,
    fontSize: 16,
  },
  dayTextSelected: {
    color: INK,
  },
  summaryRow: {
    flexDirection: 'row',
    gap: 10,
  },
  discipline: {
    flex: 1,
    backgroundColor: LIME,
    minHeight: 132,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 12,
    paddingHorizontal: 8,
    gap: 6,
  },
  cardLabel: {
    color: '#000000',
    fontSize: 16,
    textAlign: 'center',
  },
  streak: {
    color: '#000000',
    fontSize: 42,
    lineHeight: 46,
  },
  errorsCard: {
    flex: 1,
    backgroundColor: '#010B00',
    minHeight: 132,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 12,
    gap: 8,
  },
  errorsTitle: {
    color: LIME,
    fontSize: 22,
    textAlign: 'center',
  },
  errorsValue: {
    color: LIME,
    fontSize: 28,
    lineHeight: 32,
    textAlign: 'center',
  },
  growth: {
    width: '100%',
  },
  growthArt: {
    width: '100%',
    aspectRatio: 845 / 362,
  },
  growthDark: {
    position: 'absolute',
    left: 12,
    right: 12,
    top: '44.8%',
    bottom: '0.3%',
    alignItems: 'center',
    justifyContent: 'center',
  },
  growthBody: {
    color: LIME,
    fontSize: 22,
    lineHeight: 26,
    textAlign: 'center',
  },
  listTitle: {
    color: LIME,
    fontSize: 40,
    lineHeight: 46,
    textAlign: 'center',
    textDecorationLine: 'underline',
  },
  status: {
    color: LIME,
    fontSize: 16,
    textAlign: 'center',
  },
  workout: {
    backgroundColor: '#0C4D0F',
    borderRadius: 10,
    paddingHorizontal: 14,
    paddingVertical: 12,
    gap: 12,
  },
  workoutName: {
    color: LIME,
    fontSize: 22,
  },
  workoutFoot: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    gap: 8,
  },
  chips: {
    flex: 1,
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  chipShadow: {
    marginRight: 3,
    marginBottom: 3,
  },
  chipShadowBlock: {
    position: 'absolute',
    left: 3,
    top: 3,
    right: -3,
    bottom: -3,
    backgroundColor: '#000000',
  },
  chip: {
    zIndex: 1,
    color: LIME,
    backgroundColor: '#0A3605',
    fontSize: 13,
    paddingHorizontal: 6,
    paddingVertical: 3,
  },
  errorBlock: {
    alignItems: 'center',
  },
  errorPercent: {
    color: '#ED7964',
    fontSize: 22,
  },
  errorCaption: {
    color: '#ED7964',
    fontSize: 12,
  },
});
