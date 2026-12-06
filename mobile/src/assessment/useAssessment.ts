// Connects the pure runner (runner.ts) to the API: makes each requested call once and feeds the
// reply back in.
import { useCallback, useEffect, useMemo, useReducer, useRef } from 'react';

import * as api from '../api/client';
import { initialState, type Reply, reducer, type Request, viewOf } from './runner';

function badReply() {
  return new api.ApiError(0, 'http_error', 'The reply is missing what the app needs.');
}

/** A step the runner can act on: it is the end, or it has an item to show. */
function usableStep(step: api.Step | null | undefined): api.Step {
  if (step?.kind === 'finished' || (step?.kind && step.item)) return step;
  throw badReply();
}

function usableResult(result: api.SessionResult | null): api.SessionResult {
  if (result?.status) return result;
  throw badReply();
}

/** Makes the call. Never throws: a call that does not go through is a reply too. */
export async function send(request: Request): Promise<Reply> {
  const { id } = request;
  try {
    switch (request.type) {
      case 'start':
        return { id, type: 'step', step: usableStep((await api.startSession(request.childId)).step) };
      case 'next':
        return { id, type: 'step', step: usableStep(await api.getNextItem(request.sessionId)) };
      case 'micCheck': {
        const { status, next } = await api.micCheck(request.sessionId);
        if (status === 'too_quiet') return { id, type: 'notHeard' };
        // Only "passed" with its next step gets past the mic check.
        if (status !== 'passed') throw badReply();
        return { id, type: 'stored', next: usableStep(next) };
      }
      case 'listen': {
        const { status, next } = await api.listen(request.sessionId, request.body);
        if (status === 'move_closer') return { id, type: 'notHeard' };
        return { id, type: 'stored', next: next ? usableStep(next) : undefined };
      }
      case 'tap':
        await api.submitTap(request.sessionId, request.body);
        return { id, type: 'stored' };
      case 'finish':
        return { id, type: 'result', result: usableResult(await api.finish(request.sessionId)) };
      case 'result':
        return { id, type: 'result', result: usableResult(await api.getResult(request.sessionId)) };
    }
  } catch (error) {
    // Reading an unexpected reply can throw too (a TypeError on an empty one, for example).
    const known = error instanceof api.ApiError ? error : badReply();
    return { id, type: 'failed', error: known };
  }
}

/** What the screens can do. Each is tied to the step it was made for. */
export type Actions = {
  /** Ask the server to listen now (it records on its own microphone). */
  micCheck: () => void;
  listen: () => void;
  tap: (chosen_option: string, response_time_ms?: number) => void;
  /** Moves on from a passed mic check or a stored spoken answer. */
  carryOn: () => void;
};

export function useAssessment(childId: number) {
  const [state, dispatch] = useReducer(reducer, childId, initialState);
  const { request, stepNo } = state;
  const sent = useRef(0);

  useEffect(() => {
    // The ref keeps a re-run of this effect from making the same call twice.
    if (!request || sent.current === request.id) return;
    sent.current = request.id;
    send(request).then(dispatch);
  }, [request]);

  const actions = useMemo<Actions>(
    () => ({
      micCheck: () => dispatch({ type: 'micCheck', stepNo }),
      listen: () => dispatch({ type: 'listen', stepNo }),
      tap: (chosen_option, response_time_ms) =>
        dispatch({ type: 'tap', stepNo, chosen_option, response_time_ms }),
      carryOn: () => dispatch({ type: 'carryOn', stepNo }),
    }),
    [stepNo],
  );
  const retry = useCallback(() => dispatch({ type: 'retry' }), []);

  return {
    view: viewOf(state),
    stepNo,
    busy: request !== null,
    notHeard: state.notHeard,
    stored: state.stored !== null,
    actions,
    retry,
  };
}
