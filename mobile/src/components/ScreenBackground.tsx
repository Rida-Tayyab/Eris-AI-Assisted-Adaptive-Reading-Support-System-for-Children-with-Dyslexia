import { LinearGradient } from 'expo-linear-gradient';
import { type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { useTheme } from '../theme';

/** The backdrop of a child screen: a soft icy gradient with two blurred-looking blobs. */
export function ScreenBackground({ children }: { children: ReactNode }) {
  const { colors, options } = useTheme();
  return (
    <View style={{ flex: 1, overflow: 'hidden', backgroundColor: colors.background }}>
      <LinearGradient
        colors={[colors.backgroundTop, colors.background, colors.backgroundBottom]}
        locations={[0, 0.45, 1]}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 1 }}
        style={StyleSheet.absoluteFill}
      />
      {/* Decoration is left out in high contrast, so nothing competes with the text. */}
      {options.highContrast ? null : (
        <>
          <View style={[styles.blobTop, { backgroundColor: colors.accentSoft }]} />
          <View style={[styles.blobBottom, { backgroundColor: colors.warm }]} />
        </>
      )}
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  blobTop: {
    position: 'absolute',
    top: -60,
    right: -70,
    width: 220,
    height: 220,
    borderRadius: 110,
    opacity: 0.55,
    pointerEvents: 'none',
  },
  blobBottom: {
    position: 'absolute',
    bottom: -40,
    left: -60,
    width: 180,
    height: 180,
    borderRadius: 90,
    opacity: 0.45,
    pointerEvents: 'none',
  },
});
