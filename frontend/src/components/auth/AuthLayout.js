import { useEffect, useRef, useState } from 'react';
import { Animated, Image, ImageBackground, StyleSheet, Text, View } from 'react-native';
import { useFonts } from 'expo-font';

const logo = require('../../../assets/auth/logo.png');
const background = require('../../../assets/home/background.png');

export const LOAD_MS = 420;
export const LOAD_HOLD = 0.82;

export function fieldFilled(value) {
  return Boolean(value && String(value).trim());
}

export function loadRatio(filled, steps, finishing) {
  if (finishing) {
    return 1;
  }
  if (!steps || filled <= 0) {
    return 0;
  }
  return (filled / steps) * LOAD_HOLD;
}

export function wait(ms) {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

export function useAuthFont() {
  const [loaded] = useFonts({
    OCRBecker: require('../../../assets/fonts/OCRBecker.otf'),
  });
  return loaded ? styles.font : null;
}

function LoadBar({ progress, font }) {
  const width = useRef(new Animated.Value(0)).current;
  const [lane, setLane] = useState(0);

  useEffect(() => {
    Animated.timing(width, {
      toValue: progress,
      duration: LOAD_MS,
      useNativeDriver: false,
    }).start();
  }, [progress, width]);

  const fill = width.interpolate({
    inputRange: [0, 1],
    outputRange: [0, lane],
  });

  return (
    <View style={styles.loadBlock}>
      <View style={styles.track}>
        <View
          style={styles.lane}
          onLayout={(event) => setLane(event.nativeEvent.layout.width)}
        >
          <Animated.View style={[styles.fill, { width: fill }]} />
        </View>
      </View>
      <Text style={[styles.loadLabel, font]}>загрузка...</Text>
    </View>
  );
}

export default function AuthLayout({ progress, font, children }) {
  return (
    <ImageBackground source={background} resizeMode="cover" style={styles.screen}>
      <View style={styles.content}>
        <LoadBar progress={progress} font={font} />
        <Image source={logo} style={styles.logo} resizeMode="contain" />
        <View style={font ? [styles.form, font] : styles.form}>{children}</View>
      </View>
    </ImageBackground>
  );
}

const styles = StyleSheet.create({
  font: {
    fontFamily: 'OCRBecker',
  },
  screen: {
    flex: 1,
    backgroundColor: '#031206',
  },
  content: {
    flex: 1,
    paddingTop: 28,
    paddingHorizontal: 22,
    paddingBottom: 28,
  },
  loadBlock: {
    gap: 8,
  },
  track: {
    height: 36,
    borderWidth: 3,
    borderColor: '#7CFF6B',
    backgroundColor: '#146814',
    justifyContent: 'center',
    paddingHorizontal: 4,
  },
  lane: {
    height: 22,
    justifyContent: 'center',
  },
  fill: {
    height: 22,
    backgroundColor: '#7CFF6B',
  },
  loadLabel: {
    color: '#61FF49',
    fontSize: 18,
    letterSpacing: 1,
  },
  logo: {
    width: '100%',
    height: 92,
    marginTop: 36,
  },
  form: {
    marginTop: 28,
    gap: 14,
  },
});
