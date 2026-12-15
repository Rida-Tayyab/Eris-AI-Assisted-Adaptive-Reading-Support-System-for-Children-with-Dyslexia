// Fetches the result the grown-ups' screen shows.
import { ApiError, getLearnerProfile, getResult, type SessionResult } from '../api/client';

/**
 * The result of one assessment session. With no session given (a child who comes back later), it
 * is the session that made the child's current profile.
 */
export async function loadResult(childId: number, sessionId?: number): Promise<SessionResult> {
  if (sessionId) return getResult(sessionId);
  const { last_session_id } = await getLearnerProfile(childId);
  const id = Number(last_session_id);
  if (!Number.isInteger(id) || id < 1) {
    throw new ApiError(0, 'http_error', 'The reply is missing what the app needs.');
  }
  return getResult(id);
}
