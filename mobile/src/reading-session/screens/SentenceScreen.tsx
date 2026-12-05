// One sentence of the story, hands-free: shown, listened to, then a few kind words. Nothing here
// says how the sentence was read. A slim bar of controls on top (progress, "Hear it again", the
// listening state), then the story page as in a picture book: its picture as big as the screen
// allows, the sentence under it.
import { useEffect, useState } from 'react';
import { ScrollView, useWindowDimensions, View } from 'react-native';

import {
  AppText,
  FriendlyPopup,
  ListeningIndicator,
  ProgressDots,
  ScreenBackground,
  SpeakButton,
  ThinkingDots,
} from '../../components';
import { strings } from '../../strings';
import { useTheme } from '../../theme';
import { readingLayout } from '../../theme/tokens';
import { PACING } from '../pacing';
import type { SentenceView } from '../runner';
import { isOn } from '../supports';
import { SentenceText } from './SentenceText';
import { StoryPicture, storyPageSize } from './StoryPicture';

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
  const { colors, shadows, radius, edgeWidth } = useTheme();
  const screenSize = useWindowDimensions();
  const { pageWidth, pictureHeight } = storyPageSize(screenSize.width, screenSize.height);
  const { sentence, phase, persistent } = view;
  const wordCount = sentence.tokens.filter((token) => token.word_index !== null).length;
  const flow = { queue: [], persistent };
  const paced = usePacedHighlight(
    isOn(flow, 'paced_word_highlight') && phase === 'listening',
    wordCount,
  );
  // The instruction is shown with the first sentence; later, only the gentle prompt after a
  // long silence. (Every sentence is listened to the same way.)
  const instruction = view.prompted
    ? strings.reading.prompt
    : view.number === 1
      ? strings.reading.instruction
      : null;

  return (
    <ScreenBackground>
      <ScrollView
        contentContainerStyle={{
          flexGrow: 1,
          alignItems: 'center',
          justifyContent: 'center',
          gap: 12,
          padding: readingLayout.screenPadding,
        }}
      >
        <View
          testID="story-bar"
          style={{
            width: '100%',
            maxWidth: readingLayout.pageMaxWidth,
            flexDirection: 'row',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'center',
            columnGap: 28,
            rowGap: 8,
            minHeight: 80,
          }}
        >
          <ProgressDots
            kind="story"
            progress={{ stage: 1, item_number: view.number, items_in_stage: view.total }}
          />
          <SpeakButton text={sentence.text} />
          {phase === 'listening' ? <ListeningIndicator compact active={view.recording} /> : null}
          {phase === 'sending' ? (
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 16 }}>
              <ThinkingDots />
              <AppText variant="title" accessibilityLiveRegion="polite">
                {strings.thinking}
              </AppText>
            </View>
          ) : null}
          {phase === 'after' ? (
            <AppText variant="title" center accessibilityLiveRegion="polite">
              {strings.feedback.neutral}
            </AppText>
          ) : null}
        </View>
        {instruction ? (
          <AppText variant="instruction" center accessibilityLiveRegion="polite">
            {instruction}
          </AppText>
        ) : null}
        <View
          testID="story-page"
          style={{
            width: pageWidth,
            maxWidth: '100%',
            overflow: 'hidden',
            borderRadius: radius.popup,
            backgroundColor: colors.surface,
            borderWidth: edgeWidth,
            borderColor: colors.edge,
            boxShadow: shadows.large,
          }}
        >
          <StoryPicture url={sentence.image_url} height={pictureHeight} />
          <View style={{ alignItems: 'center', paddingVertical: 20, paddingHorizontal: 20 }}>
            <SentenceText
              sentence={sentence}
              onWord={view.onWord}
              persistent={persistent}
              highlight={phase === 'listening' ? (following ?? paced) : null}
            />
          </View>
        </View>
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
