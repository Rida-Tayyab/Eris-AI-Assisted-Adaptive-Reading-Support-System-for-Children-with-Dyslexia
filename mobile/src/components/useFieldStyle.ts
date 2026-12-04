import { useTheme } from '../theme';

/** The box round a form field, so text, date and list fields look alike. */
export function useFieldStyle() {
  const { colors, touchTarget, radius, border } = useTheme();
  return {
    minHeight: touchTarget.button,
    borderRadius: radius.tile,
    borderWidth: border.secondary,
    borderColor: colors.accent,
    backgroundColor: colors.surface,
  };
}
