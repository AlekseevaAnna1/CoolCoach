import { StyleSheet, View } from 'react-native';
import Svg, { Path, Rect } from 'react-native-svg';

function PhoneTurnIcon() {
  return (
    <Svg width={78} height={78} viewBox="0 0 78 78">
      <Path
        d="M18 28c0-10 8-16 21-16 9 0 15 3 18 8"
        stroke="#22FF00"
        strokeWidth={3}
        fill="none"
        strokeLinecap="round"
      />
      <Path d="M54 16l6 6-8 2" fill="#22FF00" />
      <Path
        d="M60 50c0 10-8 16-21 16-9 0-15-3-18-8"
        stroke="#22FF00"
        strokeWidth={3}
        fill="none"
        strokeLinecap="round"
      />
      <Path d="M24 62l-6-6 8-2" fill="#22FF00" />
      <Rect
        x="30"
        y="24"
        width="18"
        height="30"
        rx="3"
        transform="rotate(-28 39 39)"
        stroke="#22FF00"
        strokeWidth={2.5}
        fill="none"
      />
    </Svg>
  );
}

export default function ExerciseGuide() {
  return (
    <View pointerEvents="none" style={styles.phone}>
      <PhoneTurnIcon />
    </View>
  );
}

const styles = StyleSheet.create({
  phone: {
    position: 'absolute',
    top: 12,
    right: 12,
  },
});
