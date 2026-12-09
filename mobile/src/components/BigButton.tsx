import { Pressable } from 'react-native';

import { useTheme } from '../theme';
import { AccentFill } from './AccentFill';
import { AppText } from './AppText';

type Props = {
  label: string;
  onPress: () => void;
  variant?: 'primary' | 'secondary';
  disabled?: boolean;
  accessibilityHint?: string;
  /** For grown-ups' buttons: onPress runs only after holding this long; a tap does nothing. */
  holdMs?: number;
};

const ignoreTap = () => {};

/** A large clay button: blue gradient (primary) or outlined (secondary). Shrinks when pressed. */
export function BigButton({
  label,
  onPress,
  variant = 'primary',
  disabled,
  accessibilityHint,
  holdMs,
}: Props) {
  const { colors, shadows, touchTarget, radius, border, edgeWidth } = useTheme();
  const primary = variant === 'primary';

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={accessibilityHint}
      accessibilityState={{ disabled: !!disabled }}
      disabled={disabled}
      onPress={holdMs ? ignoreTap : onPress}
      onLongPress={holdMs ? onPress : undefined}
      delayLongPress={holdMs}
      style={({ pressed }) => ({
        minHeight: touchTarget.button,
        minWidth: touchTarget.buttonWidth,
        paddingHorizontal: 34,
        alignItems: 'center',
        justifyContent: 'center',
        borderRadius: radius.button,
        backgroundColor: disabled ? colors.sunken : primary ? colors.accent : colors.surface,
        borderWidth: !disabled && !primary ? border.secondary : edgeWidth,
        borderColor: !disabled && !primary ? colors.accent : colors.edge,
        boxShadow: disabled ? shadows.sunken : shadows.accent,
        transform: [{ scale: pressed && !disabled ? 0.97 : 1 }],
      })}
    >
      {primary && !disabled ? <AccentFill radius={radius.button} /> : null}
      <AppText
        variant="button"
        center
        color={disabled ? colors.textMuted : primary ? colors.onAccent : colors.accentDeep}
      >
        {label}
      </AppText>
    </Pressable>
  );
}
