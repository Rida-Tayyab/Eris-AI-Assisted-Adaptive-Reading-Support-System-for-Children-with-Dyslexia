// What every item screen shares: progress, the practice label, the instruction read aloud when the
// item appears, and a button to hear it again.
import { type ReactNode, useEffect } from 'react';
import { ScrollView, View } from 'react-native';

import { AppText, ProgressDots, ScreenBackground, SpeakButton } from '../../components';
import { readAloud, whenQuiet } from '../../speech';
import { strings } from '../../strings';
import { useTheme } from '../../theme';
import type { Actions } from '../useAssessment';
import type { ItemStep } from '../runner';

export type ItemScreenProps = {
  step: ItemStep;
  /** A call is open: show it, and do not offer another answer. */
  busy: boolean;
  /** Goes up each time nothing was heard; nothing was stored and the same item stays. */
  notHeard: number;
  /** The answer is in (a passed mic check, a spoken word, the story): say so, then call actions.carryOn(). */
  stored: boolean;
  actions: Actions;
};

/** The prompt fields the app reads. The backend never sends the expected answer. */
export type Prompt = {
  instruction?: string;
  word?: string;
  nonword?: string;
  /** The letters whose sound the child says (1C). The backend does not send it yet. */
  grapheme?: string;
  title?: string;
  text?: string;
  /** A picture for the passage, if it has one: a path on the backend. */
  image_url?: string | null;
  question?: string;
  /** Played, never displayed. */
  audio?: { tts_text?: string };
};

export const promptOf = (step: ItemStep) => step.item.prompt as Prompt;

type Props = {
  step: ItemStep;
  /** Shown and read aloud. */
  instruction?: string;
  /** Read aloud before the instruction. The screen shows it itself. */
  cue?: string;
  /** False takes "Hear it again" away, for example while the microphone is open. */
  replay?: boolean;
  /** Called once the item has been read out and the app is quiet. Keep it the same function. */
  onRead?: () => void;
  children: ReactNode;
};

export function ItemFrame({ step, instruction, cue, replay = true, onRead, children }: Props) {
  const { touchTarget } = useTheme();
  const spoken = [...new Set([cue, instruction, promptOf(step).audio?.tts_text])]
    .filter(Boolean)
    .join(' ');

  useEffect(() => {
    const stop = readAloud(spoken);
    const cancel = onRead && whenQuiet(onRead);
    return () => {
      // Cancelled first: leaving the screen is not the item having been read.
      cancel?.();
      stop();
    };
  }, [spoken, onRead]);

  return (
    <ScreenBackground>
      <ScrollView
        contentContainerStyle={{
          flexGrow: 1,
          alignItems: 'center',
          justifyContent: 'center',
          gap: 24,
          padding: 24,
        }}
      >
        {step.progress ? <ProgressDots progress={step.progress} /> : null}
        {step.kind === 'practice' ? (
          <AppText variant="title">{strings.assessment.practice}</AppText>
        ) : null}
        {instruction ? (
          <AppText variant="instruction" center>
            {instruction}
          </AppText>
        ) : null}
        {/* The space stays, so the words below do not jump when the button goes. */}
        {replay ? <SpeakButton text={spoken} /> : <View style={{ height: touchTarget.speakButton }} />}
        {children}
      </ScrollView>
    </ScreenBackground>
  );
}
