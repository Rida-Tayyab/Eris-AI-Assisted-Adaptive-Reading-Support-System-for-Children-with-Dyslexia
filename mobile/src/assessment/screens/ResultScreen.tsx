// Placeholder until FE-11: the child's end screen. Nothing from the result is shown to the child.
import { strings } from '../../strings';
import type { SessionResult } from '../../api/client';
import { MessageScreen } from './MessageScreen';

export function ResultScreen(_props: { result: SessionResult }) {
  return <MessageScreen message={strings.assessment.done} />;
}
