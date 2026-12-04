import { Text, type TextProps } from 'react-native';

import { useTheme } from '../theme';
import { type FontVariant } from '../theme/tokens';

type Props = TextProps & {
  /** Which text style from the theme to use. */
  variant: FontVariant;
  muted?: boolean;
  /** Overrides the theme text colour (for text on an accent fill, for example). */
  color?: string;
  center?: boolean;
};

/** All text in the kit goes through here, so font, size and letter spacing follow the theme. */
export function AppText({ variant, muted, color, center, style, ...rest }: Props) {
  const theme = useTheme();
  const { size, font } = theme.textStyles[variant];
  return (
    <Text
      {...rest}
      style={[
        {
          // The weight is part of the font file, so no fontWeight here.
          fontFamily: font,
          fontSize: size,
          letterSpacing: theme.letterSpacing(size),
          color: color ?? (muted ? theme.colors.textMuted : theme.colors.text),
          textAlign: center ? 'center' : undefined,
        },
        style,
      ]}
    />
  );
}
