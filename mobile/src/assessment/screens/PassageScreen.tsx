// The passage (Stage 3, read once; Stage 4 is scored from the same reading). The title, the story
// and its picture, if it has one, are shown and the instruction is read out; as soon as the app is
// quiet the server is asked to listen, and the child just reads. The story itself is never read
// aloud, and nothing on screen follows the child's voice or says how it went: no highlighting, no
// live feedback. The server decides when the reading is over (a long silence), so the screen only
// waits for its reply. A long story scrolls.
import { View } from 'react-native';

import { PASSAGE_MIC_OPEN_S } from '../../api/limits';
import { AppText, FriendlyPopup, ListeningIndicator, ThinkingIndicator } from '../../components';
import { StoryPicture } from '../../reading-session/screens/StoryPicture';
import { strings } from '../../strings';
import { useTheme } from '../../theme';
import { readingLayout } from '../../theme/tokens';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card } from './parts';
import { useListenFlow } from './useListenFlow';

/** By now the microphone has closed, so a call still open means the reading is being scored. */
export const PASSAGE_THINKING_AFTER_MS = (PASSAGE_MIC_OPEN_S + 1) * 1000;

// The listening bar's height (compact), so the story does not jump when it appears.
const STATUS_HEIGHT = 88;

export function PassageScreen({ step, busy, notHeard, stored, actions }: ItemScreenProps) {
  const { textStyles, radius } = useTheme();
  const { title, text, image_url } = promptOf(step);

  const { listening, thinking, askCloser, closePopup } = useListenFlow({
    busy,
    notHeard,
    stored,
    actions,
    micOpenMs: PASSAGE_THINKING_AFTER_MS,
    done: strings.feedback.wellDone,
  });

  return (
    <ItemFrame
      step={step}
      instruction={strings.assessment.readyToRead}
      // The app must not talk into the open microphone.
      replay={!busy && !stored}
      onRead={actions.listen}
    >
      {/* Above the story, so it is seen without scrolling a long one. */}
      <View style={{ minHeight: STATUS_HEIGHT, alignItems: 'center', justifyContent: 'center' }}>
        <ListeningIndicator compact active={listening && !thinking} />
        <ThinkingIndicator visible={thinking} />
        {stored && !busy ? (
          <AppText variant="title" center accessibilityLiveRegion="polite">
            {strings.feedback.wellDone}
          </AppText>
        ) : null}
      </View>
      <Card maxWidth={readingLayout.pageMaxWidth}>
        {title ? (
          <AppText variant="title" center>
            {title}
          </AppText>
        ) : null}
        {image_url ? (
          <View style={{ width: '100%', overflow: 'hidden', borderRadius: radius.tile }}>
            <StoryPicture url={image_url} height={readingLayout.passagePictureHeight} />
          </View>
        ) : null}
        {/* Left-aligned with a tall line: easier to follow from line to line than centred text. */}
        <AppText
          variant="story"
          style={{
            alignSelf: 'stretch',
            lineHeight: Math.round(textStyles.story.size * readingLayout.passageLineHeight),
          }}
        >
          {text}
        </AppText>
      </Card>
      <FriendlyPopup
        visible={askCloser}
        title={strings.moveCloser.title}
        message={strings.moveCloser.message}
        onClose={closePopup}
      />
    </ItemFrame>
  );
}
