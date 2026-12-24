import { useState, useRef, useEffect, useCallback } from 'react';
import {
  View,
  Text,
  Pressable,
  StyleSheet,
  Alert,
  ActivityIndicator,
  Linking,
  AppState,
  ImageBackground,
} from 'react-native';
import { useFonts } from 'expo-font';
import { StatusBar } from 'expo-status-bar';

import { useCameraPermissions } from 'expo-camera';
import { LANDMARK_NAMES, PoseCameraView, usePoseCamera } from 'expo-mediapipe-pose';

import { navigate, routes } from '../navigation/routes';
import { connectLiveWorkout, keepLiveConnection } from '../api/liveWorkout';
import { liveFrameMessage } from '../api/poseFrame';
import { formatStartedAt } from '../api/workouts';
import ExerciseGuide from '../components/ExerciseGuide';
import { needsHorizontalCamera, SETUP_SEC } from '../constants/workoutSetup';

const VERDICT_WAIT_MS = 90000;
const FATAL_POSE_FAILURES = new Set([
  'modelLoad',
  'nativeViewInitialization',
  'cameraConfiguration',
  'cameraRuntime',
]);
const background = require('../../assets/home/background.png');
const INK = '#10240c';
const LIME = '#86F26A';
const LIME_HOT = '#b6ff98';
const SALMON = '#E9A394';
const SALMON_HOT = '#f3c0b4';
const LABEL = '#61FF49';
const SHADOW = 4;

function BlockText({ children, size, color = INK, fontsLoaded, wide, onTextLayout }) {
  return (
    <Text
      onTextLayout={onTextLayout}
      style={{
        color,
        fontSize: size,
        lineHeight: size,
        letterSpacing: 0,
        textAlign: 'center',
        textAlignVertical: 'center',
        includeFontPadding: false,
        alignSelf: wide ? 'stretch' : 'center',
        fontFamily: fontsLoaded ? 'Monolisk' : undefined,
        transform: fontsLoaded ? [{ translateY: Math.round(size * 0.12) }] : undefined,
      }}
    >
      {children}
    </Text>
  );
}

function ChunkButton({ label, onPress, tone, fontsLoaded, width, size, fit, onLayout }) {
  const stop = tone === 'stop';
  const fittedFor = useRef(null);
  const [fitSize, setFitSize] = useState(size ?? buttonSize(label));
  const fontSize = fit ? fitSize : (size ?? buttonSize(label));
  const fontKey = fontsLoaded ? 'monolisk' : 'system';
  return (
    <Pressable
      onPress={onPress}
      onLayout={onLayout}
      style={[styles.shadowHost, width ? { width } : null]}
    >
      {({ pressed }) => (
        <>
          <View style={styles.shadowBlock} />
          <View
            style={[
              styles.chunk,
              stop ? styles.chunkStop : styles.chunkGo,
              width ? styles.chunkWide : null,
              pressed && (stop ? styles.chunkStopHot : styles.chunkGoHot),
              pressed && styles.chunkPressed,
            ]}
          >
            <BlockText
              size={fontSize}
              wide={Boolean(width)}
              fontsLoaded={fontsLoaded}
              onTextLayout={fit ? (event) => {
                if (fittedFor.current === fontKey || !width) {
                  return;
                }
                const textWidth = event.nativeEvent.lines?.[0]?.width;
                const inner = width - 18;
                if (!textWidth || inner <= 0) {
                  return;
                }
                fittedFor.current = fontKey;
                const next = Math.max(18, Math.round(fontSize * (inner / textWidth)));
                if (next !== fontSize) {
                  setFitSize(next);
                }
              } : undefined}
            >
              {label}
            </BlockText>
          </View>
        </>
      )}
    </Pressable>
  );
}

function buttonSize(label, compact) {
  if (compact) {
    return 40;
  }
  if (label.includes('\n') || label.length > 6) {
    return 45;
  }
  return 48;
}

function StatPlaque({ value, label, fontsLoaded }) {
  return (
    <View style={styles.stat}>
      <View style={styles.plaque}>
        <Text style={[styles.plaqueValue, fontsLoaded && styles.monolisk]}>{value}</Text>
      </View>
      <Text style={[styles.statLabel, fontsLoaded && styles.ocr]}>{label}</Text>
    </View>
  );
}

function formatElapsed(totalSeconds) {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
}

export default function CameraScreen({ exerciseId }) {
  const [switchWidth, setSwitchWidth] = useState(0);
  const [fontsLoaded] = useFonts({
    Monolisk: require('../../assets/fonts/Monolisk-Black.ttf'),
    OCRBecker: require('../../assets/fonts/OCRBecker.otf'),
  });
  const [permission, requestPermission, getPermission] = useCameraPermissions();
  useEffect(() => {
    const subscription = AppState.addEventListener(
        'change',
        (nextAppState) => {
            if (nextAppState === 'active') {
                getPermission();
            }
        }
    );

    return () => subscription.remove();
}, [getPermission]);
  const [facing, setFacing] = useState('front');
  const [cameraSessionKey, setCameraSessionKey] = useState(0);
  const [posePipelineReady, setPosePipelineReady] = useState(false);
  const cameraSessionRef = useRef(0);
  const poseCamera = usePoseCamera({
    isCameraRunning: Boolean(permission?.granted),
    cameraFacing: facing,
    skeletonRendering: 'hidden',
    poseFrameRate: 15,
    poseModel: 'full',
    poseDelegate: 'gpu',
  });

  const [status, setStatus] = useState('idle');
  const [counter, setCounter] = useState(0);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [countdown, setCountdown] = useState(SETUP_SEC);

  const connection = useRef(null);
  const startedAt = useRef(null);
  const statusRef = useRef('idle');
  const poseFailureShown = useRef(false);
  const timerRef = useRef(null);
  const verdictTimer = useRef(null);
  const packetRef = useRef(null);
  const revealPending = useRef(false);
  const handedOff = useRef(false);
  const settled = useRef(false);
  const horizontal = needsHorizontalCamera(exerciseId);

  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  const stopTimer = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  };

  const stopVerdictTimer = () => {
    if (verdictTimer.current) {
      clearTimeout(verdictTimer.current);
      verdictTimer.current = null;
    }
  };

  useEffect(() => () => {
    stopTimer();
    stopVerdictTimer();
    if (!handedOff.current) {
      connection.current?.close();
    }
  }, []);

  const showIdle = () => {
    stopTimer();
    stopVerdictTimer();
    statusRef.current = 'idle';
    setStatus('idle');
    setCounter(0);
    setElapsedSec(0);
    setCountdown(SETUP_SEC);
    connection.current = null;
  };

  const openVerdict = useCallback(() => {
    if (handedOff.current) {
      return;
    }
    const packet = packetRef.current;
    if (!packet) {
      revealPending.current = true;
      return;
    }
    handedOff.current = true;
    revealPending.current = false;
    stopTimer();
    stopVerdictTimer();
    keepLiveConnection(connection.current);
    connection.current = null;
    navigate(routes.workoutResult, {
      exerciseId,
      startedAt: startedAt.current,
      result: packet,
    });
  }, [exerciseId]);

  const bumpCameraSession = useCallback(() => {
    cameraSessionRef.current += 1;
    const nextSession = cameraSessionRef.current;
    setCameraSessionKey(nextSession);
    setPosePipelineReady(false);
    poseFailureShown.current = false;
    return nextSession;
  }, []);

  const switchCameraFacing = useCallback(() => {
    bumpCameraSession();
    setFacing((current) => (current === 'front' ? 'back' : 'front'));
  }, [bumpCameraSession]);

  const handlePoseFrame = useCallback((frame) => {
    if (cameraSessionKey !== cameraSessionRef.current) {
      return;
    }

    setPosePipelineReady(true);

    if (statusRef.current !== 'running') {
      return;
    }
    connection.current?.sendFrame(liveFrameMessage(frame, LANDMARK_NAMES));
  }, [cameraSessionKey]);

  const handlePoseFailure = useCallback((failure) => {
    if (cameraSessionKey !== cameraSessionRef.current) {
      return;
    }

    // Пустой кадр без человека библиотека помечает как unreadableEvent.
    // Это обычная пауза в начале отсчёта, не поломка камеры.
    if (
      failure.reason === 'inferenceRuntime'
      || failure.reason === 'cameraPermission'
      || failure.reason === 'unreadableEvent'
    ) {
      return;
    }
    const reason = failure?.reason ?? 'unknown';
    if (FATAL_POSE_FAILURES.has(reason)) {
      setPosePipelineReady(false);
    }
    if (poseFailureShown.current) {
      return;
    }
    poseFailureShown.current = true;
    console.log('pose_failure', reason);
    Alert.alert(
      'Камера',
      `Не удалось запустить определение позы (${reason}). Попробуйте переключить камеру.`,
    );
  }, [cameraSessionKey]);

  const beginExerciseClock = () => {
    stopTimer();
    const startedMs = Date.now();
    setElapsedSec(0);
    statusRef.current = 'running';
    setStatus('running');
    timerRef.current = setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - startedMs) / 1000));
    }, 250);
  };

  const beginCountdown = () => {
    stopTimer();
    const openedMs = Date.now();
    setCountdown(SETUP_SEC);
    statusRef.current = 'countdown';
    setStatus('countdown');
    timerRef.current = setInterval(() => {
      const left = Math.ceil((SETUP_SEC * 1000 - (Date.now() - openedMs)) / 1000);
      if (left <= 0) {
        beginExerciseClock();
        return;
      }
      setCountdown(left);
    }, 200);
  };

  const startWorkout = () => {
    if (connection.current) return;
    if (!posePipelineReady) {
      Alert.alert(
        'Камера',
        'Дождитесь инициализации камеры и определения позы или переключите камеру.',
      );
      return;
    }

    statusRef.current = 'connecting';
    setStatus('connecting');
    setCounter(0);
    setElapsedSec(0);
    setCountdown(SETUP_SEC);
    packetRef.current = null;
    revealPending.current = false;
    handedOff.current = false;
    settled.current = false;
    startedAt.current = formatStartedAt(new Date());

    try {
      const next = connectLiveWorkout({
        exerciseId,

        onOpen: () => {
          beginCountdown();
        },

        onFrame: (data) => {
          if (statusRef.current === 'running') {
            setCounter(data.counter ?? 0);
          }
        },

        onWorkoutFinished: (data) => {
          packetRef.current = data;
          if (revealPending.current) {
            openVerdict();
          }
        },

        onSummaryFailed: () => {
          revealPending.current = true;
          openVerdict();
        },

        onError: (message) => {
          if (handedOff.current || settled.current) {
            return;
          }
          if (statusRef.current === 'stopping' || packetRef.current) {
            revealPending.current = true;
            openVerdict();
            if (!handedOff.current) {
              Alert.alert('Ошибка тренировки', String(message));
            }
            return;
          }
          settled.current = true;
          stopTimer();
          Alert.alert('Ошибка тренировки', String(message));
          next.close();
          showIdle();
        },

        onClose: () => {
          if (handedOff.current || settled.current) {
            return;
          }
          if (statusRef.current === 'stopping') {
            revealPending.current = true;
            openVerdict();
            if (!handedOff.current) {
              settled.current = true;
              Alert.alert('Ошибка тренировки', 'Вердикт не пришёл');
              next.close();
              showIdle();
            }
            return;
          }
          settled.current = true;
          next.close();
          showIdle();
        },
      });
      next.setSummaryStarted(() => {
        revealPending.current = true;
        openVerdict();
      });
      connection.current = next;
    } catch (error) {
      statusRef.current = 'idle';
      setStatus('idle');
      Alert.alert('Ошибка', error.message);
    }
  };

  const stopWorkout = () => {
    if (status !== 'countdown' && status !== 'running') return;

    statusRef.current = 'stopping';
    setStatus('stopping');
    stopTimer();
    connection.current?.stop();
    stopVerdictTimer();
    verdictTimer.current = setTimeout(() => {
      revealPending.current = true;
      openVerdict();
      if (!handedOff.current) {
        Alert.alert('Ошибка тренировки', 'Вердикт не пришёл');
        connection.current?.close();
        showIdle();
      }
    }, VERDICT_WAIT_MS);
  };

  if (!permission) {
    return <View style={styles.screen} />;
  }

  const timeText = status === 'running' || status === 'stopping'
    ? formatElapsed(elapsedSec)
    : status === 'countdown' || status === 'connecting'
      ? `00:${String(countdown).padStart(2, '0')}`
      : '00:00';

  if (!permission.granted) {
    return (
        <ImageBackground
            source={background}
            resizeMode="cover"
            style={styles.screen}
        >
            <StatusBar style="light" />

            <View style={styles.permission}>
                <Text style={[styles.permissionText, fontsLoaded && styles.ocr]}>
                    Разрешите доступ к камере
                </Text>

                <ChunkButton
                    label="РАЗРЕШИТЬ"
                    size={60}
                    onPress={async () => {
                        const current = await getPermission();

                        if (current.granted) {
                            return;
                        }

                        const result = await requestPermission();

                        if (!result.granted && !result.canAskAgain) {
                            await Linking.openSettings();
                        }
                    }}
                    fontsLoaded={fontsLoaded}
                />

                <Pressable
                    style={styles.permissionBack}
                    onPress={() => navigate(routes.exercise, { exerciseId })}
                >
                    <Text style={[styles.backText, fontsLoaded && styles.ocr]}>
                        [НАЗАД]
                    </Text>
                </Pressable>
            </View>
        </ImageBackground>
    );
}

  return (
    <ImageBackground source={background} resizeMode="cover" style={styles.screen}>
      <StatusBar style="light" />
      <View style={styles.header}>
        <StatPlaque value={timeText} label="[ВРЕМЯ]" fontsLoaded={fontsLoaded} />
        <StatPlaque value={String(counter)} label="[ПОВТОРЫ]" fontsLoaded={fontsLoaded} />
      </View>

      <View style={[styles.stage, status === 'idle' && styles.stageIdle]}>
        <PoseCameraView
          key={`${facing}-${cameraSessionKey}`}
          style={styles.camera}
          isCameraRunning={poseCamera.isCameraRunning}
          cameraFacing={poseCamera.cameraFacing}
          poseModel={poseCamera.poseModel}
          poseDelegate={poseCamera.poseDelegate}
          skeletonRendering={poseCamera.skeletonRendering}
          poseFrameRate={poseCamera.poseFrameRate}
          onPoseFrame={handlePoseFrame}
          onPoseFailure={handlePoseFailure}
        />
        {status === 'countdown' && horizontal ? <ExerciseGuide /> : null}
        {status === 'stopping' ? (
          <ImageBackground source={background} resizeMode="cover" style={styles.verdict}>
            <ActivityIndicator color={LABEL} size="large" />
            <Text style={[styles.verdictText, fontsLoaded && styles.ocr]}>ЖДЁМ ВЕРДИКТ ТРЕНЕРА</Text>
          </ImageBackground>
        ) : null}
      </View>

      <View style={[styles.controls, status === 'idle' && styles.controlsIdle]}>
        {status === 'idle' && (
          <>
            <ChunkButton
              label="СТАРТ"
              width={switchWidth || undefined}
              onPress={startWorkout}
              fontsLoaded={fontsLoaded}
            />
            <ChunkButton
              label={'ПЕРЕКЛЮЧИТЬ\nКАМЕРУ'}
              onLayout={(event) => {
                const next = Math.round(event.nativeEvent.layout.width);
                if (next && next !== switchWidth) {
                  setSwitchWidth(next);
                }
              }}
              onPress={switchCameraFacing}
              fontsLoaded={fontsLoaded}
            />
            <Pressable
              style={styles.back}
              onPress={() => navigate(routes.exercise, { exerciseId })}
            >
              <Text style={[styles.backText, fontsLoaded && styles.ocr]}>[НАЗАД]</Text>
            </Pressable>
          </>
        )}

        {(status === 'countdown' || status === 'running') && (
          <ChunkButton
            label="СТОП"
            tone="stop"
            onPress={stopWorkout}
            fontsLoaded={fontsLoaded}
          />
        )}
      </View>
    </ImageBackground>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: '#021601',
  },
  header: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    paddingTop: 28,
    paddingHorizontal: 12,
    paddingBottom: 6,
  },
  stat: {
    alignItems: 'center',
    gap: 2,
  },
  plaque: {
    minHeight: 54,
    borderWidth: 3,
    borderColor: '#111111',
    borderRadius: 14,
    backgroundColor: LIME,
    paddingHorizontal: 10,
    alignItems: 'center',
    justifyContent: 'center',
  },
  plaqueValue: {
    color: INK,
    fontSize: 34,
    lineHeight: 40,
    textAlign: 'center',
    textAlignVertical: 'center',
    includeFontPadding: false,
    transform: [{ translateY: 4 }],
  },
  monolisk: {
    fontFamily: 'Monolisk',
  },
  statLabel: {
    color: LABEL,
    fontSize: 18,
    lineHeight: 20,
    textAlign: 'center',
  },
  ocr: {
    fontFamily: 'OCRBecker',
  },
  stage: {
    flex: 1,
    backgroundColor: '#000000',
  },
  stageIdle: {
    flex: 0,
    height: '48%',
  },
  camera: {
    flex: 1,
  },
  controls: {
    alignItems: 'center',
    paddingTop: 12,
    paddingBottom: 16,
    gap: 14,
  },
  controlsIdle: {
    flex: 1,
    justifyContent: 'flex-start',
    paddingTop: 8,
    paddingBottom: 83,
    gap: 6,
  },
  shadowHost: {
    alignSelf: 'center',
    marginRight: SHADOW,
    marginBottom: SHADOW,
  },
  chunkPressed: {
    transform: [{ translateX: SHADOW }, { translateY: SHADOW }],
  },
  shadowBlock: {
    position: 'absolute',
    left: SHADOW,
    top: SHADOW,
    right: -SHADOW,
    bottom: -SHADOW,
    borderRadius: 18,
    backgroundColor: '#000000',
  },
  chunk: {
    borderWidth: 3,
    borderColor: '#10240c',
    borderRadius: 16,
    paddingVertical: 10,
    paddingHorizontal: 24,
    alignItems: 'center',
    justifyContent: 'center',
  },
  chunkWide: {
    alignSelf: 'stretch',
    paddingHorizontal: 12,
    paddingVertical: 10,
  },
  chunkGo: {
    backgroundColor: LIME,
  },
  chunkGoHot: {
    backgroundColor: LIME_HOT,
  },
  chunkStop: {
    backgroundColor: SALMON,
    borderColor: '#5c2a24',
  },
  chunkStopHot: {
    backgroundColor: SALMON_HOT,
  },
  back: {
    marginTop: 'auto',
    alignItems: 'center',
    paddingTop: 2,
  },
  backText: {
    color: LABEL,
    fontSize: 18,
  },
  permission: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    paddingHorizontal: 28,
    gap: 18,
  },
  permissionText: {
    color: LABEL,
    fontSize: 18,
    textAlign: 'center',
  },
  verdict: {
    ...StyleSheet.absoluteFillObject,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 16,
    padding: 24,
  },
  verdictText: {
    color: LABEL,
    fontSize: 22,
    textAlign: 'center',
  },
});
