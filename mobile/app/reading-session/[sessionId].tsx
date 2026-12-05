// A reading session. The route's sessionId is the reading session (started by "Start reading").
import { Redirect, useLocalSearchParams } from 'expo-router';

import { ReadingSession } from '../../src/reading-session/ReadingSession';

export default function ReadingSessionRoute() {
  const sessionId = Number(useLocalSearchParams<{ sessionId: string }>().sessionId);
  if (!Number.isInteger(sessionId) || sessionId < 1) return <Redirect href="/" />;
  return <ReadingSession key={sessionId} sessionId={sessionId} />;
}
