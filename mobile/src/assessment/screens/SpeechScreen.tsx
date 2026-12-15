// Look and say (1A-1D, 2A-2E and the practice word). The item is read out and, as soon as the app
// is quiet, the server is asked to listen; the child presses nothing. What is shown never depends
// on what the child said.
import { View } from 'react-native';

import { ITEM_MIC_OPEN_S } from '../../api/limits';
import { AppText, FriendlyPopup, ListeningIndicator, ThinkingIndicator } from '../../components';
import { strings } from '../../strings';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, LetterTiles } from './parts';
import { useListenFlow } from './useListenFlow';

/** By now the microphone has closed, so a call still open means the answer is being worked on. */
export const THINKING_AFTER_MS = (ITEM_MIC_OPEN_S + 1) * 1000;

// Room for the tallest thing below the word, so the word stays put while they change.
const STATUS_HEIGHT = 344;

export function SpeechScreen({ step, busy, notHeard, stored, actions }: ItemScreenProps) {
  // 1A shows its sounds as letter tiles (`sounds`) and the child says the whole word.
  const { instruction, word, nonword, grapheme, sounds } = promptOf(step);
  const shown = word ?? nonword ?? grapheme;
  const cue = nonword ? strings.assessment.nonword : undefined;

  const { listening, thinking, askCloser, closePopup } = useListenFlow({
    busy,
    notHeard,
    stored,
    actions,
    micOpenMs: THINKING_AFTER_MS,
    done: strings.feedback.great,
  });

  return (
    <ItemFrame
      step={step}
      instruction={instruction}
      cue={cue}
      // The app must not talk into the open microphone.
      replay={!busy && !stored}
      onRead={actions.listen}
    >
      {sounds?.length && !shown ? (
        <Card>
          <LetterTiles sounds={sounds} />
        </Card>
      ) : null}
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
        onClose={closePopup}
      />
    </ItemFrame>
  );
}
