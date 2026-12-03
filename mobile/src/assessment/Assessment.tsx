// One whole assessment for one child: shows whichever screen the runner asks for.
import { type ComponentType } from 'react';
import { View } from 'react-native';

import { strings } from '../strings';
import type { ItemScreenName } from './runner';
import { type ItemScreenProps } from './screens/ItemFrame';
import { MessageScreen } from './screens/MessageScreen';
import { MicCheckScreen } from './screens/MicCheckScreen';
import { PassageScreen } from './screens/PassageScreen';
import { QuestionScreen } from './screens/QuestionScreen';
import { ResultScreen } from './screens/ResultScreen';
import { SpeechScreen } from './screens/SpeechScreen';
import { StuckScreen } from './screens/StuckScreen';
import { TapScreen } from './screens/TapScreen';
import { useAssessment } from './useAssessment';

const ITEM_SCREENS: Record<ItemScreenName, ComponentType<ItemScreenProps>> = {
  mic_check: MicCheckScreen,
  speech: SpeechScreen,
  tap: TapScreen,
  passage: PassageScreen,
  question: QuestionScreen,
};

/** Give it `key={childId}`: a different child is a different assessment. */
export function Assessment({ childId }: { childId: number }) {
  const { view, stepNo, busy, notHeard, micPassed, actions, retry } = useAssessment(childId);

  const tryAgain = { label: strings.actions.retry, onPress: retry };

  switch (view.screen) {
    case 'loading':
      return <MessageScreen message={strings.assessment.loading} />;
    case 'waiting':
      return <MessageScreen message={strings.assessment.waiting} action={tryAgain} />;
    case 'problem':
      return <MessageScreen message={strings.assessment.problem} action={tryAgain} />;
    case 'stuck':
      return <StuckScreen />;
    case 'result':
      return <ResultScreen result={view.result} />;
    default: {
      const Screen = ITEM_SCREENS[view.screen];
      return (
        // The key gives every step a fresh screen.
        <View key={stepNo} testID={`screen-${view.screen}`} style={{ flex: 1 }}>
          <Screen
            step={view.step}
            busy={busy}
            notHeard={notHeard}
            micPassed={micPassed}
            actions={actions}
          />
        </View>
      );
    }
  }
}
