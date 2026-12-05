// Placeholder: FE-11 puts the result screen here. Until then it holds what FE-12 needs from this
// page: "Start reading" for the child, which opens the reading session (app/reading-session/).
// The route's childId is the child.
import { Redirect, useLocalSearchParams } from 'expo-router';

import { AppText } from '../../src/components';
import { Page } from '../../src/components/Page';
import { StartReadingButton } from '../../src/reading-session/StartReadingButton';
import { strings } from '../../src/strings';

export default function ResultScreen() {
  const childId = Number(useLocalSearchParams<{ childId: string }>().childId);
  if (!Number.isInteger(childId) || childId < 1) return <Redirect href="/" />;
  return (
    <Page title={strings.comingSoon.result} backTo="/children">
      <AppText variant="instruction" center>
        {strings.comingSoon.message}
      </AppText>
      <StartReadingButton childId={childId} />
    </Page>
  );
}
