// "Start reading" for a child: opens their reading session (a new one, or the one left open).
// FE-12's result screen puts this button on it.
import { useRouter } from 'expo-router';
import { useState } from 'react';

import { AppText, BigButton } from '../components';
import { strings } from '../strings';
import { openReadingSession, readingSessionHref } from './start';

export function StartReadingButton({ childId }: { childId: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(false);

  const start = async () => {
    setBusy(true);
    setProblem(false);
    try {
      router.push(readingSessionHref(await openReadingSession(childId)));
    } catch {
      setProblem(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {problem ? (
        <AppText variant="instruction" center accessibilityLiveRegion="polite">
          {strings.reading.startProblem}
        </AppText>
      ) : null}
      <BigButton
        label={busy ? strings.reading.starting : strings.reading.start}
        onPress={start}
        disabled={busy}
      />
    </>
  );
}
