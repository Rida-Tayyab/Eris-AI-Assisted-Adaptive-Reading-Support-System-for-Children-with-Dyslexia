// Stands in for a screen that has not been built yet.
import { strings } from '../strings';
import { AppText } from './AppText';
import { Page } from './Page';

export function ComingSoon({ title }: { title: string }) {
  return (
    <Page title={title} backTo="/children">
      <AppText variant="instruction" center>
        {strings.comingSoon.message}
      </AppText>
    </Page>
  );
}
