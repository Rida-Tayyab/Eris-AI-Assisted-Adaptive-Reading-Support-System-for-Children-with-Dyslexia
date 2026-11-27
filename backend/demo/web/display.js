// SCRUM-147: how the page draws things. Pure functions, tested by session.test.mjs.

// A visual device for "Highlight syllables" / "Highlight word parts", NOT syllable
// detection: split between vowel groups, leaving one consonant to start the next part;
// a word with one vowel group is split into its opening consonants and the rest (m·at).
// It only shows that the intervention is doing something to the word.
export function splitForDisplay(word) {
  const groups = [...word.matchAll(/[aeiouy]+/gi)];
  if (groups.length === 0) return [word];
  if (groups.length === 1) {
    const start = groups[0].index;
    return start === 0 ? [word] : [word.slice(0, start), word.slice(start)];
  }
  const parts = [];
  let from = 0;
  for (let g = 1; g < groups.length; g += 1) {
    const prevEnd = groups[g - 1].index + groups[g - 1][0].length;
    const nextStart = groups[g].index;
    const cut = nextStart - prevEnd >= 1 ? nextStart - 1 : nextStart;
    parts.push(word.slice(from, cut));
    from = cut;
  }
  parts.push(word.slice(from));
  return parts.filter((p) => p.length > 0);
}

// Letters "Mark easily confused letters" marks: mirror-image pairs.
const CONFUSABLE = new Set(["b", "d", "p", "q"]);

export function confusableIndexes(word) {
  return [...word].flatMap((ch, i) => (CONFUSABLE.has(ch.toLowerCase()) ? [i] : []));
}

// "Show shorter chunks of text": the sentence's tokens in groups of at most `size` words.
export function chunkTokens(tokens, size = 3) {
  const chunks = [[]];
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

// Plain words for the error types, for the reading screen (the API's names stay visible
// under them).
export const ERROR_NAMES = {
  phonological_substitution: "a sound swap",
  phonological_omission: "a dropped sound",
  visual_reversal: "a letter flip",
  whole_word_guessing: "a guessed word",
  hesitation: "a pause",
  repetition: "a repeated word",
  omission: "a skipped word",
};

export function errorWord(error) {
  return error.word ?? error.heard;
}

export function errorIndex(error) {
  return error.word_index ?? error.after_word_index;
}
