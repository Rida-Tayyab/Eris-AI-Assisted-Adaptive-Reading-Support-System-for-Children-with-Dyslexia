// /grown-ups/<child id>[?sessionId=<id>]: what the assessment found, for grown-ups. Reached by
// "Check results" on the child's end screen. With a session id it shows that session's
// result; without one, the session behind the child's current profile.
import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';

import { type SessionResult } from '../../src/api/client';
import { AppText, BigButton } from '../../src/components';
import { Page } from '../../src/components/Page';
import { GrownUpResult } from '../../src/grown-ups/GrownUpResult';
import { loadResult } from '../../src/grown-ups/load';
import { strings } from '../../src/strings';

function Results({ childId, sessionId }: { childId: number; sessionId?: number }) {
  const router = useRouter();
  const [result, setResult] = useState<SessionResult | null>(null);
  const [problem, setProblem] = useState(false);
  // Changing it asks again (the "Try again" button).
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    // A reply that arrives after leaving the page, or after a newer request, is dropped.
    let current = true;
    loadResult(childId, sessionId)
      .then((reply) => current && setResult(reply))
      .catch(() => current && setProblem(true));
    return () => {
      current = false;
    };
  }, [childId, sessionId, attempt]);

  const tryAgain = useCallback(() => {
    setProblem(false);
    setAttempt((n) => n + 1);
  }, []);

  return (
    <Page title={strings.grownUps.title} backTo={`/result/${childId}`}>
      {!result && !problem && (
        <AppText variant="instruction" center>
          {strings.grownUps.loading}
        </AppText>
      )}
      {problem && (
        <>
          <AppText variant="instruction" center accessibilityRole="alert">
            {strings.grownUps.problem}
          </AppText>
          <BigButton label={strings.actions.retry} onPress={tryAgain} />
        </>
      )}
      {result && <GrownUpResult result={result} />}
      <BigButton
        variant="secondary"
        label={strings.history.open}
        onPress={() => router.push(`/history/${childId}`)}
      />
      <BigButton
        variant="secondary"
        label={strings.children.choose}
        onPress={() => router.replace('/children')}
      />
    </Page>
  );
}

export default function GrownUpsRoute() {
  const params = useLocalSearchParams<{ childId: string; sessionId?: string }>();
  const childId = Number(params.childId);
  if (!Number.isInteger(childId) || childId < 1) return <Redirect href="/" />;
  const sessionId = params.sessionId === undefined ? undefined : Number(params.sessionId);
  // A session id that is not a whole number is ignored: the child's current result is shown.
  const valid = sessionId !== undefined && Number.isInteger(sessionId) && sessionId > 0;
  // The key gives a different child or session a fresh page, not the last one's result.
  return (
    <Results
      key={`${childId}-${valid ? sessionId : ''}`}
      childId={childId}
      sessionId={valid ? sessionId : undefined}
    />
  );
}
