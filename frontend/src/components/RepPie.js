import { StyleSheet, Text, View } from 'react-native';
import Svg, { ClipPath, Defs, G, Path, Rect } from 'react-native-svg';

export const CHART_PLAQUE_WIDTH = 280;
const BOX = CHART_PLAQUE_WIDTH;
const CENTER = BOX / 2;
const OUTER = 100;
const INNER = 72;
const BAND = 2;
const GAP = 2;

const GREEN = '#3DFF33';
const RED = '#FF3B30';

export function pieParts(statistics) {
  const correct = Math.max(0, Number(statistics?.correct_reps) || 0);
  const incorrect = Math.max(0, Number(statistics?.incorrect_reps) || 0);
  const unassessed = Math.max(0, Number(statistics?.unassessed_reps) || 0);
  return { correct, incorrect, unassessed, total: correct + incorrect + unassessed };
}

function polar(radius, angle) {
  const radians = ((angle - 90) * Math.PI) / 180;
  return [
    CENTER + radius * Math.cos(radians),
    CENTER + radius * Math.sin(radians),
  ];
}

function ringPath(start, end) {
  const sweep = end - start;

  if (sweep <= 0) {
    return '';
  }

  if (sweep >= 360) {
    return [
      `M ${CENTER} ${CENTER - OUTER}`,
      `A ${OUTER} ${OUTER} 0 0 1 ${CENTER} ${CENTER + OUTER}`,
      `A ${OUTER} ${OUTER} 0 0 1 ${CENTER} ${CENTER - OUTER}`,
      'Z',

      `M ${CENTER} ${CENTER - INNER}`,
      `A ${INNER} ${INNER} 0 0 0 ${CENTER} ${CENTER + INNER}`,
      `A ${INNER} ${INNER} 0 0 0 ${CENTER} ${CENTER - INNER}`,
      'Z',
    ].join(' ');
  }

  const large = sweep > 180 ? 1 : 0;
  const [ox, oy] = polar(OUTER, start);
  const [ex, ey] = polar(OUTER, end);
  const [ix, iy] = polar(INNER, end);
  const [sx, sy] = polar(INNER, start);

  return [
    `M ${ox} ${oy}`,
    `A ${OUTER} ${OUTER} 0 ${large} 1 ${ex} ${ey}`,
    `L ${ix} ${iy}`,
    `A ${INNER} ${INNER} 0 ${large} 0 ${sx} ${sy}`,
    'Z',
  ].join(' ');
}

function Stripes({ id, color }) {
  const bands = [];

  for (let y = 0; y < BOX; y += BAND + GAP) {
    bands.push(
      <Rect
        key={y}
        x={0}
        y={y}
        width={BOX}
        height={BAND}
        fill={color}
      />,
    );
  }

  return <G clipPath={`url(#${id})`}>{bands}</G>;
}

function Count({ value, angle, color, font }) {
  const [x, y] = polar(OUTER + 28, angle);

  return (
    <Text style={[styles.count, font, { color, left: x - 22, top: y - 20 }]}>
      {value}
    </Text>
  );
}

export default function RepPie({ statistics, bold }) {
  const parts = pieParts(statistics);
  const scored = parts.correct + parts.incorrect;
  const percent = scored > 0 ? Math.round((parts.correct / scored) * 100) : 0;
  const correctSweep = scored > 0 ? (parts.correct / scored) * 360 : 0;
  const slices = [];

  if (parts.incorrect > 0) {
    slices.push({
      id: 'wrong',
      start: 0,
      end: 360 - correctSweep,
      color: RED,
      value: parts.incorrect,
    });
  }

  if (parts.correct > 0) {
    const start = parts.incorrect > 0 ? 360 - correctSweep : 0;

    slices.push({
      id: 'right',
      start,
      end: 360,
      color: GREEN,
      value: parts.correct,
    });
  }

  return (
    <View style={styles.plaque}>
      <Svg width={BOX} height={BOX}>
        <Defs>
          {slices.map((slice) => (
            <ClipPath key={slice.id} id={slice.id}>
              <Path
                d={ringPath(slice.start, slice.end)}
                fillRule="evenodd"
              />
            </ClipPath>
          ))}
        </Defs>

        {slices.map((slice) => (
          <Stripes
            key={slice.id}
            id={slice.id}
            color={slice.color}
          />
        ))}
      </Svg>

      <View pointerEvents="none" style={styles.percentWrap}>
        <Text style={[styles.percent, bold]}>
          {percent}%
        </Text>
      </View>

      {slices.map((slice) => (
        <Count
          key={slice.id}
          value={slice.value}
          angle={(slice.start + slice.end) / 2}
          color={slice.color}
          font={bold}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  plaque: {
    width: BOX,
    height: BOX,
    backgroundColor: 'rgba(124, 255, 107, 0.05)',
    borderWidth: 1,
    borderColor: 'rgba(124, 255, 107, 0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  percentWrap: {
    position: 'absolute',
    width: INNER * 2,
    height: INNER * 2,
    left: CENTER - INNER,
    top: CENTER - INNER,
    alignItems: 'center',
    justifyContent: 'center',
  },
  percent: {
    color: '#7CFF6B',
    fontSize: 46,
    lineHeight: 52,
    includeFontPadding: false,
    textAlign: 'center',
    textAlignVertical: 'center',
  },
  count: {
    position: 'absolute',
    width: 48,
    fontSize: 32,
    lineHeight: 36,
    includeFontPadding: false,
    textAlign: 'center',
  },
});