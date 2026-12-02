// Connects the pure runner (runner.ts) to the API: makes each requested call once and feeds the
// reply back in.
import { useCallback, useEffect, useMemo, useReducer, useRef } from 'react';

import * as api from '../api/client';
import { initialState, type Reply, reducer, type Request, viewOf } from './runner';

/** Makes the call. Never throws: a call that does not go through is a reply too. */
export async function send(request: Request): Promise<Reply> {
  const { id } = request;
  try {
    switch (request.type) {
      case 'start':
        return { id, type: 'step', step: (await api.startSession(request.childId)).step };
      case 'next':
        return { id, type: 'step', step: await api.getNextItem(request.sessionId) };
      case 'micCheck': {
        const { heard } = await api.micCheck(request.sessionId, request.body);
        return { id, type: heard ? 'stored' : 'notHeard' };
      }
      case 'listen': {
        const { status } = await api.listen(request.sessionId, request.body);
        return { id, type: status === 'move_closer' ? 'notHeard' : 'stored' };
      }
      case 'tap':
        await api.submitTap(request.sessionId, request.body);
        return { id, type: 'stored' };
      case 'finish':
        return { id, type: 'result', result: await api.finish(request.sessionId) };
      case 'result':
        return { id, type: 'result', result: await api.getResult(request.sessionId) };
    }
  } catch (error) {
    // client.ts throws nothing but ApiError.
    return { id, type: 'failed', error: error as api.ApiError };
  }
}

/** What the screens can do. Each is tied to the step it was made for. */
export type Actions = {
  micCheck: (wav_base64: string) => void;
  listen: (wav_base64: string, response_time_ms?: number) => void;
  tap: (chosen_option: string, response_time_ms?: number) => void;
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
      micCheck: (wav_base64) => dispatch({ type: 'micCheck', stepNo, wav_base64 }),
      listen: (wav_base64, response_time_ms) =>
        dispatch({ type: 'listen', stepNo, wav_base64, response_time_ms }),
      tap: (chosen_option, response_time_ms) =>
        dispatch({ type: 'tap', stepNo, chosen_option, response_time_ms }),
    }),
    [stepNo],
  );
  const retry = useCallback(() => dispatch({ type: 'retry' }), []);

  return {
    view: viewOf(state),
    stepNo,
    busy: request !== null,
    notHeard: state.notHeard,
    actions,
    retry,
  };
}
