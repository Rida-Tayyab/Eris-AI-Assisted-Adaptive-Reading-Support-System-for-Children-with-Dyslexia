// The story is done and the session closed. Nothing about the reading is shown to the child.
import { useRouter } from 'expo-router';

import { MessageScreen } from '../../assessment/screens/MessageScreen';
import { strings } from '../../strings';

export function FinishedScreen() {
  const router = useRouter();
  // replace, not back: the reading session is over and should not be returned to.
  return (
    <MessageScreen
      message={strings.reading.finished}
      action={{ label: strings.reading.home, onPress: () => router.replace('/') }}
    />
  );
}
