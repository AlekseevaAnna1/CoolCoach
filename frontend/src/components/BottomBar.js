import { Image, Pressable, StyleSheet, View } from 'react-native';
import { navigate, routes } from '../navigation/routes';

const barArt = require('../../assets/nav/bar.png');
const homeIcon = require('../../assets/nav/home.png');
const historyIcon = require('../../assets/nav/history.png');
const profileIcon = require('../../assets/nav/profile.png');

// Высота плашки относительно ширины экрана: картинка 1024×433.
export const TAB_BAR_HEIGHT_RATIO = 433 / 1024;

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
      >
        <Image source={homeIcon} resizeMode="contain" style={styles.icon} />
      </Pressable>
      {/* Часы открывают экран истории. */}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="История"
        testID="home_tab_history"
        onPress={() => navigate(routes.history)}
        style={styles.history}
      >
        <Image source={historyIcon} resizeMode="contain" style={styles.icon} />
      </Pressable>
      {/* Экран профиля ещё не смонтирован. Иконка уже вызывает navigate(routes.profile). */}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Профиль"
        testID="home_avatar"
        onPress={() => navigate(routes.profile)}
        style={styles.profile}
      >
        <Image source={profileIcon} resizeMode="contain" style={styles.icon} />
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    aspectRatio: 1024 / 433,
  },
  art: {
    ...StyleSheet.absoluteFillObject,
    width: '100%',
    height: '100%',
  },
  icon: {
    width: '100%',
    height: '100%',
  },
  home: {
    position: 'absolute',
    left: '8.5%',
    top: '27%',
    width: '18.9%',
    aspectRatio: 209 / 183,
  },
  history: {
    position: 'absolute',
    left: '42.1%',
    top: '35%',
    width: '15.9%',
    aspectRatio: 171 / 132,
  },
  profile: {
    position: 'absolute',
    left: '73.3%',
    top: '33%',
    width: '17.5%',
    aspectRatio: 176 / 136,
  },
});
