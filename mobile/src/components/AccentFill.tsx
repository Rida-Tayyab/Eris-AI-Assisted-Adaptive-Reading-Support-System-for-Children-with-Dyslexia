import { LinearGradient } from 'expo-linear-gradient';
import { StyleSheet } from 'react-native';

import { useTheme } from '../theme';

/** The light-to-accent blue gradient, laid behind the content of a button or tile. */
export function AccentFill({ radius }: { radius: number }) {
  const { colors } = useTheme();
  return (
    <LinearGradient
      testID="accent-fill"
      colors={[colors.accentLight, colors.accent]}
      start={{ x: 0.15, y: 0 }}
      end={{ x: 0.85, y: 1 }}
      style={[StyleSheet.absoluteFill, { borderRadius: radius }]}
    />
  );
}
