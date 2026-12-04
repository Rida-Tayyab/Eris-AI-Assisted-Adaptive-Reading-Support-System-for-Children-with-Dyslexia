// One sentence of the story, hands-free: shown, listened to, then a few kind words. Nothing here
// says how the sentence was read.
import { useEffect, useState } from 'react';
import { ScrollView } from 'react-native';

import {
  AppText,
  FriendlyPopup,
  ListeningIndicator,
  ProgressDots,
  ScreenBackground,
  SpeakButton,
  ThinkingIndicator,
} from '../../components';
import { Card } from '../../assessment/screens/parts';
import { strings } from '../../strings';
import { PACING } from '../pacing';
import type { SentenceView } from '../runner';
import { isOn } from '../supports';
import { SentenceText } from './SentenceText';
import { StoryPicture } from './StoryPicture';

/**
 * "Word-by-word paced highlight": one word after another, then a short rest, round again. The
 * screen is new for every sentence, so it starts from the first word.
 */
export function usePacedHighlight(on: boolean, wordCount: number): number | null {
  const [at, setAt] = useState(0);
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => setAt((n) => (n + 1) % (wordCount + 2)), PACING.pacedWordMs);
    return () => clearInterval(timer);
  }, [on, wordCount]);
  return on && at < wordCount ? at : null;
}

type Props = {
  view: SentenceView;
  /** The word the reader's voice is on (moving highlight), or null. */
  following: number | null;
  onPopupClosed: () => void;
};

export function SentenceScreen({ view, following, onPopupClosed }: Props) {
  const { sentence, phase, persistent } = view;
  const wordCount = sentence.tokens.filter((token) => token.word_index !== null).length;
  const flow = { queue: [], persistent };
  const paced = usePacedHighlight(
    isOn(flow, 'paced_word_highlight') && phase === 'listening',
    wordCount,
  );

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
        <ProgressDots
          kind="story"
          progress={{ stage: 1, item_number: view.number, items_in_stage: view.total }}
        />
        <StoryPicture url={sentence.image_url} />
        <AppText variant="instruction" center accessibilityLiveRegion="polite">
          {view.prompted ? strings.reading.prompt : strings.reading.instruction}
        </AppText>
        <SpeakButton text={sentence.text} />
        <Card>
          <SentenceText
            sentence={sentence}
            onWord={view.onWord}
            persistent={persistent}
            highlight={phase === 'listening' ? (following ?? paced) : null}
          />
        </Card>
        {phase === 'listening' ? <ListeningIndicator active={view.recording} /> : null}
        {phase === 'sending' ? <ThinkingIndicator visible /> : null}
        {phase === 'after' ? (
          <AppText variant="title" center accessibilityLiveRegion="polite">
            {strings.feedback.neutral}
          </AppText>
        ) : null}
        <FriendlyPopup
          visible={view.notHeard}
          title={strings.tryAgain.title}
          message={strings.tryAgain.message}
          onClose={onPopupClosed}
        />
      </ScrollView>
    </ScreenBackground>
  );
}
