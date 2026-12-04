// Connects the pure runner (runner.ts) to the world: makes each requested call once, runs the
// microphone while the runner wants it on, keeps the screen's timers, and tells the runner when
// the app itself is speaking (the microphone is off meanwhile).
import { useCallback, useEffect, useReducer, useRef, useState } from 'react';

import * as api from '../api/client';
import { MAX_RECORDING_S } from '../api/limits';
import { createWordFollower, isSpeech } from '../audio/levels';
import { type Recording, startRecording } from '../audio/recorder';
import { isReadingAloud, onReadingAloud, readAloud } from '../speech';
import { strings } from '../strings';
import { PACING } from './pacing';
import {
  initialState,
  isRecording,
  reducer,
  type Reply,
  type Request,
  viewOf,
} from './runner';
import { isOn } from './supports';

/** A reading the speech models could not use. Nothing was stored, so it is read again. */
const NOT_HEARD = new Set(['recording_too_long', 'not_wav', 'analysis_failed']);

function badReply() {
  return new api.ApiError(0, 'http_error', 'The reply is missing what the app needs.');
}

/** Makes the call. Never throws: a call that does not go through is a reply too. */
export async function send(request: Request): Promise<Reply> {
  const { id } = request;
  try {
    switch (request.type) {
      case 'passage': {
        const passage = await api.getReadingPassage(request.sessionId);
        if (!Array.isArray(passage?.sentences)) throw badReply();
        return { id, type: 'passage', passage };
      }
      case 'listen': {
        const result = await api.listenSegment(request.sessionId, request.body);
        if (!Array.isArray(result?.interventions)) throw badReply();
        return { id, type: 'read', result };
      }
      case 'close':
        return { id, type: 'closed', closed: await api.closeReadingSession(request.sessionId) };
    }
  } catch (error) {
    const known = error instanceof api.ApiError ? error : badReply();
    if (request.type === 'listen' && NOT_HEARD.has(known.code)) return { id, type: 'notHeard' };
    return { id, type: 'failed', error: known };
  }
}

export function useReadingSession(sessionId: number) {
  const [state, dispatch] = useReducer(reducer, sessionId, initialState);
  const view = viewOf(state);
  const { request, stepNo, takeNo, phase, index } = state;
  const sent = useRef(0);

  // The calls.
  useEffect(() => {
    // The ref keeps a re-run of this effect from making the same call twice.
    if (!request || sent.current === request.id) return;
    sent.current = request.id;
    send(request).then(dispatch);
  }, [request]);

  // The app's own voice: the microphone is off while it speaks.
  useEffect(() => onReadingAloud((speaking) => dispatch({ type: 'speaking', speaking })), []);

  // The first sentence appears: the instruction is read once. A sound cue on a word is never
  // played by itself: only when the child taps that word's speaker.
  const sentenceStep = phase === 'listening' ? stepNo : null;
  const spokenFor = useRef<number | null>(null);
  useEffect(() => {
    if (sentenceStep === null || spokenFor.current === sentenceStep) return;
    spokenFor.current = sentenceStep;
    if (index === 0) readAloud(strings.reading.instruction);
  }, [sentenceStep, index]);

  // The kind words after a reading, then on.
  useEffect(() => {
    if (phase !== 'after') return;
    const timer = setTimeout(() => dispatch({ type: 'afterShown', stepNo }), PACING.afterReadingMs);
    return () => clearTimeout(timer);
  }, [phase, stepNo]);

  // The microphone: one take while the runner wants it on.
  const recording = isRecording(state);
  const follow = isOn(state.flow, 'moving_word_highlight');
  const wordCount =
    state.passage?.sentences[index]?.tokens.filter((token) => token.word_index !== null).length ?? 0;
  const [following, setFollowing] = useState<number | null>(null);
  useEffect(() => {
    // If the app has just started speaking, the take starts once it has finished.
    if (!recording || isReadingAloud()) return;
    let live = true;
    let take: Recording | null = null;
    let spoke = false;
    const follower = follow ? createWordFollower(wordCount) : null;
    const timers: ReturnType<typeof setTimeout>[] = [];
    const end = async () => {
      if (!live || !take) return;
      const wav_base64 = await take.stop();
      dispatch({ type: 'took', takeNo, wav_base64 });
    };
    timers.push(
      setTimeout(() => live && !spoke && dispatch({ type: 'silence', takeNo }), PACING.silenceMs),
      // The backend takes at most MAX_RECORDING_S: a longer take is sent as far as it got.
      setTimeout(() => void end(), MAX_RECORDING_S * 1000 - 500),
    );
    startRecording({
      onLevel: (level, atMs) => {
        if (!live) return;
        if (!spoke && isSpeech(level)) {
          spoke = true;
          dispatch({ type: 'spoke', takeNo });
        }
        if (follower) setFollowing(follower(level, atMs));
      },
      onAutoStop: () => void end(),
    }).then(
      (started) => {
        if (live) take = started;
        else started.cancel();
      },
      () => live && dispatch({ type: 'micFailed', takeNo }),
    );
    return () => {
      live = false;
      timers.forEach(clearTimeout);
      take?.cancel();
      setFollowing(null);
    };
  }, [recording, takeNo, follow, wordCount]);

  const retry = useCallback(() => dispatch({ type: 'retry' }), []);
  const closePopup = useCallback(() => dispatch({ type: 'popupClosed' }), []);

  return {
    view,
    following: follow ? following : null,
    retry,
    closePopup,
  };
}
