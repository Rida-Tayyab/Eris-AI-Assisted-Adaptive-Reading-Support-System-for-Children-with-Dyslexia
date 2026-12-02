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

// Whether a word gets "Highlight syllables" / "Highlight word parts" when that support is
// spread over a reading (supports.js). Also a display device, not syllable detection: it
// counts vowel groups, less one for a silent ending (time, played, makes - but not little,
// wanted, boxes), and says yes for two or more. Known approximation (no syllable library in
// the repo yet) - listed under limitations in the FYP report.
export function isMultiSyllable(word) {
  const w = (word ?? "").toLowerCase().replace(/[^a-z]/g, "");
  let groups = (w.match(/[aeiouy]+/g) ?? []).length;
  const silentEnding = (/[^aeiouy]e$/.test(w) && !/[^aeiouy]le$/.test(w))
    || /[^aeioutd]ed$/.test(w)
    || /[^aeiouysxzhcg]es$/.test(w);
  if (groups > 1 && silentEnding) groups -= 1;
  return groups > 1;
}

// Letters "Mark easily confused letters" marks: mirror-image pairs. The same letters as
// VISUAL_REVERSAL_LETTER_PAIRS in eris/classifier.py (backend/tests/test_demo_web_page.py
// checks that the two agree).
const CONFUSABLE = new Set(["b", "d", "p", "q"]);

export function confusableIndexes(word) {
  return [...word].flatMap((ch, i) => (CONFUSABLE.has(ch.toLowerCase()) ? [i] : []));
}

export function hasConfusableLetter(word) {
  return confusableIndexes(word ?? "").length > 0;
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
