// A past date (or today), picked with the phone's own date picker. On the web, DateField.web.tsx
// is used instead.
import DateTimePicker from '@react-native-community/datetimepicker';
import { useState } from 'react';
import { Platform, Pressable, View } from 'react-native';

import { type DateFieldProps, fromIsoDay, isoDay } from '../children/date';
import { strings } from '../strings';
import { useTheme } from '../theme';
import { AppText } from './AppText';
import { BigButton } from './BigButton';
import { useFieldStyle } from './useFieldStyle';

export function DateField({ label, value, earliest, placeholder, onChange }: DateFieldProps) {
  const { spacing } = useTheme();
  const box = useFieldStyle();
  const [open, setOpen] = useState(false);
  const ios = Platform.OS === 'ios';
  const shown = value ? fromIsoDay(value).toLocaleDateString() : placeholder;

  return (
    <View style={{ gap: spacing.xs }}>
      <AppText variant="instruction">{label}</AppText>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={label}
        accessibilityValue={{ text: shown }}
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen(!open)}
        style={[box, { justifyContent: 'center', paddingHorizontal: spacing.md }]}
      >
        <AppText variant="instruction" muted={!value}>
          {shown}
        </AppText>
      </Pressable>
      {open && (
        <DateTimePicker
          testID="date-picker"
          mode="date"
          // Android shows a dialog; iOS shows the calendar here on the page.
          display={ios ? 'inline' : 'default'}
          value={value ? fromIsoDay(value) : new Date()}
          minimumDate={fromIsoDay(earliest)}
          maximumDate={new Date()}
          onValueChange={(_event, date) => {
            // The Android dialog reports a confirmed day. The iOS calendar also reports a
            // change of month or year, so it stays open until "Done".
            if (!ios) setOpen(false);
            onChange(isoDay(date));
          }}
          onDismiss={() => setOpen(false)}
        />
      )}
      {open && ios && (
        <BigButton variant="secondary" label={strings.actions.done} onPress={() => setOpen(false)} />
      )}
    </View>
  );
}
