// "Read it yourself", hands-free: after the one "Start reading" tap (which the browser needs
// before it opens the mic), no button is needed. Each sentence is listened to as soon as it is
// shown, the take stops by itself after the child's pause (audio.js), the reading is sent,
// the result is shown for a moment and the next sentence follows - the summary after the
// last. "Read again" (for the adult) is the only control during the story.
//
// Pure: the page feeds events in and carries out the effects that come back. An event that
// does not fit the current phase is ignored, so a timer that fires late (after "Read again",
// say) changes nothing.

// Page pacing, not assessment thresholds (like the cue and listening pauses in app.js).
export const HANDS_FREE = {
  resultMs: 3000, // how long a reading's result stays before moving on
  silenceMs: 15000, // no speech for this long after listening starts: prompt, listen afresh
};

export const START = { phase: "presenting" };

// Effects (in order): listen - open a new take; prompt - ask the child to read; restart - drop
// the take and listen afresh; send - stop the take and send it; wait - start the result timer;
// next - show the next sentence; finish - show the summary; retake - show the sentence again
// with what the last take queued, then listen; stop - give up on hands-free (error shown).
export function handsFree(state, event, { isLast = false } = {}) {
  const at = (phase, ...effects) => ({ state: { phase }, effects });
  switch (`${state.phase} ${event.type}`) {
    case "presenting presented":
      return at("listening", "listen");
    case "listening silence": // nothing heard yet: never send an empty take
      return at("listening", "prompt", "restart");
    case "listening take-ended":
      return at("sending", "send");
    case "sending sent":
      if (event.ok) return at("result", "wait");
      // Could not be analysed (a mumble, a cough): nothing was submitted, so listen again.
      if (event.retry) return at("listening", "prompt", "listen");
      return at("stopped", "stop");
    case "result result-shown":
      return isLast ? at("done", "finish") : at("presenting", "next");
    case "result read-again":
      return at("listening", "retake");
    default:
      return { state, effects: [] };
  }
}
