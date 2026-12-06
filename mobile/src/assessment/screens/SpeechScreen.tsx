// Listen and say (1A, 1D, 2A-2E and the practice word). The item is read out and, as soon as the
// app is quiet, the server is asked to listen; the child presses nothing. What is shown never
// depends on what the child said.
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { ITEM_MIC_OPEN_S } from '../../api/limits';
import { AppText, FriendlyPopup, ListeningIndicator, ThinkingIndicator } from '../../components';
import { readAloud, whenQuiet } from '../../speech';
import { strings } from '../../strings';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card } from './parts';

/** The shortest time "move closer" stays up by itself, even if it cannot be read aloud. */
export const POPUP_MIN_MS = 2500;
/** How long "Great!" stays up before the next item. */
export const GREAT_PAUSE_MS = 1200;
/** By now the microphone has closed, so a call still open means the answer is being worked on.
 * The server sends nothing in between, and "thinking" must not show while the child may talk. */
export const THINKING_AFTER_MS = (ITEM_MIC_OPEN_S + 1) * 1000;

// Room for the tallest thing below the word, so the word stays put while they change.
const STATUS_HEIGHT = 344;

export function SpeechScreen({ step, busy, notHeard, stored, actions }: ItemScreenProps) {
  // 1A has none of these: its sounds are only played (prompt.audio), never shown.
  const { instruction, word, nonword, grapheme } = promptOf(step);
  const shown = word ?? nonword ?? grapheme;
  const cue = nonword ? strings.assessment.nonword : undefined;

  const listening = busy && !stored;
  // The "nothing heard" reply whose popup has been closed.
  const [closed, setClosed] = useState(0);
  const askCloser = notHeard > closed;
  // The attempt (counted by notHeard) whose microphone time has run out.
  const [overdue, setOverdue] = useState<number | null>(null);
  const thinking = (listening && overdue === notHeard) || (stored && busy);

  // The popup closes itself once its message has been read; "OK" closes it sooner.
  useEffect(() => {
    if (!askCloser) return;
    let cancel = () => {};
    const timer = setTimeout(() => {
      cancel = whenQuiet(() => setClosed(notHeard));
    }, POPUP_MIN_MS);
    return () => {
      clearTimeout(timer);
      cancel();
    };
  }, [askCloser, notHeard]);

  // Either way, listening starts again by itself. By now the popup has stopped talking.
  useEffect(() => {
    if (closed > 0) actions.listen();
  }, [closed, actions]);

  useEffect(() => {
    if (!listening) return;
    const timer = setTimeout(() => setOverdue(notHeard), THINKING_AFTER_MS);
    return () => clearTimeout(timer);
  }, [listening, notHeard]);

  useEffect(() => {
    if (!stored) return;
    const stop = readAloud(strings.feedback.great);
    const timer = setTimeout(actions.carryOn, GREAT_PAUSE_MS);
    return () => {
      clearTimeout(timer);
      stop();
    };
  }, [stored, actions]);

  return (
    <ItemFrame
      step={step}
      instruction={instruction}
      cue={cue}
      // The app must not talk into the open microphone.
      replay={!busy && !stored}
      onRead={actions.listen}
    >
      {shown ? (
        <Card>
          {cue ? (
            <AppText variant="instruction" center>
              {cue}
            </AppText>
          ) : null}
          <AppText variant={grapheme ? 'letter' : 'word'} center>
            {shown}
          </AppText>
        </Card>
      ) : null}
      <View style={{ minHeight: STATUS_HEIGHT, alignItems: 'center', justifyContent: 'center' }}>
        <ListeningIndicator active={listening && !thinking} />
        <ThinkingIndicator visible={thinking} />
        {stored && !busy ? (
          <AppText variant="title" center accessibilityLiveRegion="polite">
            {strings.feedback.great}
          </AppText>
        ) : null}
      </View>
      <FriendlyPopup
        visible={askCloser}
        title={strings.moveCloser.title}
        message={strings.moveCloser.message}
        onClose={() => setClosed(notHeard)}
      />
    </ItemFrame>
  );
}
