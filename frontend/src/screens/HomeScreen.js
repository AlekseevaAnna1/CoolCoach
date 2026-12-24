import { useEffect, useMemo, useState } from 'react';
import { useFonts } from 'expo-font';
import { StatusBar } from 'expo-status-bar';
import {
  Image,
  ImageBackground,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  useWindowDimensions,
  View,
} from 'react-native';
import { ApiError } from '../api/client';
import { logoutUser } from '../api/auth';
import { loadCurrentUser, loadExercises } from '../api/home';
import BottomBar, { TAB_BAR_HEIGHT_RATIO } from '../components/BottomBar';
import { ALL_MUSCLES, MUSCLE_FILTERS, muscleLabel } from '../constants/muscleGroups';
import { navigate, routes } from '../navigation/routes';

const background = require('../../assets/home/background.png');
const headerArt = require('../../assets/home/header.png');
const logoutIcon = require('../../assets/home/logout.png');
const exerciseImage = require('../../assets/home/exercise-placeholder.png');
const exerciseImages = {
  1: require('../../assets/home/exercises/squat.png'),
  2: require('../../assets/home/exercises/pushup.png'),
  3: require('../../assets/home/exercises/lunge.png'),
  4: require('../../assets/home/exercises/bridge.png'),
  5: require('../../assets/home/exercises/crunch.png'),
  6: require('../../assets/home/exercises/plank.png'),
  7: require('../../assets/home/exercises/side-plank.png'),
  8: require('../../assets/home/exercises/lunge.png'),
  9: require('../../assets/home/exercises/calf-raise.png'),
  10: require('../../assets/home/exercises/lateral-raise.png'),
  11: require('../../assets/home/exercises/leg-raise.png'),
  12: require('../../assets/home/exercises/superman.png'),
  13: require('../../assets/home/exercises/curl.png'),
};

const SHADOW = 6;

const colors = {
  black: '#000000',
  filterIdle: '#5DFA65',
  filterActive: '#0A3605',
  cardIdle: '#0F5D06',
  cardHot: '#20fa2b',
  badgeIdle: '#0A3605',
  badgeHot: '#358a2c',
  cardTextIdle: '#46fe7d',
  badgeTextIdle: '#86FFA7',
  screen: '#021601',
  headerStroke: '#24761B',
};

export default function HomeScreen() {
  const [fontsLoaded] = useFonts({
    OCRBecker: require('../../assets/fonts/OCRBecker.otf'),
  });
  const font = fontsLoaded ? styles.font : null;
  const user = useMemo(() => loadCurrentUser(), []);
  const [exercises, setExercises] = useState([]);
  const [listStatus, setListStatus] = useState('Загрузка…');
  const [query, setQuery] = useState('');
  const [muscle, setMuscle] = useState(ALL_MUSCLES);
  const [hoveredFilter, setHoveredFilter] = useState(null);
  const [hoveredExercise, setHoveredExercise] = useState(null);

  useEffect(() => {
    let active = true;
    loadExercises()
      .then((list) => {
        if (!active) {
          return;
        }
        setExercises(list);
        setListStatus(list.length === 0 ? 'Нет упражнений' : '');
      })
      .catch((error) => {
        if (!active) {
          return;
        }
        setExercises([]);
        setListStatus(error instanceof ApiError && error.message ? error.message : 'Не удалось загрузить упражнения');
      });
    return () => {
      active = false;
    };
  }, []);

  const visibleExercises = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return exercises.filter((exercise) => {
      const matchesMuscle = muscle === ALL_MUSCLES || exercise.target_muscle_group === muscle;
      const haystack = `${exercise.name} ${exercise.description ?? ''}`.toLowerCase();
      const matchesQuery = normalizedQuery.length === 0 || haystack.includes(normalizedQuery);
      return matchesMuscle && matchesQuery;
    });
  }, [exercises, muscle, query]);

  const { width } = useWindowDimensions();
  const tabBarHeight = Math.round(width * TAB_BAR_HEIGHT_RATIO);
  const filterSize = Math.round(Math.min(18, Math.max(12, width * 0.035)));
  const nameSize = Math.round(Math.min(34, Math.max(18, width * 0.068)));
  const greetingSize = Math.round(Math.min(20, Math.max(14, width * 0.042)));
  const displayName = user.name && user.name.trim() ? user.name.trim() : null;

  return (
    <ImageBackground source={background} resizeMode="cover" style={styles.screen}>
      <StatusBar style="light" />
      <ScrollView contentContainerStyle={[styles.content, { paddingBottom: tabBarHeight }]}>
        <View style={styles.header}>
          <Image source={headerArt} resizeMode="stretch" style={styles.headerArt} />
          {/* Кнопка выхода очищает сессию и открывает вход. */}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Выйти"
            testID="home_logout"
            onPress={() => {
              logoutUser().finally(() => navigate(routes.login));
            }}
            style={styles.logout}
          >
            <Image source={logoutIcon} resizeMode="contain" style={styles.logoutIcon} />
          </Pressable>
        </View>

        <Text
          numberOfLines={1}
          adjustsFontSizeToFit
          minimumFontScale={0.6}
          style={[styles.greetingName, font, { fontSize: greetingSize }]}
        >
          {displayName ? `Готовы двигаться, ${displayName}?` : 'Готовы двигаться?'}
        </Text>

        <TextInput
          accessibilityRole="search"
          testID="home_search"
          value={query}
          onChangeText={setQuery}
          placeholder="Найти упражнение"
          placeholderTextColor={colors.headerStroke}
          style={[styles.search, font]}
        />

        <View style={styles.chips}>
          {MUSCLE_FILTERS.map((filter) => {
            const selected = muscle === filter.id;
            return (
              <View key={filter.id} style={styles.shadowHost}>
                <View style={styles.shadowBlock} />
                <Pressable
                  accessibilityRole="button"
                  accessibilityState={{ selected }}
                  testID={`home_muscle_${filter.id}`}
                  onPress={() => setMuscle(filter.id)}
                  onHoverIn={() => setHoveredFilter(filter.id)}
                  onHoverOut={() => setHoveredFilter((current) => (current === filter.id ? null : current))}
                  style={({ pressed }) => {
                    const hot = selected || pressed || hoveredFilter === filter.id;
                    return [styles.chip, hot ? styles.chipActive : styles.chipIdle];
                  }}
                >
                  {({ pressed }) => (
                    <Text
                      numberOfLines={1}
                      adjustsFontSizeToFit
                      minimumFontScale={0.7}
                      style={[
                        styles.chipText,
                        font,
                        { fontSize: filterSize },
                        (selected || pressed || hoveredFilter === filter.id)
                          ? styles.chipTextActive
                          : styles.chipTextIdle,
                      ]}
                    >
                      {filter.label}
                    </Text>
                  )}
                </Pressable>
              </View>
            );
          })}
        </View>

        {listStatus ? (
          <Text style={[styles.listStatus, font]}>{listStatus}</Text>
        ) : null}
        {!listStatus && visibleExercises.length === 0 ? (
          <Text style={[styles.listStatus, font]}>Нет упражнений</Text>
        ) : null}
        {visibleExercises.map((exercise) => (
          <View key={exercise.exercise_id} style={styles.cardHost}>
            <View style={styles.shadowBlock} />
            <Pressable
              accessibilityRole="button"
              testID={`home_exercise_open_${exercise.exercise_id}`}
              onPress={() => navigate(routes.exercise, { exerciseId: exercise.exercise_id })}
              onHoverIn={() => setHoveredExercise(exercise.exercise_id)}
              onHoverOut={() => setHoveredExercise((current) => (
                current === exercise.exercise_id ? null : current
              ))}
              style={({ pressed }) => {
                const hot = pressed || hoveredExercise === exercise.exercise_id;
                return [styles.card, hot ? styles.cardHot : styles.cardIdle];
              }}
            >
              {({ pressed }) => {
                const hot = pressed || hoveredExercise === exercise.exercise_id;
                return (
                  <>
                    <Image
                      source={exerciseImages[exercise.exercise_id] ?? exerciseImage}
                      resizeMode="cover"
                      style={styles.exerciseImage}
                    />
                    <View style={styles.cardBody}>
                      {exercise.target_muscle_group ? (
                        <View style={[styles.badge, hot ? styles.badgeHot : styles.badgeIdle]}>
                          <Text
                            numberOfLines={1}
                            style={[
                              styles.badgeText,
                              font,
                              { fontSize: Math.max(11, filterSize - 2) },
                              hot ? styles.badgeTextHot : styles.badgeTextIdle,
                            ]}
                          >
                            {muscleLabel(exercise.target_muscle_group)}
                          </Text>
                        </View>
                      ) : null}
                      <Text
                        numberOfLines={1}
                        adjustsFontSizeToFit
                        minimumFontScale={0.45}
                        style={[
                          styles.exerciseName,
                          font,
                          { fontSize: nameSize },
                          hot ? styles.exerciseNameHot : styles.exerciseNameIdle,
                        ]}
                      >
                        {exercise.name.toUpperCase()}
                      </Text>
                    </View>
                  </>
                );
              }}
            </Pressable>
          </View>
        ))}
      </ScrollView>
      <BottomBar />
    </ImageBackground>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.screen,
  },
  content: {
    gap: 12,
  },
  font: {
    fontFamily: 'OCRBecker',
  },
  header: {
    width: '100%',
    aspectRatio: 1080 / 408,
    marginBottom: 8,
    overflow: 'visible',
  },
  headerArt: {
    ...StyleSheet.absoluteFillObject,
    width: '100%',
    height: '100%',
  },
  logout: {
    position: 'absolute',
    top: 15,
    right: 12,
    width: 47,
    height: 47,
    zIndex: 2,
  },
  logoutIcon: {
    width: '100%',
    height: '100%',
  },
  listStatus: {
    marginHorizontal: 16,
    color: colors.cardTextIdle,
  },
  greetingName: {
    marginHorizontal: 16,
    color: colors.cardTextIdle,
  },
  search: {
    marginHorizontal: 16,
    paddingVertical: 8,
    paddingHorizontal: 12,
    borderWidth: 2,
    borderColor: colors.filterIdle,
    color: colors.cardTextIdle,
    backgroundColor: colors.screen,
  },
  chips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 10,
    marginHorizontal: 16,
  },
  shadowHost: {
    marginRight: SHADOW,
    marginBottom: SHADOW,
  },
  shadowBlock: {
    position: 'absolute',
    left: SHADOW,
    top: SHADOW,
    right: -SHADOW,
    bottom: -SHADOW,
    backgroundColor: colors.black,
  },
  chip: {
    zIndex: 1,
    paddingVertical: 8,
    paddingHorizontal: 12,
    borderWidth: 2,
    borderColor: colors.black,
  },
  chipIdle: {
    backgroundColor: colors.filterIdle,
  },
  chipActive: {
    backgroundColor: colors.filterActive,
  },
  chipText: {},
  chipTextIdle: {
    color: colors.black,
  },
  chipTextActive: {
    color: colors.filterIdle,
  },
  cardHost: {
    marginHorizontal: 16,
    marginRight: 16 + SHADOW,
    marginBottom: SHADOW,
  },
  card: {
    zIndex: 1,
    flexDirection: 'row',
    alignItems: 'stretch',
    minHeight: 112,
    borderWidth: 3,
    borderColor: colors.black,
  },
  cardBody: {
    flex: 1,
    justifyContent: 'space-between',
    paddingTop: 8,
    paddingBottom: 12,
    paddingLeft: 10,
    paddingRight: 8,
  },
  cardIdle: {
    backgroundColor: colors.cardIdle,
  },
  cardHot: {
    backgroundColor: colors.cardHot,
  },
  exerciseImage: {
    width: 104,
    height: 104,
    margin: 4,
    borderWidth: 2,
    borderColor: colors.black,
  },
  badge: {
    alignSelf: 'flex-start',
    paddingVertical: 2,
    paddingHorizontal: 8,
    borderWidth: 2,
    borderColor: colors.black,
  },
  badgeIdle: {
    backgroundColor: colors.badgeIdle,
  },
  badgeHot: {
    backgroundColor: colors.badgeHot,
  },
  badgeText: {
    fontSize: 12,
  },
  badgeTextIdle: {
    color: colors.badgeTextIdle,
  },
  badgeTextHot: {
    color: colors.black,
  },
  exerciseName: {
    letterSpacing: 1,
  },
  exerciseNameIdle: {
    color: colors.cardTextIdle,
  },
  exerciseNameHot: {
    color: colors.black,
  },
});
