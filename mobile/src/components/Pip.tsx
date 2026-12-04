import { View } from 'react-native';
import Svg, { Circle, Defs, Ellipse, LinearGradient, Path, Stop } from 'react-native-svg';

import { useTheme } from '../theme';

// Pip's own colours: part of the drawing, the same in every theme.
const INK = '#1F3A4D';
const BELLY = '#EAF7FF';
const CHEEK = '#FFC9B8';
const ARM = '#2F9BCB';
const LEAF = '#7FE3B4';

/** Pip, the friendly mascot. Decoration only: screen readers skip it. */
export function Pip({ size = 64 }: { size?: number }) {
  const { colors } = useTheme();
  return (
    <View testID="pip" importantForAccessibility="no-hide-descendants" aria-hidden>
      <Svg width={size} height={(size * 128) / 120} viewBox="0 -6 120 134">
        <Defs>
          <LinearGradient id="pipBody" x1="8" y1="6" x2="112" y2="122" gradientUnits="userSpaceOnUse">
            <Stop offset="0" stopColor={colors.accentLight} />
            <Stop offset="1" stopColor={colors.accent} />
          </LinearGradient>
        </Defs>
        <Path
          d="M60 6C90 6 112 34 112 68C112 100 90 122 60 122C30 122 8 100 8 68C8 34 30 6 60 6Z"
          fill="url(#pipBody)"
        />
        <Ellipse cx={60} cy={82} rx={30} ry={22} fill={BELLY} opacity={0.85} />
        <Ellipse cx={34} cy={70} rx={7} ry={5} fill={CHEEK} opacity={0.7} />
        <Ellipse cx={86} cy={70} rx={7} ry={5} fill={CHEEK} opacity={0.7} />
        <Circle cx={42} cy={56} r={9} fill={INK} />
        <Circle cx={78} cy={56} r={9} fill={INK} />
        <Circle cx={45} cy={53} r={2.6} fill="#FFFFFF" />
        <Circle cx={81} cy={53} r={2.6} fill="#FFFFFF" />
        <Path d="M46 72C50 80 70 80 74 72" stroke={INK} strokeWidth={3.5} strokeLinecap="round" fill="none" />
        <Path d="M100 70C112 62 118 48 112 38" stroke={ARM} strokeWidth={10} strokeLinecap="round" fill="none" />
        <Path d="M20 76C12 80 8 90 10 98" stroke={ARM} strokeWidth={10} strokeLinecap="round" fill="none" />
        <Path d="M60 6C58 -2 50 -4 44 0C48 8 56 10 60 6Z" fill={LEAF} />
      </Svg>
    </View>
  );
}
