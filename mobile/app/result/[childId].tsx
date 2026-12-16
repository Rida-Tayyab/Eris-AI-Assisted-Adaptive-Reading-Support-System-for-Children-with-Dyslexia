// The child's end screen: Pip says thank you, then "Start reading" opens the reading session
// (app/reading-session/). It shows nothing about the answers (DESIGN.md rule 1). The grown-ups'
// ways to the summary and the reading history are labelled for grown-ups: they show figures,
// which are not for the child. The route's childId is the child.
import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import { View } from 'react-native';

import { AppText, BigButton, Pip } from '../../src/components';
import { Page } from '../../src/components/Page';
import { StartReadingButton } from '../../src/reading-session/StartReadingButton';
import { strings } from '../../src/strings';

export default function ResultScreen() {
  const router = useRouter();
  const childId = Number(useLocalSearchParams<{ childId: string }>().childId);
  if (!Number.isInteger(childId) || childId < 1) return <Redirect href="/" />;
  return (
    <Page title={strings.result.title} backTo="/children">
      <View style={{ alignItems: 'center' }}>
        <Pip size={120} />
      </View>
      <AppText variant="instruction" center>
        {strings.result.message}
      </AppText>
      <StartReadingButton childId={childId} />
      <BigButton
        variant="secondary"
        label={strings.summary.open}
        onPress={() => router.push(`/summary/${childId}`)}
      />
      <BigButton
        variant="secondary"
        label={strings.history.open}
        onPress={() => router.push(`/history/${childId}`)}
      />
    </Page>
  );
}
