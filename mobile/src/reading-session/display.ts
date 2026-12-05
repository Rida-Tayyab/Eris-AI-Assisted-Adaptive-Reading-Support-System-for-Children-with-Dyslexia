// How a support changes the way a word or a sentence is drawn. Pure; display devices only, not a
// judgement of the reading.
import type { PassageToken } from '../api/client';

/**
 * A visual device for "Highlight syllables" and "Highlight word parts", NOT syllable detection:
 * split between vowel groups, leaving one consonant to start the next part; a word with one vowel
 * group is split into its opening consonants and the rest (m·at).
 */
export function splitForDisplay(word: string): string[] {
  const groups = [...word.matchAll(/[aeiouy]+/gi)];
  if (groups.length === 0) return [word];
  if (groups.length === 1) {
    const start = groups[0].index ?? 0;
    return start === 0 ? [word] : [word.slice(0, start), word.slice(start)];
  }
  const parts: string[] = [];
  let from = 0;
  for (let g = 1; g < groups.length; g += 1) {
    const prevEnd = (groups[g - 1].index ?? 0) + groups[g - 1][0].length;
    const nextStart = groups[g].index ?? 0;
    const cut = nextStart - prevEnd >= 1 ? nextStart - 1 : nextStart;
    parts.push(word.slice(from, cut));
    from = cut;
  }
  parts.push(word.slice(from));
  return parts.filter((part) => part.length > 0);
}

/**
 * Whether a word gets "Highlight syllables" or "Highlight word parts" when that support is spread
 * over a sentence. Also a display device: it counts vowel groups, less one for a silent ending
 * (time, played, makes - but not little, wanted, boxes), and says yes for two or more.
 */
export function isMultiSyllable(word: string | null | undefined): boolean {
  const w = (word ?? '').toLowerCase().replace(/[^a-z]/g, '');
  let groups = (w.match(/[aeiouy]+/g) ?? []).length;
  const silentEnding =
    (/[^aeiouy]e$/.test(w) && !/[^aeiouy]le$/.test(w)) ||
    /[^aeioutd]ed$/.test(w) ||
    /[^aeiouysxzhcg]es$/.test(w);
  if (groups > 1 && silentEnding) groups -= 1;
  return groups > 1;
}

// Mirror-image letters: the same pairs as VISUAL_REVERSAL_LETTER_PAIRS in eris/classifier.py.
const CONFUSABLE = new Set(['b', 'd', 'p', 'q']);

export function confusableIndexes(word: string): number[] {
  return [...word].flatMap((ch, i) => (CONFUSABLE.has(ch.toLowerCase()) ? [i] : []));
}

export function hasConfusableLetter(word: string | null | undefined): boolean {
  return confusableIndexes(word ?? '').length > 0;
}

/** A piece of a sentence as drawn: a word (with its token), or the text between words. */
export type Piece = { text: string; token: PassageToken | null };

/**
 * Tokens -> the groups the screen wraps as units: a word with the punctuation next to it ("cat."
 * or "“Yes"), split wherever there is white space. Nothing is lost: the pieces rebuild the
 * sentence once the white space between groups is put back.
 */
export function wordGroups(tokens: PassageToken[]): Piece[][] {
  const groups: Piece[][] = [];
  let group: Piece[] = [];
  const close = () => {
    if (group.length) groups.push(group);
    group = [];
  };
  for (const token of tokens) {
    if (token.word_index !== null) {
      group.push({ text: token.text, token });
      continue;
    }
    for (const part of token.text.split(/(\s+)/)) {
      if (/^\s+$/.test(part)) close();
      else if (part) group.push({ text: part, token: null });
    }
  }
  close();
  return groups;
}

/** "Show shorter chunks of text": the sentence's tokens in groups of at most `size` words. */
export function chunkTokens(tokens: PassageToken[], size = 3): PassageToken[][] {
  const chunks: PassageToken[][] = [[]];
  let words = 0;
  for (const token of tokens) {
    if (token.word_index !== null && words === size) {
      chunks.push([]);
      words = 0;
    }
    if (token.word_index !== null) words += 1;
    chunks[chunks.length - 1].push(token);
  }
  return chunks;
}
