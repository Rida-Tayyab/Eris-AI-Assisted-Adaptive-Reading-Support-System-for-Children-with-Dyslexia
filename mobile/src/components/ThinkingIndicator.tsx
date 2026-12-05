import { Animated, View } from 'react-native';

import { strings } from '../strings';
import { useTheme } from '../theme';
import { useLoop } from '../theme/motion';
import { AppText } from './AppText';
import { Pip } from './Pip';

function BouncingDot({ delay, color }: { delay: number; color: string }) {
  const { colors, shadows, edgeWidth } = useTheme();
  const value = useLoop(true, 1200, delay);
  return (
    <Animated.View
      style={{
        width: 20,
        height: 20,
        borderRadius: 10,
        backgroundColor: color,
        borderWidth: edgeWidth ? 1.5 : 0,
        borderColor: colors.edge,
        boxShadow: shadows.small,
        transform: [{ translateY: value.interpolate({ inputRange: [0, 1], outputRange: [0, -16] }) }],
      }}
    />
  );
}

/** The three bouncing dots on their own, for a wait whose words are already on screen. */
export function ThinkingDots() {
  const { colors } = useTheme();
  return (
    <View
      testID="thinking-dots"
      importantForAccessibility="no-hide-descendants"
      accessibilityElementsHidden
      style={{ flexDirection: 'row', gap: 12, paddingTop: 16 }}
    >
      <BouncingDot delay={0} color={colors.accentLight} />
      <BouncingDot delay={200} color={colors.accent} />
      <BouncingDot delay={400} color={colors.accentDeep} />
    </View>
  );
}

/** "Let me think…": shown for the few seconds the models take to answer. No numbers, no spinner. */
export function ThinkingIndicator({ visible = true }: { visible?: boolean }) {
  const { colors, shadows, radius, edgeWidth } = useTheme();
  if (!visible) return null;

  return (
    <View
      accessible
      accessibilityRole="text"
      accessibilityLabel={strings.thinking}
      accessibilityLiveRegion="polite"
      style={{
        alignItems: 'center',
        gap: 14,
        paddingVertical: 20,
        paddingHorizontal: 32,
        borderRadius: radius.popup,
        backgroundColor: colors.surface,
        borderWidth: edgeWidth,
        borderColor: colors.edge,
        boxShadow: shadows.raised,
      }}
    >
      <Pip size={72} />
      <ThinkingDots />
      <AppText variant="title" center>
        {strings.thinking}
      </AppText>
    </View>
  );
}
