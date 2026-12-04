// /assessment/<child id>. Opening it again (also after the app was closed) resumes the child's
// open session.
import { Redirect, useLocalSearchParams } from 'expo-router';

import { Assessment } from '../../src/assessment/Assessment';

export default function AssessmentRoute() {
  const childId = Number(useLocalSearchParams<{ childId: string }>().childId);
  if (!Number.isInteger(childId) || childId < 1) return <Redirect href="/" />;
  return <Assessment key={childId} childId={childId} />;
}
