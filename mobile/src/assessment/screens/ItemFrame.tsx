// What every item screen shares: progress, the practice label, the instruction read aloud when the
// item appears, and a button to hear it again.
import { type ReactNode, useEffect } from 'react';
import { ScrollView } from 'react-native';

import { AppText, ProgressDots, ScreenBackground, SpeakButton } from '../../components';
import { readAloud } from '../../speech';
import { strings } from '../../strings';
import type { Actions } from '../useAssessment';
import type { ItemStep } from '../runner';

export type ItemScreenProps = {
  step: ItemStep;
  /** A call is open: show it, and do not offer another answer. */
  busy: boolean;
  /** Goes up each time nothing was heard; nothing was stored and the same item stays. */
  notHeard: number;
  /** The mic check has passed: say so, then call actions.carryOn(). */
  micPassed: boolean;
  actions: Actions;
};

/** The prompt fields the app reads. The backend never sends the expected answer. */
export type Prompt = {
  instruction?: string;
  word?: string;
  nonword?: string;
  title?: string;
  text?: string;
  question?: string;
  /** Played, never displayed. */
  audio?: { tts_text?: string };
};

export const promptOf = (step: ItemStep) => step.item.prompt as Prompt;

type Props = {
  step: ItemStep;
  /** Shown and read aloud. */
  instruction?: string;
  /** False takes "Hear it again" away, for example while the microphone is open. */
  replay?: boolean;
  children: ReactNode;
};

export function ItemFrame({ step, instruction, replay = true, children }: Props) {
  const spoken = [...new Set([instruction, promptOf(step).audio?.tts_text])]
    .filter(Boolean)
    .join(' ');

  useEffect(() => readAloud(spoken), [spoken]);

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
        {replay ? <SpeakButton text={spoken} /> : null}
        {children}
      </ScrollView>
    </ScreenBackground>
  );
}
