// The child's end screen: a celebration and "Start reading". It shows no level and no figures
// (DESIGN.md rule 1). Grown-ups reach the results with "Check results".
import { useRouter } from 'expo-router';

import { BigButton } from '../../components';
import { StartReadingButton } from '../../reading-session/StartReadingButton';
import { strings } from '../../strings';
import { MessageScreen } from './MessageScreen';

type Props = {
  childId: number;
  /** The assessment that just ended, if this screen follows one. */
  sessionId?: number;
};

export function ChildEndScreen({ childId, sessionId }: Props) {
  const router = useRouter();
  const results = sessionId
    ? `/grown-ups/${childId}?sessionId=${sessionId}`
    : `/grown-ups/${childId}`;

  return (
    <MessageScreen message={strings.assessment.done} pipSize={150}>
      <StartReadingButton childId={childId} />
      <BigButton
        variant="secondary"
        label={strings.grownUps.open}
        onPress={() => router.push(results)}
      />
    </MessageScreen>
  );
}
