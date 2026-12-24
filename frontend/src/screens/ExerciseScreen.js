import { useEffect, useMemo, useState } from 'react';
import { useFonts } from 'expo-font';
import { StatusBar } from 'expo-status-bar';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { ApiError } from '../api/client';
import { loadExercise } from '../api/home';
import { parseExerciseText } from '../api/parseExerciseText';
import { navigate, routes } from '../navigation/routes';

const INK = '#002006';
const LIME = '#5DFA65';
const PAGE = '#43a038';
const PANEL = '#9DFF98';
const GRID = 'rgba(6, 40, 1, 0.18)';

function Grid() {
  const lines = [];
  for (let index = 1; index < 14; index += 1) {
    const offset = `${index * 7}%`;
    lines.push(<View key={`h-${index}`} style={[styles.gridLineH, { top: offset }]} />);
    lines.push(<View key={`v-${index}`} style={[styles.gridLineV, { left: offset }]} />);
  }
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      {lines}
    </View>
  );
}

function DottedRule() {
  return (
    <View style={styles.rule}>
      {Array.from({ length: 26 }, (_, index) => (
        <View key={index} style={styles.dot} />
      ))}
    </View>
  );
}

export default function ExerciseScreen({ exerciseId }) {
  const [fontsLoaded] = useFonts({
    OCRBecker: require('../../assets/fonts/OCRBecker.otf'),
    MonoliskBold: require('../../assets/fonts/Monolisk-Bold.ttf'),
  });
  const font = fontsLoaded ? styles.font : null;
  const [exercise, setExercise] = useState(null);
  const [status, setStatus] = useState('Загрузка…');
  const text = useMemo(
    () => parseExerciseText(exercise ? exercise.description : null),
    [exercise],
  );

  useEffect(() => {
    let active = true;
    setExercise(null);
    setStatus('Загрузка…');
    loadExercise(exerciseId)
      .then((next) => {
        if (!active) {
          return;
        }
        setExercise(next);
        setStatus('');
      })
      .catch((error) => {
        if (!active) {
          return;
        }
        setExercise(null);
        if (error instanceof ApiError && error.status === 404) {
          setStatus('Упражнение не найдено');
          return;
        }
        setStatus(error instanceof ApiError && error.message ? error.message : 'Не удалось загрузить упражнение');
      });
    return () => {
      active = false;
    };
  }, [exerciseId]);

  return (
    <View style={styles.screen}>
      <StatusBar style="dark" />
      <ScrollView contentContainerStyle={styles.content}>
        <Pressable
          accessibilityRole="button"
          testID="exercise_back"
          onPress={() => navigate(routes.home)}
          style={styles.back}
        >
          <Text style={[styles.backText, font]}>[НАЗАД]</Text>
        </Pressable>

        {exercise ? (
          <>
            <Text style={styles.title}>
               {exercise.name.toUpperCase()}
            </Text>

            <View style={styles.panelWrap}>
              <View style={styles.panelShadow} />
              <View style={styles.panel}>
                <Grid />
                {text.description ? (
                  <Text style={[styles.description, font]}>{text.description}</Text>
                ) : null}
                {text.steps.length > 0 ? (
                  <>
                    <Text style={[styles.howTitle, font]}>КАК ВЫПОЛНЯТЬ:</Text>
                    <DottedRule />
                    {text.steps.map((step, index) => (
                      <View key={`${exercise.exercise_id}-${index}`}>
                        <Text style={[styles.step, font]}>
                          {`${index + 1}. ${step}`}
                        </Text>
                        {index < text.steps.length - 1 ? <DottedRule /> : null}
                      </View>
                    ))}
                  </>
                ) : null}
              </View>
            </View>

            <Pressable
              accessibilityRole="button"
              testID="exercise_camera"
              onPress={() => navigate(routes.camera, {
                exerciseId: exercise.exercise_id,
              })}
              style={({ pressed }) => [
                styles.camera,
                pressed ? styles.cameraPressed : styles.cameraIdle,
              ]}
            >
              {({ pressed }) => (
                <Text style={[styles.cameraText, font, pressed ? styles.cameraTextPressed : null]}>
                  ВКЛЮЧИТЬ КАМЕРУ
                </Text>
              )}
            </Pressable>
          </>
        ) : (
          <Text style={[styles.status, font]}>{status}</Text>
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: PAGE,
  },
  content: {
    paddingHorizontal: 18,
    paddingTop: 28,
    paddingBottom: 36,
    gap: 22,
  },
  font: {
    fontFamily: 'OCRBecker',
  },
  back: {
    alignSelf: 'flex-start',
  },
  backText: {
    color: INK,
    fontSize: 16,
  },
  title: {
    fontFamily: 'MonoliskBold',
    color: INK,
    fontSize: 59,
    lineHeight: 60,
    textAlign: 'center',
    textDecorationLine: 'underline',
    textDecorationColor: INK,

  },
  panelWrap: {
    marginTop: -20,
    marginRight: 8,
    marginBottom: 8,
},
  panelShadow: {
    position: 'absolute',
    top: 8,
    left: 8,
    right: -8,
    bottom: -8,
    backgroundColor: '#000000',
  },
  panel: {
    borderWidth: 4,
    borderColor: '#000000',
    backgroundColor: PANEL,
    paddingHorizontal: 14,
    paddingVertical: 16,
    overflow: 'hidden',
    gap: 10,
  },
  gridLineH: {
    position: 'absolute',
    left: 0,
    right: 0,
    height: 1,
    backgroundColor: GRID,
  },
  gridLineV: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    width: 1,
    backgroundColor: GRID,
  },
  description: {
    color: INK,
    fontSize: 16,
    lineHeight: 22,
    textAlign: 'center',
  },
  howTitle: {
    color: INK,
    fontSize: 22,
    textAlign: 'center',
  },
  rule: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginVertical: 4,
  },
  dot: {
    width: 6,
    height: 3,
    backgroundColor: INK,
  },
  step: {
    color: INK,
    fontSize: 18,
    lineHeight: 24,
  },
  camera: {
    alignSelf: 'center',
    marginTop: 12,
    minWidth: 260,
    borderWidth: 3,
    borderColor: '#000000',
    borderRadius: 16,
    paddingVertical: 14,
    paddingHorizontal: 22,
    alignItems: 'center',
  },
  cameraIdle: {
    backgroundColor: INK,
  },
  cameraPressed: {
    backgroundColor: LIME,
  },
  cameraText: {
    color: LIME,
    fontSize: 20,
  },
  cameraTextPressed: {
    color: INK,
  },
  status: {
    color: INK,
    fontSize: 18,
    textAlign: 'center',
    marginTop: 24,
  },
});
