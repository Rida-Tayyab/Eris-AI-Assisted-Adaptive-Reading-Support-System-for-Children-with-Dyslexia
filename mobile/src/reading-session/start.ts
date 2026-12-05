// "Start reading": the reading session to open for a child. A child with one open already (the
// app was closed part-way through a story) carries on with it, as the backend asks.
import { ApiError, startReadingSession } from '../api/client';

/** The reading session id to open. Throws the ApiError for anything else. */
export async function openReadingSession(childId: number): Promise<number> {
  try {
    return (await startReadingSession(childId)).reading_session_id;
  } catch (error) {
    const open = error instanceof ApiError ? error.details.reading_session_id : undefined;
    if (error instanceof ApiError && error.code === 'session_in_progress' && typeof open === 'number') {
      return open;
    }
    throw error;
  }
}

/** The route of a reading session. */
export const readingSessionHref = (sessionId: number) => `/reading-session/${sessionId}` as const;
