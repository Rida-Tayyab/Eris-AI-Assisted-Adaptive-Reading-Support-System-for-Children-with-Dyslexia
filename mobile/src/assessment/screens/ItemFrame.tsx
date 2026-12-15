// What every item screen shares: progress, the practice label, the instruction read aloud when the
// item appears, and a button to hear it again.
import { type ReactNode, useEffect } from 'react';
import { ScrollView, View } from 'react-native';

import { API_URL } from '../../api/config';
import { canPlayClips } from '../../clips';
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
  /** The letters whose sound the child says (1C). */
  grapheme?: string;
  /** A word's sounds, shown one per tile (1A); the child says the whole word. */
  sounds?: string[];
  title?: string;
  text?: string;
  /** A picture for the passage, if it has one: a path on the backend. */
  image_url?: string | null;
  question?: string;
  /** Played, never displayed. `clips` (1A): recorded sounds, paths on the backend, played in
   * order instead of reading `tts_text`, which the app's voice cannot say as single sounds. */
  audio?: { tts_text?: string; clips?: string[] };
};

export const promptOf = (step: ItemStep) => step.item.prompt as Prompt;

/** The item's recorded sounds as full URLs, or none where this platform cannot play them. */
export const clipsOf = (step: ItemStep): string[] =>
  canPlayClips ? (promptOf(step).audio?.clips ?? []).map((path) => `${API_URL}${path}`) : [];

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
  const clips = clipsOf(step);
  // With clips, the sounds are played, not read: tts_text would say them a second time.
  const ttsText = clips.length > 0 ? undefined : promptOf(step).audio?.tts_text;
  const spoken = [...new Set([cue, instruction, ttsText])].filter(Boolean).join(' ');
  const clipKey = clips.join(' ');

  useEffect(() => {
    const stop = readAloud(spoken, undefined, { clips: clipKey ? clipKey.split(' ') : [] });
    const cancel = onRead && whenQuiet(onRead);
    return () => {
      // Cancelled first: leaving the screen is not the item having been read.
      cancel?.();
      stop();
    };
  }, [spoken, clipKey, onRead]);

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
        {replay ? <SpeakButton text={spoken} clips={clips} /> : <View style={{ height: touchTarget.speakButton }} />}
        {children}
      </ScrollView>
    </ScreenBackground>
  );
}
