import { Image, Pressable, StyleSheet, View } from 'react-native';
import { navigate, routes } from '../navigation/routes';

const barArt = require('../../assets/nav/bar.png');

// Высота плашки относительно ширины экрана: картинка 1080×334.
export const TAB_BAR_HEIGHT_RATIO = 334 / 1080;

export default function BottomBar() {
  return (
    <View style={styles.bar} pointerEvents="box-none">
      <Image source={barArt} resizeMode="stretch" pointerEvents="none" style={styles.art} />
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Главная"
        testID="home_tab_home"
        onPress={() => navigate(routes.home)}
        style={styles.home}
      />
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="История"
        testID="home_tab_history"
        onPress={() => navigate(routes.history)}
        style={styles.history}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    aspectRatio: 1080 / 334,
  },
  art: {
    ...StyleSheet.absoluteFillObject,
    width: '100%',
    height: '100%',
  },
  home: {
    position: 'absolute',
    left: '4%',
    top: '26%',
    width: '42%',
    height: '58%',
  },
  history: {
    position: 'absolute',
    left: '58%',
    top: '26%',
    width: '38%',
    height: '58%',
  },
});
