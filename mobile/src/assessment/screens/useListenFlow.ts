// What a spoken item and the passage have in common: the server listens on its own microphone, the
// child presses nothing, and what is shown never depends on what the child said. This hook holds
// the timing; each screen draws its own words.
import { useEffect, useState } from 'react';

import { readAloud, whenQuiet } from '../../speech';
import type { Actions } from '../useAssessment';

/** The shortest time "move closer" stays up by itself, even if it cannot be read aloud. */
export const POPUP_MIN_MS = 2500;
/** How long the kind words ("Great!", "Well done!") stay up before the next item. */
export const GREAT_PAUSE_MS = 1200;

type Flow = {
  busy: boolean;
  /** Goes up each time nothing was heard. */
  notHeard: number;
  stored: boolean;
  actions: Actions;
  /** How long the microphone can stay open (ms). A call still open after that is being scored. */
  micOpenMs: number;
  /** The kind words shown and read aloud once the answer is stored. */
  done: string;
};

export function useListenFlow({ busy, notHeard, stored, actions, micOpenMs, done }: Flow) {
  const listening = busy && !stored;
  // The "nothing heard" reply whose popup has been closed.
  const [closed, setClosed] = useState(0);
  const askCloser = notHeard > closed;
  // The attempt (counted by notHeard) whose microphone time has run out. The server sends nothing
  // in between, and "thinking" must not show while the child may still be talking.
  const [overdue, setOverdue] = useState<number | null>(null);
  const thinking = (listening && overdue === notHeard) || (stored && busy);

  // The popup closes itself once its message has been read; "OK" closes it sooner.
  useEffect(() => {
    if (!askCloser) return;
    let cancel = () => {};
    const timer = setTimeout(() => {
      cancel = whenQuiet(() => setClosed(notHeard));
    }, POPUP_MIN_MS);
    return () => {
      clearTimeout(timer);
      cancel();
    };
  }, [askCloser, notHeard]);

  // Either way, listening starts again by itself. By now the popup has stopped talking.
  useEffect(() => {
    if (closed > 0) actions.listen();
  }, [closed, actions]);

  useEffect(() => {
    if (!listening) return;
    const timer = setTimeout(() => setOverdue(notHeard), micOpenMs);
    return () => clearTimeout(timer);
  }, [listening, notHeard, micOpenMs]);

  useEffect(() => {
    if (!stored) return;
    const stop = readAloud(done);
    const timer = setTimeout(actions.carryOn, GREAT_PAUSE_MS);
    return () => {
      clearTimeout(timer);
      stop();
    };
  }, [stored, actions, done]);

  return { listening, thinking, askCloser, closePopup: () => setClosed(notHeard) };
}
