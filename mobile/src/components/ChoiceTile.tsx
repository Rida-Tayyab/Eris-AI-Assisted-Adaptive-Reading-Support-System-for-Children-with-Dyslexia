import { Pressable, View } from 'react-native';

import { useTheme } from '../theme';
import { AccentFill } from './AccentFill';
import { AppText } from './AppText';
import { TickIcon } from './icons';

type Props = {
  label: string;
  /** A single letter (square tile, bigger type) or a whole word. */
  kind?: 'letter' | 'word';
  selected?: boolean;
  disabled?: boolean;
  onPress: () => void;
};

/**
 * A big clay tile the child picks an answer with. "Selected" is the blue gradient plus a tick
 * badge, so it never relies on colour alone. It means "picked", never right or wrong.
 */
export function ChoiceTile({ label, kind = 'word', selected, disabled, onPress }: Props) {
  const { colors, shadows, touchTarget, radius, edgeWidth } = useTheme();
  const letter = kind === 'letter';

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ selected: !!selected, disabled: !!disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => ({
        minWidth: touchTarget.tile,
        minHeight: touchTarget.tile,
        paddingHorizontal: letter ? 0 : 22,
        alignItems: 'center',
        justifyContent: 'center',
        borderRadius: radius.tile,
        borderWidth: edgeWidth,
        borderColor: colors.edge,
        backgroundColor: disabled ? colors.sunken : selected ? colors.accent : colors.surface,
        boxShadow: disabled ? shadows.sunken : shadows.raised,
        transform: [{ scale: pressed ? 0.96 : 1 }],
      })}
    >
      {selected && !disabled ? <AccentFill radius={radius.tile} /> : null}
      <AppText
        variant={letter ? 'letter' : 'choiceWord'}
        center
        color={disabled ? colors.textMuted : selected ? colors.onAccent : colors.text}
      >
        {label}
      </AppText>
      {selected ? (
        <View
          testID="tick"
          style={{
            position: 'absolute',
            top: -8,
            right: -8,
            width: 26,
            height: 26,
            borderRadius: 13,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: colors.success,
            boxShadow: shadows.small,
          }}
        >
          <TickIcon size={14} color={colors.onAccent} />
        </View>
      ) : null}
    </Pressable>
  );
}
