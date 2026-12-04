// A story sentence drawn with its supports. Nothing here marks a word as read well or not: a cue
// is help for the coming reading, and the highlight only follows the reader.
import { Pressable, View } from 'react-native';

import type { PassageSentence, PassageToken } from '../../api/client';
import { AppText } from '../../components';
import { SpeakerIcon } from '../../components/icons';
import { readAloud } from '../../speech';
import { strings } from '../../strings';
import { useTheme } from '../../theme';
import { readingLayout, tracking } from '../../theme/tokens';
import { chunkTokens, confusableIndexes, type Piece, splitForDisplay, wordGroups } from '../display';
import { AUDIO_RATE, isAudioCue } from '../pacing';
import { isOn, type OnWord, type Support } from '../supports';

type Look = { size: number; letterSpacing: number };

/** The size and letter spacing the switched-on supports ask for. */
export function useSentenceLook(persistent: Support[]): Look & { wordGap: number } {
  const { textStyles, letterSpacing } = useTheme();
  const flow = { queue: [], persistent };
  const base = textStyles.story.size;
  const size = isOn(flow, 'font_size_increase') ? base * readingLayout.largerText : base;
  const wide = isOn(flow, 'spacing');
  return {
    size,
    letterSpacing: wide ? size * tracking.wide : letterSpacing(size),
    wordGap: wide ? readingLayout.wideWordGap : readingLayout.wordGap,
  };
}

/** One word, drawn with the cue it carries (if any). */
export function CueWord({
  text,
  cue,
  look,
  highlighted = false,
}: {
  text: string;
  cue?: Support;
  look: Look;
  highlighted?: boolean;
}) {
  const { colors, radius, touchTarget, edgeWidth } = useTheme();
  const id = cue?.intervention_id;
  const style = { fontSize: look.size, letterSpacing: look.letterSpacing };
  const plain = (part: string, key?: number, extra = {}) => (
    <AppText key={key} variant="story" style={[style, extra]}>
      {part}
    </AppText>
  );

  let body;
  if (id === 'syllable_highlight' || id === 'morpheme_highlight') {
    // Parts in turn plain and deeper blue, kept apart by a dot (syllables) or a gap and an
    // underline (word parts), so the split never rests on colour alone.
    const parts = splitForDisplay(text);
    body = parts.flatMap((part, i) => {
      const odd = i % 2 === 1;
      const drawn = plain(part, i * 2, {
        color: odd ? colors.accentDeep : colors.text,
        textDecorationLine: id === 'morpheme_highlight' && odd ? ('underline' as const) : ('none' as const),
        marginLeft: id === 'morpheme_highlight' && i > 0 ? look.size * 0.15 : 0,
      });
      return i > 0 && id === 'syllable_highlight'
        ? [plain('·', i * 2 - 1, { color: colors.textMuted }), drawn]
        : [drawn];
    });
  } else if (id === 'letter_anchoring') {
    // Mirror-image letters (b, d, p, q): deeper blue and underlined.
    const marked = new Set(confusableIndexes(text));
    body = [...text].map((ch, i) =>
      plain(ch, i, marked.has(i) ? { color: colors.accentDeep, textDecorationLine: 'underline' as const } : {}),
    );
  } else {
    body = [plain(text, 0)];
  }

  const highlight = highlighted
    ? {
        backgroundColor: colors.accentSoft,
        borderBottomWidth: readingLayout.highlightBar,
        borderBottomColor: colors.accentDeep,
      }
    : { paddingBottom: readingLayout.highlightBar }; // same height either way
  const word = (
    <View
      testID={highlighted ? 'word-highlighted' : undefined}
      style={[{ flexDirection: 'row', borderRadius: radius.tile / 2, paddingHorizontal: 2 }, highlight]}
    >
      {body}
    </View>
  );

  if (!id || !isAudioCue(id)) return word;
  // A sound cue: the word is heard only when tapped (never played by itself), slowed for its sound.
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={strings.reading.hearWord(text)}
      onPress={() => readAloud(text, undefined, { rate: AUDIO_RATE[id] })}
      style={{
        minHeight: touchTarget.button,
        flexDirection: 'row',
        alignItems: 'center',
        gap: 6,
        paddingHorizontal: 10,
        borderRadius: radius.tile,
        backgroundColor: colors.accentSoft,
        borderWidth: edgeWidth,
        borderColor: colors.edge,
      }}
    >
      {word}
      <SpeakerIcon size={22} color={colors.accentDeep} />
    </Pressable>
  );
}

type Props = {
  sentence: PassageSentence;
  onWord: OnWord;
  persistent: Support[];
  /** The word being read (0-based among the words), or null. */
  highlight: number | null;
};

export function SentenceText({ sentence, onWord, persistent, highlight }: Props) {
  const look = useSentenceLook(persistent);
  const words = sentence.tokens.filter((token) => token.word_index !== null);
  const position = (token: PassageToken) => words.indexOf(token);
  const lines = isOn({ queue: [], persistent }, 'sentence_shortening')
    ? chunkTokens(sentence.tokens)
    : [sentence.tokens];

  const drawPiece = (piece: Piece, key: number) =>
    piece.token ? (
      <CueWord
        key={key}
        text={piece.text}
        cue={onWord[piece.token.word_index as number]}
        look={look}
        highlighted={highlight !== null && position(piece.token) === highlight}
      />
    ) : (
      <AppText key={key} variant="story" style={{ fontSize: look.size, letterSpacing: look.letterSpacing }}>
        {piece.text}
      </AppText>
    );

  return (
    <View
      accessible
      accessibilityLabel={sentence.text}
      testID="sentence"
      style={{ width: '100%', gap: readingLayout.lineGap }}
    >
      {lines.map((tokens, line) => (
        <View
          key={line}
          testID="sentence-line"
          style={{
            flexDirection: 'row',
            flexWrap: 'wrap',
            justifyContent: 'center',
            alignItems: 'center',
            columnGap: look.wordGap,
            rowGap: readingLayout.lineGap,
          }}
        >
          {wordGroups(tokens).map((group, g) => (
            <View key={g} style={{ flexDirection: 'row', alignItems: 'center' }}>
              {group.map(drawPiece)}
            </View>
          ))}
        </View>
      ))}
    </View>
  );
}
