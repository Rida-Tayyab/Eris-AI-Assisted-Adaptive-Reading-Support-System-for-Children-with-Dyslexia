// Small pieces shared by the item screens.
import { type ReactNode } from 'react';
import { View } from 'react-native';

import { AppText, BigButton, ChoiceTile, ListeningIndicator } from '../../components';
import { strings } from '../../strings';
import { useTheme } from '../../theme';

/** A clay card for the words the child reads. */
export function Card({ children, maxWidth = 640 }: { children: ReactNode; maxWidth?: number }) {
  const { colors, shadows, radius, edgeWidth } = useTheme();
  return (
    <View
      style={{
        width: '100%',
        maxWidth,
        alignItems: 'center',
        gap: 16,
        padding: 24,
        borderRadius: radius.popup,
        backgroundColor: colors.surface,
        borderWidth: edgeWidth,
        borderColor: colors.edge,
        boxShadow: shadows.large,
      }}
    >
      {children}
    </View>
  );
}

/** A start button, then "I'm listening". */
export function StartListening({ busy, onStart }: { busy: boolean; onStart: () => void }) {
  return busy ? <ListeningIndicator /> : <BigButton label={strings.assessment.start} onPress={onStart} />;
}

/** The backend sends plain strings (letters) or {id, text} (comprehension answers). */
type Option = string | { id: string; text: string };

type TilesProps = {
  options: unknown[];
  /** Tiles per row (a 2 x 2 grid for four): without it, as many as fit. */
  columns?: number;
  /** For every tile; without it, short options are letters and longer ones words. */
  kind?: 'letter' | 'word';
  busy: boolean;
  onPick: (id: string) => void;
};

const GAP = 16;

export function OptionTiles({ options, columns, kind, busy, onPick }: TilesProps) {
  const { touchTarget } = useTheme();
  return (
    <View
      style={{
        flexDirection: 'row',
        flexWrap: 'wrap',
        justifyContent: 'center',
        gap: GAP,
        maxWidth: columns ? columns * touchTarget.tile + (columns - 1) * GAP : undefined,
      }}
    >
      {(options as Option[]).map((option) => {
        const { id, text } = typeof option === 'string' ? { id: option, text: option } : option;
        return (
          <ChoiceTile
            key={id}
            label={text}
            kind={kind ?? (text.length <= 2 ? 'letter' : 'word')}
            disabled={busy}
            onPress={() => onPick(id)}
          />
        );
      })}
    </View>
  );
}

/**
 * The sounds of a word, one clay tile each (1A), written as sounds (/m/ /a/ /n/): shown, not
 * tapped. The child looks at them and says the whole word, so they are plain tiles, not answer
 * choices.
 */
export function LetterTiles({ sounds }: { sounds: string[] }) {
  const { colors, shadows, radius, edgeWidth, touchTarget } = useTheme();
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: GAP }}>
      {sounds.map((sound, i) => (
        <View
          // A word can repeat a sound ("mom"), so the place is part of the key.
          key={`${i}-${sound}`}
          testID="letter-tile"
          style={{
            minWidth: touchTarget.tile,
            height: touchTarget.tile,
            paddingHorizontal: 12,
            alignItems: 'center',
            justifyContent: 'center',
            borderRadius: radius.tile,
            backgroundColor: colors.surface,
            borderWidth: edgeWidth,
            borderColor: colors.edge,
            boxShadow: shadows.raised,
          }}
        >
          <AppText variant="letter">{`/${sound}/`}</AppText>
        </View>
      ))}
    </View>
  );
}
