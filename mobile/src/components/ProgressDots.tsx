import { View } from 'react-native';

import { strings } from '../strings';
import { useTheme } from '../theme';
import { AccentFill } from './AccentFill';
import { AppText } from './AppText';

/** The `progress` object the backend sends with every step. */
export type Progress = {
  stage: number;
  item_number: number;
  items_in_stage: number;
};

const DOT = 12;
const CURRENT_WIDTH = 22;

/**
 * Where the child is: "Part 2" and one dot per item in this part. Finished items are solid blue,
 * the current one is a longer gradient pill, the rest are pressed-in. No scores or percentages.
 * `item_number` is 0 before the first item (the practice round), so no dot is current then.
 * `kind="story"`: the dots are a story's sentences ("Story", "Sentence 3 of 9"), not questions.
 */
export function ProgressDots({
  progress,
  kind = 'assessment',
}: {
  progress: Progress;
  kind?: 'assessment' | 'story';
}) {
  const { colors, shadows, edgeWidth } = useTheme();
  const { stage, item_number: current, items_in_stage: total } = progress;
  // Before the first item there is no question number to announce.
  const started = current > 0;
  const story = kind === 'story';
  const part = story ? strings.progress.story : strings.progress.part(stage);
  const itemOf = story ? strings.progress.sentenceOf : strings.progress.itemOf;

  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={started ? `${part}. ${itemOf(current, total)}` : part}
      accessibilityValue={started ? { min: 0, max: total, now: current } : undefined}
      style={{ alignItems: 'center', gap: 8 }}
    >
      <AppText variant="label" muted>
        {part}
      </AppText>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: 10 }}>
        {Array.from({ length: total }, (_, index) => {
          const number = index + 1;
          const isCurrent = number === current;
          const isDone = number < current;
          return (
            <View
              key={number}
              testID={isCurrent ? 'dot-current' : isDone ? 'dot-done' : 'dot-todo'}
              style={{
                width: isCurrent ? CURRENT_WIDTH : DOT,
                height: DOT,
                borderRadius: DOT / 2,
                backgroundColor: isCurrent || isDone ? colors.accent : colors.sunken,
                borderWidth: edgeWidth ? 1.5 : 0,
                borderColor: colors.edge,
                boxShadow: isCurrent ? shadows.small : isDone ? undefined : shadows.sunken,
              }}
            >
              {isCurrent ? <AccentFill radius={DOT / 2} /> : null}
            </View>
          );
        })}
      </View>
    </View>
  );
}
