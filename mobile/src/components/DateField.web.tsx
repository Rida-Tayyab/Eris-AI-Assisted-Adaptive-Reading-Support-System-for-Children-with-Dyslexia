// The web version of DateField: the browser's own date input and calendar. (The phone date picker
// package draws nothing on the web.)
import { createElement } from 'react';
import { View } from 'react-native';

import { type DateFieldProps, isoDay } from '../children/date';
import { useTheme } from '../theme';
import { AppText } from './AppText';
import { useFieldStyle } from './useFieldStyle';

export function DateField({ label, value, earliest, onChange }: DateFieldProps) {
  const { colors, spacing, textStyles } = useTheme();
  const box = useFieldStyle();
  const { size, font } = textStyles.instruction;

  return (
    <View style={{ gap: spacing.xs }}>
      <AppText variant="instruction">{label}</AppText>
      {createElement('input', {
        type: 'date',
        'aria-label': label,
        value,
        min: earliest,
        max: isoDay(new Date()),
        onChange: (event: { target: { value: string } }) => onChange(event.target.value),
        style: {
          ...box,
          borderStyle: 'solid',
          boxSizing: 'border-box',
          width: '100%',
          padding: `0 ${spacing.md}px`,
          color: colors.text,
          fontFamily: font,
          fontSize: size,
        },
      })}
    </View>
  );
}
