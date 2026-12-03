import { useEffect, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { ApiError } from '../api/client';
import { loadStats, loadWorkoutsOnDate, loadWorkoutsOnDates } from '../api/history';
import BottomBar, { TAB_BAR_HEIGHT_RATIO } from '../components/BottomBar';
import { getErrorLabel } from '../constants/errorLabels';

const WEEKDAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const MONTHS = [
  'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
  'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
];
const MONTHS_OF = [
  'января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
  'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря',
];
const MONTH_ERROR_LABEL = 'ошибки за последний месяц';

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

function monthCount(calendar, year, monthIndex) {
  const prefix = `${year}-${pad(monthIndex + 1)}-`;
  return Object.entries(calendar).reduce((sum, [key, count]) => {
    return key.startsWith(prefix) ? sum + count : sum;
  }, 0);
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

function formatDuration(seconds) {
  const safe = Math.max(0, Number(seconds) || 0);
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const rest = safe % 60;
  if (hours > 0) {
    return `${hours}:${pad(minutes)}:${pad(rest)}`;
  }
  return `${pad(minutes)}:${pad(rest)}`;
}

function errorPercent(workout) {
  if (!workout.total_reps) {
    return null;
  }
  return Math.round((workout.error_count / workout.total_reps) * 100);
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
  const today = new Date();
  const [calendar, setCalendar] = useState({});
  const [streak, setStreak] = useState(0);
  const [errorRate, setErrorRate] = useState(null);
  const [topErrorType, setTopErrorType] = useState(null);
  const [topErrorShare, setTopErrorShare] = useState(null);
  const [year, setYear] = useState(today.getFullYear());
  const [monthIndex, setMonthIndex] = useState(today.getMonth());
  const [selectedDate, setSelectedDate] = useState(null);
  const [showAll, setShowAll] = useState(false);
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
        setTopErrorShare(stats.top_error_share_percent);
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
    setShowAll(false);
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

  async function openAll() {
    const dates = Object.keys(calendar).sort();
    const id = requestId.current + 1;
    requestId.current = id;
    setShowAll(true);
    if (dates.length === 0) {
      setWorkouts([]);
      setStatus('');
      return;
    }
    setStatus('Загрузка…');
    try {
      const list = await loadWorkoutsOnDates(dates);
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
  const workoutsInMonth = monthCount(calendar, year, monthIndex);

  return (
    <View style={styles.screen}>
      <ScrollView contentContainerStyle={[styles.content, { paddingBottom: tabBarHeight }]}>
        <View style={styles.monthRow}>
          <Pressable accessibilityRole="button" accessibilityLabel="Предыдущий месяц" onPress={() => openMonth(-1)}>
            <Text style={styles.arrow}>←</Text>
          </Pressable>
          <Text style={styles.monthTitle}>{`${MONTHS[monthIndex]} ${year}`}</Text>
          <Pressable accessibilityRole="button" accessibilityLabel="Следующий месяц" onPress={() => openMonth(1)}>
            <Text style={styles.arrow}>→</Text>
          </Pressable>
          <Text style={styles.monthCount}>{`${workoutsInMonth} тренировок`}</Text>
        </View>

        <View style={styles.weekRow}>
          {WEEKDAYS.map((label) => (
            <Text key={label} style={styles.weekday}>{label}</Text>
          ))}
        </View>
        <View style={styles.grid}>
          {cells.map((day, index) => {
            if (!day) {
              return <View key={`empty-${index}`} style={styles.day} />;
            }
            const key = dateKey(year, monthIndex, day);
            const trained = Boolean(calendar[key]);
            const selected = key === selectedDate && !showAll;
            return (
              <Pressable
                key={key}
                accessibilityRole="button"
                onPress={() => openDay(day)}
                style={[styles.day, trained && styles.dayTrained, selected && styles.daySelected]}
              >
                <Text style={styles.dayText}>{day}</Text>
              </Pressable>
            );
          })}
        </View>

        <View style={styles.summaryRow}>
          <View style={[styles.summaryCard, styles.summaryHalf]}>
            <Text style={styles.summaryLabel}>Серия</Text>
            <Text style={styles.summaryValue}>{streak}</Text>
            <Text style={styles.summaryNote}>дней подряд</Text>
          </View>
          <View style={[styles.summaryCard, styles.summaryHalf]}>
            <Text style={styles.summaryLabel}>Ошибки</Text>
            <Text style={styles.summaryValue}>{errorRate == null ? '—' : `${errorRate}%`}</Text>
            <Text style={styles.summaryNote}>{MONTH_ERROR_LABEL}</Text>
          </View>
        </View>

        <View style={styles.summaryCard}>
          <Text style={styles.summaryLabel}>Топ-1 зона роста</Text>
          <Text style={styles.summaryValue}>{getErrorLabel(topErrorType)}</Text>
          {topErrorShare == null ? null : (
            <Text style={styles.summaryValue}>{`${topErrorShare}%`}</Text>
          )}
          <Text style={styles.summaryNote}>{MONTH_ERROR_LABEL}</Text>
        </View>

        <View style={styles.listHeader}>
          <Text style={styles.listTitle}>Последние</Text>
          <Pressable accessibilityRole="button" onPress={openAll}>
            <Text style={styles.allLink}>Все записи</Text>
          </Pressable>
        </View>
        {showAll ? <Text style={styles.dayCaption}>Все дни с тренировками</Text> : null}
        {!showAll && selectedDate ? (
          <Text style={styles.dayCaption}>{formatDayLabel(selectedDate)}</Text>
        ) : null}
        {status ? <Text style={styles.status}>{status}</Text> : null}
        {workouts.map((workout) => {
          const percent = errorPercent(workout);
          return (
            <View key={workout.session_id} style={styles.workout}>
              <Text style={styles.workoutName}>{workout.exercise_name}</Text>
              <Text style={styles.workoutMeta}>
                {`${formatDayLabel(String(workout.started_at).slice(0, 10))} · ${workout.total_reps} повторов · ${formatDuration(workout.duration_sec)}`}
              </Text>
              {percent == null ? null : (
                <Text style={styles.workoutMeta}>{`${percent}% ошибок`}</Text>
              )}
            </View>
          );
        })}
      </ScrollView>
      <BottomBar />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: '#ffffff',
  },
  content: {
    padding: 16,
    gap: 12,
  },
  monthRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
  },
  arrow: {
    fontSize: 22,
    paddingHorizontal: 8,
  },
  monthTitle: {
    fontSize: 18,
  },
  monthCount: {
    marginLeft: 'auto',
  },
  weekRow: {
    flexDirection: 'row',
  },
  weekday: {
    width: '14.28%',
    textAlign: 'center',
  },
  grid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  day: {
    width: '14.28%',
    height: 40,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dayTrained: {
    backgroundColor: '#d9d9d9',
  },
  daySelected: {
    borderWidth: 2,
    borderColor: '#000000',
  },
  dayText: {
    fontSize: 16,
  },
  summaryRow: {
    flexDirection: 'row',
    gap: 12,
  },
  summaryCard: {
    borderWidth: 1,
    borderColor: '#000000',
    padding: 12,
    gap: 4,
  },
  summaryHalf: {
    flex: 1,
  },
  summaryLabel: {
    fontSize: 12,
  },
  summaryValue: {
    fontSize: 22,
  },
  summaryNote: {
    fontSize: 12,
  },
  listHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  listTitle: {
    fontSize: 20,
  },
  allLink: {
    fontSize: 16,
  },
  dayCaption: {
    fontSize: 14,
  },
  status: {
    fontSize: 14,
  },
  workout: {
    borderWidth: 1,
    borderColor: '#000000',
    padding: 12,
    gap: 4,
  },
  workoutName: {
    fontSize: 18,
  },
  workoutMeta: {
    fontSize: 14,
  },
});
