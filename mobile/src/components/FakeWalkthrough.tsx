// Only shown with the fake API: steps through one item of every type. The real assessment
// screens replace this.
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import {
  finish,
  getNextItem,
  listen,
  micCheck,
  startSession,
  type Step,
  submitTap,
} from '../api/client';
import { strings } from '../strings';

/** Sends a made-up answer of the right kind for the step. */
async function answer({ session_id, kind, item }: Step) {
  if (!item) return;
  const { item_id, target, attempt_no, response_type, options } = item;
  if (kind === 'mic_check') {
    await micCheck(session_id, { wav_base64: '' });
  } else if (response_type === 'speech' || response_type === 'passage') {
    await listen(session_id, { item_id, target, attempt_no, wav_base64: '' });
  } else {
    const first = options?.[0] as string | { id: string } | undefined;
    const chosen_option = typeof first === 'object' ? first.id : (first ?? '1');
    await submitTap(session_id, { item_id, target, attempt_no, chosen_option });
  }
}

export function FakeWalkthrough() {
  const [step, setStep] = useState<Step | null>(null);

  async function next() {
    if (!step || step.kind === 'finished') {
      setStep((await startSession(1)).step);
      return;
    }
    await answer(step);
    const following = await getNextItem(step.session_id);
    if (following.kind === 'finished') await finish(step.session_id);
    setStep(following);
  }

  const prompt = step?.item?.prompt as Record<string, string | undefined> | undefined;
  const detail = prompt && (prompt.word ?? prompt.nonword ?? prompt.text ?? prompt.question);

  return (
    <View style={styles.box}>
      {step && (
        <Text style={styles.text}>
          {step.item ? `${step.kind} · ${step.item.response_type}` : step.kind}
        </Text>
      )}
      {prompt?.instruction && <Text style={styles.text}>{prompt.instruction}</Text>}
      {detail && <Text style={styles.text}>{detail}</Text>}
      <Pressable accessibilityRole="button" onPress={next} style={styles.button}>
        <Text style={styles.buttonText}>
          {!step || step.kind === 'finished' ? strings.fake.start : strings.fake.next}
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  box: { alignItems: 'center', gap: 12 },
  text: { fontSize: 20, textAlign: 'center' },
  button: { backgroundColor: '#1d4ed8', borderRadius: 8, padding: 16 },
  buttonText: { color: '#ffffff', fontSize: 20 },
});
