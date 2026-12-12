// /result/<child id>: the child's end screen, also where a child with a finished assessment lands
// from the list. It holds "Start reading" for the child, which opens the reading session
// (app/reading-session/), and the "Check results" button to the results (app/grown-ups/) and,
// from there, the reading history (app/history/, RS-3). Both hold figures that are not for the
// child (DESIGN.md rule 1). The route's childId is the child.
import { Redirect, useLocalSearchParams } from 'expo-router';

import { ChildEndScreen } from '../../src/assessment/screens/ChildEndScreen';

export default function ResultRoute() {
  const childId = Number(useLocalSearchParams<{ childId: string }>().childId);
  if (!Number.isInteger(childId) || childId < 1) return <Redirect href="/" />;
  return <ChildEndScreen childId={childId} />;
}
