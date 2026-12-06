// Small pieces shared by the item screens.
import { type ReactNode } from 'react';
import { View } from 'react-native';

import { BigButton, ChoiceTile, ListeningIndicator } from '../../components';
import { strings } from '../../strings';
import { useTheme } from '../../theme';

/** A clay card for the words the child reads. */
export function Card({ children }: { children: ReactNode }) {
  const { colors, shadows, radius, edgeWidth } = useTheme();
  return (
    <View
      style={{
        width: '100%',
        maxWidth: 640,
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

/** Stand-in for recording (FE-6, FE-7, FE-9): a start button, then "I'm listening". */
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
