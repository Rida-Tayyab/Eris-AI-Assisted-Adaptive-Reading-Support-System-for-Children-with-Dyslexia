import { Animated, View } from 'react-native';

import { strings } from '../strings';
import { useTheme } from '../theme';
import { useLoop } from '../theme/motion';
import { AccentFill } from './AccentFill';
import { AppText } from './AppText';
import { MicIcon } from './icons';

const MIC = 104;
const COMPACT_MIC = 56;
// Sound bars: resting height, whether they use the deeper blue, and when they start moving.
const BARS = [
  { height: 14, deep: false, delay: 0 },
  { height: 26, deep: false, delay: 120 },
  { height: 34, deep: true, delay: 240 },
  { height: 20, deep: false, delay: 360 },
  { height: 30, deep: true, delay: 480 },
  { height: 16, deep: false, delay: 600 },
  { height: 24, deep: false, delay: 720 },
];

function Ring({ size, color, opacity, delay }: { size: number; color: string; opacity: number; delay: number }) {
  const value = useLoop(true, 1800, delay);
  return (
    <Animated.View
      style={{
        position: 'absolute',
        width: size,
        height: size,
        borderRadius: size / 2,
        backgroundColor: color,
        opacity,
        transform: [{ scale: value.interpolate({ inputRange: [0, 1], outputRange: [1, 1.08] }) }],
      }}
    />
  );
}

function Bar({ height, deep, delay }: (typeof BARS)[number]) {
  const { colors } = useTheme();
  const value = useLoop(true, 900, delay);
  return (
    <Animated.View
      style={{
        width: 5,
        height,
        borderRadius: 3,
        backgroundColor: deep ? colors.accentDeep : colors.accent,
        transform: [{ scaleY: value.interpolate({ inputRange: [0, 1], outputRange: [1, 0.4] }) }],
      }}
    />
  );
}

/**
 * "I'm listening…": a clay microphone inside soft pulsing rings, with sound bars. Still when
 * motion is reduced. It shows that the app is listening; it is not a button. `compact`: the same
 * in one low row (small microphone, one ring), for under a story page.
 */
export function ListeningIndicator({
  active = true,
  compact = false,
}: {
  active?: boolean;
  compact?: boolean;
}) {
  const { colors, shadows, edgeWidth } = useTheme();
  if (!active) return null;

  const mic = compact ? COMPACT_MIC : MIC;
  const box = compact ? mic + 24 : 236;
  return (
    <View
      accessible
      accessibilityRole="text"
      accessibilityLabel={strings.listening}
      accessibilityLiveRegion="polite"
      style={
        compact
          ? { flexDirection: 'row', alignItems: 'center', gap: 14 }
          : { alignItems: 'center', gap: 18 }
      }
    >
      <View style={{ width: box, height: box, alignItems: 'center', justifyContent: 'center' }}>
        {compact ? (
          <Ring size={box - 4} color={colors.accentSoft} opacity={0.55} delay={0} />
        ) : (
          <>
            <Ring size={220} color={colors.accentSoft} opacity={0.35} delay={400} />
            <Ring size={176} color={colors.accentSoft} opacity={0.55} delay={200} />
            <Ring size={134} color={colors.accentLight} opacity={0.6} delay={0} />
          </>
        )}
        <View
          style={{
            width: mic,
            height: mic,
            borderRadius: mic / 2,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: colors.accent,
            borderWidth: edgeWidth,
            borderColor: colors.edge,
            boxShadow: shadows.accent,
          }}
        >
          <AccentFill radius={mic / 2} />
          {/* In its own View so the web draws it above the gradient. */}
          <View>
            <MicIcon size={compact ? 26 : 40} color={colors.onAccent} />
          </View>
        </View>
      </View>
      <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 5, height: 34 }}>
        {BARS.map((bar) => (
          <Bar key={bar.delay} {...bar} />
        ))}
      </View>
      <AppText variant="title" center>
        {strings.listening}
      </AppText>
    </View>
  );
}
