// One whole reading session: shows whichever screen the runner asks for.
import { View } from 'react-native';

import { MessageScreen } from '../assessment/screens/MessageScreen';
import { StuckScreen } from '../assessment/screens/StuckScreen';
import { strings } from '../strings';
import { CueScreen } from './screens/CueScreen';
import { FinishedScreen } from './screens/FinishedScreen';
import { SentenceScreen } from './screens/SentenceScreen';
import { useReadingSession } from './useReadingSession';

/** Give it `key={sessionId}`: a different session is a different story. */
export function ReadingSession({ sessionId }: { sessionId: number }) {
  const { view, stepNo, following, retry, closePopup, persistent } = useReadingSession(sessionId);

  const tryAgain = { label: strings.actions.retry, onPress: retry };

  switch (view.screen) {
    case 'loading':
      // The first passage after a server start can take a while (its phones are looked up).
      return <MessageScreen message={strings.reading.loading} thinking />;
    case 'waiting':
      return <MessageScreen message={strings.assessment.waiting} action={tryAgain} />;
    case 'problem':
      return <MessageScreen message={strings.assessment.problem} action={tryAgain} />;
    case 'stuck':
      return <StuckScreen />;
    case 'noMic':
      return <MessageScreen message={strings.reading.noMic} action={tryAgain} />;
    case 'cue':
      return (
        <View key={stepNo} testID="screen-cue" style={{ flex: 1 }}>
          <CueScreen cue={view.cue} persistent={persistent} />
        </View>
      );
    case 'closing':
      return <MessageScreen message={strings.reading.closing} />;
    case 'finished':
      return <FinishedScreen />;
    case 'sentence':
      return (
        // The key gives every sentence a fresh screen.
        <View key={`sentence-${view.number}`} testID="screen-sentence" style={{ flex: 1 }}>
          <SentenceScreen view={view} following={following} onPopupClosed={closePopup} />
        </View>
      );
  }
}
