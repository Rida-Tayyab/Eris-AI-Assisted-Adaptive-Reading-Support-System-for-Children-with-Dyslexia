// The end of an assessment. The child sees a celebration; the result itself is for grown-ups
// (app/grown-ups/), one held button away.
import type { SessionResult } from '../../api/client';
import { ChildEndScreen } from './ChildEndScreen';

export function ResultScreen({ result }: { result: SessionResult }) {
  return <ChildEndScreen childId={result.child_id} sessionId={result.session_id} />;
}
