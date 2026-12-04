// Adds a child, then goes straight to their assessment (a new child has not had one).
import { Picker } from '@react-native-picker/picker';
import { useRouter } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { StyleSheet, Switch, TextInput, type TextInputProps, View } from 'react-native';

import { createChild } from '../../src/api/client';
import { GRADES } from '../../src/api/limits';
import {
  type ChildDraft,
  type ChildErrors,
  checkChild,
  earliestBirthDay,
  EMPTY_DRAFT,
} from '../../src/children/form';
import { AppText, BigButton } from '../../src/components';
import { DateField } from '../../src/components/DateField';
import { Page } from '../../src/components/Page';
import { useFieldStyle } from '../../src/components/useFieldStyle';
import { strings } from '../../src/strings';
import { useTheme } from '../../src/theme';

const text = strings.childForm;
/** The longest name the database column holds. */
const NAME_MAX_LENGTH = 120;
/** The value of the "choose a grade" row; no grade has it. */
const NO_GRADE = 0;

function Problem({ message }: { message: string }) {
  return (
    <AppText variant="instruction" accessibilityRole="alert">
      {message}
    </AppText>
  );
}

/** The look of what is typed or picked inside a field. */
function useFieldText() {
  const { colors, textStyles } = useTheme();
  const { size, font } = textStyles.instruction;
  return { color: colors.text, fontFamily: font, fontSize: size };
}

function Field({ label, error, ...input }: TextInputProps & { label: string; error?: string }) {
  const { colors, textStyles, spacing, letterSpacing } = useTheme();
  const box = useFieldStyle();
  const fieldText = useFieldText();

  return (
    <View style={styles.group}>
      <AppText variant="instruction">{label}</AppText>
      <TextInput
        {...input}
        accessibilityLabel={label}
        placeholderTextColor={colors.textMuted}
        style={[
          box,
          fieldText,
          { paddingHorizontal: spacing.md },
          { letterSpacing: letterSpacing(textStyles.instruction.size) },
        ]}
      />
      {error && <Problem message={error} />}
    </View>
  );
}

export default function NewChildScreen() {
  const router = useRouter();
  const { colors, spacing, touchTarget } = useTheme();
  const box = useFieldStyle();
  const fieldText = useFieldText();
  const [draft, setDraft] = useState<ChildDraft>(EMPTY_DRAFT);
  const [errors, setErrors] = useState<ChildErrors>({});
  const [saving, setSaving] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const savingNow = useRef(false); // set at once, so a double tap cannot add two children
  const onScreen = useRef(true);

  useEffect(() => {
    onScreen.current = true;
    return () => {
      onScreen.current = false;
    };
  }, []);

  function change(field: keyof ChildErrors, value: Partial<ChildDraft>) {
    setDraft((current) => ({ ...current, ...value }));
    setErrors((current) => ({ ...current, [field]: undefined }));
  }

  async function save() {
    if (savingNow.current) return;
    const checked = checkChild(draft);
    setErrors(checked.errors ?? {});
    if (!checked.child) return;

    savingNow.current = true;
    setSaving(true);
    setSaveFailed(false);
    try {
      const child = await createChild(checked.child);
      // "replace": going back from the assessment must not return to a filled-in form.
      if (onScreen.current) router.replace(`/assessment/${child.id}`);
    } catch {
      savingNow.current = false;
      setSaving(false);
      setSaveFailed(true);
    }
  }

  // react-native-web colours a switch that is on with its own prop; the native types lack it.
  const webSwitch = { activeThumbColor: colors.accentDeep };

  return (
    <Page title={text.title} backTo="/children">
      <Field
        label={text.name}
        value={draft.name}
        onChangeText={(name) => change('name', { name })}
        maxLength={NAME_MAX_LENGTH}
        autoCorrect={false}
        error={errors.name && text.errors.name[errors.name]}
      />
      <View style={styles.group}>
        <DateField
          label={text.birthDate}
          placeholder={text.birthDatePlaceholder}
          value={draft.birthDate}
          earliest={earliestBirthDay()}
          onChange={(birthDate) => change('birthDate', { birthDate })}
        />
        {errors.birthDate && <Problem message={text.errors.birthDate[errors.birthDate]} />}
      </View>
      <View style={styles.group}>
        <AppText variant="instruction">{text.grade}</AppText>
        <View style={[box, styles.pickerBox]}>
          <Picker
            testID="grade-picker"
            accessibilityLabel={text.grade}
            selectedValue={draft.grade ?? NO_GRADE}
            // The web hands the value back as a text.
            onValueChange={(value) => change('grade', { grade: Number(value) || null })}
            style={[fieldText, styles.picker, { marginHorizontal: spacing.xs }]}
          >
            <Picker.Item label={text.gradePlaceholder} value={NO_GRADE} />
            {GRADES.map((grade) => (
              <Picker.Item key={grade} label={strings.children.grade(grade)} value={grade} />
            ))}
          </Picker>
        </View>
        {errors.grade && <Problem message={text.errors.grade[errors.grade]} />}
      </View>
      <View style={[styles.consent, { minHeight: touchTarget.button }]}>
        <View style={styles.consentText}>
          <AppText variant="instruction">{text.consent}</AppText>
          <AppText variant="label">{text.consentHint}</AppText>
        </View>
        <Switch
          {...webSwitch}
          accessibilityLabel={text.consent}
          value={draft.consentAudio}
          onValueChange={(consentAudio) => setDraft((current) => ({ ...current, consentAudio }))}
          trackColor={{ false: colors.textMuted, true: colors.accentLight }}
          thumbColor={draft.consentAudio ? colors.accentDeep : colors.surface}
        />
      </View>
      {saveFailed && <Problem message={text.saveProblem} />}
      <BigButton label={saving ? text.saving : text.save} disabled={saving} onPress={() => void save()} />
    </Page>
  );
}

const styles = StyleSheet.create({
  group: { gap: 8 },
  pickerBox: { justifyContent: 'center' },
  picker: {
    minHeight: 52,
    paddingHorizontal: 8,
    borderWidth: 0,
    borderRadius: 14,
    backgroundColor: 'transparent',
  },
  consent: { flexDirection: 'row', alignItems: 'center', gap: 16 },
  consentText: { flex: 1, gap: 4 },
});
