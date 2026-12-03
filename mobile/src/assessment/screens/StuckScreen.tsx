// For a refusal that a retry cannot change (an unknown child, for example): the way back home.
import { useRouter } from 'expo-router';

import { strings } from '../../strings';
import { MessageScreen } from './MessageScreen';

export function StuckScreen() {
  const router = useRouter();
  // replace, not back: the page may have been opened directly, with nothing behind it.
  return (
    <MessageScreen
      message={strings.assessment.stuck}
      action={{ label: strings.assessment.back, onPress: () => router.replace('/') }}
    />
  );
}
