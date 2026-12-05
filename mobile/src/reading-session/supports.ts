// When the child sees a support. Pure; tested by __tests__/reading-supports.test.ts.
//
// The engine scores a support on the reading AFTER the one that chose it
// (eris_intervention/session_bridge.py: the next segment is where it looks for the same kind of
// slip again). So a support chosen after sentence N is held and shown with sentence N+1, never
// drawn on the sentence just read:
//   - a word cue (delivery "transient") goes on that word wherever it is in the next sentence.
//     syllable_highlight, morpheme_highlight and letter_anchoring also go on every other word in
//     the next sentence they apply to (SPREAD): every multi-syllable word, or every word with a
//     mirror-image letter (b, d, p, q). If none of those is in the next sentence, those cues go on
//     the words that hold the same sound (the `expected` phone of what was heard, matched against
//     each word's phones from the passage route). If still no word gets the cue, it is not shown
//     (never as a word on its own before the sentence);
//   - a persistent support switches on from the next sentence and stays on.
// A support chosen after the last sentence has nothing to be shown with: the engine closes it
// when the session closes.
import type { PassageSentence, PassageToken, TriggeredIntervention } from '../api/client';
import { hasConfusableLetter, isMultiSyllable } from './display';

/** A support waiting for the next sentence, with the sound it was chosen for (if any). */
export type Support = TriggeredIntervention & { sound: string | null };

/** Supports waiting for the next sentence, and those switched on. */
export type Flow = { queue: Support[]; persistent: Support[] };

/** word_index -> the cue drawn on that word. */
export type OnWord = Record<number, Support>;

// Word cues spread over the whole next sentence, and the words each applies to.
const SPREAD: Record<string, (word: string) => boolean> = {
  syllable_highlight: isMultiSyllable,
  morpheme_highlight: isMultiSyllable,
  letter_anchoring: hasConfusableLetter,
};

export const spreadsOverSentence = (item: Support) =>
  item.delivery !== 'persistent' && item.intervention_id in SPREAD;

export const emptyFlow = (): Flow => ({ queue: [], persistent: [] });

/** Words without phones (no eSpeak NG on the server) never match a sound. */
export function hasSound(token: PassageToken, sound: string): boolean {
  return Array.isArray(token.phones) && token.phones.includes(sound);
}

/** Words match whatever their case or surrounding punctuation ("RAN" is "ran"). */
export function sameWord(a: string | null | undefined, b: string | null | undefined): boolean {
  const norm = (text: string | null | undefined) =>
    (text ?? '').toLowerCase().replace(/[^\p{L}\p{N}']/gu, '');
  return norm(a) !== '' && norm(a) === norm(b);
}

/** `unplaced`: the word cues no word of the sentence takes; they are not shown. */
export type Delivered = { flow: Flow; onWord: OnWord; unplaced: Support[] };

/**
 * A sentence is about to be shown: its supports are what was queued, and the queue is used up.
 * A word gets one cue: a cue on its own word wins over one spread onto it, and of two spread onto
 * it, the first queued wins.
 */
export function deliver(flow: Flow, sentence: PassageSentence): Delivered {
  const onOwnWord: OnWord = {};
  const spread: OnWord = {};
  const unplaced: Support[] = [];
  const persistent = [...flow.persistent];
  const words = sentence.tokens.filter((token) => token.word_index !== null);
  for (const item of flow.queue) {
    if (item.delivery === 'persistent') {
      if (!persistent.some((on) => on.intervention_id === item.intervention_id)) {
        persistent.push(item);
      }
      continue;
    }
    const applies = spreadsOverSentence(item) ? SPREAD[item.intervention_id] : () => false;
    const own = words.filter((token) => sameWord(token.text, item.word));
    let others = words.filter((token) => !own.includes(token) && applies(token.text));
    if (!own.length && !others.length && spreadsOverSentence(item) && item.sound) {
      const { sound } = item;
      others = words.filter((token) => hasSound(token, sound));
    }
    if (!own.length && !others.length) {
      unplaced.push(item);
      continue;
    }
    own.forEach((token) => {
      onOwnWord[token.word_index as number] = item;
    });
    others.forEach((token) => {
      const index = token.word_index as number;
      if (!(index in spread)) spread[index] = item;
    });
  }
  return { flow: { queue: [], persistent }, onWord: { ...spread, ...onOwnWord }, unplaced };
}

/** A heard slip, as the backend's candidate_errors report it. */
export type HeardSlip = {
  type?: unknown;
  word?: unknown;
  heard?: unknown;
  expected?: unknown;
};

const slipWord = (slip: HeardSlip) => slip.word ?? slip.heard;

/**
 * A sentence's reading came back: its supports are queued for the next sentence (replacing the
 * queue, so a replayed result does not add twice). Each keeps the sound it was chosen for (the
 * `expected` phone of the matching slip), so deliver() can find the words that hold it.
 */
export function afterReading(
  flow: Flow,
  slips: HeardSlip[],
  interventions: TriggeredIntervention[],
): Flow {
  const used = new Set<number>();
  const queue = interventions.map((item) => {
    const n = slips.findIndex(
      (slip, i) => !used.has(i) && slip.type === item.error_type && slipWord(slip) === item.word,
    );
    if (n >= 0) used.add(n);
    const expected = n >= 0 ? slips[n].expected : null;
    return { ...item, sound: typeof expected === 'string' && expected ? expected : null };
  });
  return { ...flow, queue };
}

/** Is this persistent support switched on? */
export const isOn = (flow: Flow, id: string) =>
  flow.persistent.some((item) => item.intervention_id === id);
