// A cue shown on its own just before a sentence, when its word is not in that sentence. It moves
// on by itself (useReadingSession.ts); there is nothing to press.
import { View } from 'react-native';

import { AppText, Pip, ScreenBackground } from '../../components';
import { Card } from '../../assessment/screens/parts';
import { strings } from '../../strings';
import { isAudioCue } from '../pacing';
import type { Support } from '../supports';
import { CueWord, useSentenceLook } from './SentenceText';

export function CueScreen({ cue, persistent }: { cue: Support; persistent: Support[] }) {
  const look = useSentenceLook(persistent);
  return (
    <ScreenBackground>
      <View
        testID="cue"
        accessibilityLiveRegion="polite"
        style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 24, padding: 24 }}
      >
        <Pip size={90} />
        <AppText variant="instruction" center>
          {isAudioCue(cue.intervention_id) ? strings.reading.cueListen : strings.reading.cueLook}
        </AppText>
        <Card>
          <CueWord text={cue.word ?? ''} cue={cue} look={look} />
        </Card>
      </View>
    </ScreenBackground>
  );
}
