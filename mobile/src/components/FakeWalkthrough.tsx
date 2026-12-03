// Only shown with the fake API: goes through a whole sample assessment with no backend.
import { useRouter } from 'expo-router';

import { strings } from '../strings';
import { BigButton } from './BigButton';

export function FakeWalkthrough() {
  const router = useRouter();
  return <BigButton label={strings.fake.start} onPress={() => router.push('/assessment/1')} />;
}
