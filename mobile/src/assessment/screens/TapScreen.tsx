// Tapped items. 1E (letter ID) shows its four look-alike letters as a 2 x 2 grid of big letters.
// 1B and 1C are spoken items since backend config 1.12.0 (the speech screen); the number tiles
// below were for the old tapped 1B and are no longer served.
import { AppText } from '../../components';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, OptionTiles } from './parts';

// "How many sounds?" items come without options: offer numbers.
const NUMBERS = ['1', '2', '3', '4', '5'];

export function TapScreen({ step, busy, actions }: ItemScreenProps) {
  const { instruction, word } = promptOf(step);
  const letterId = step.item.task_code === '1E';
  return (
    <ItemFrame step={step} instruction={instruction}>
      {word ? (
        <Card>
          <AppText variant="word">{word}</AppText>
        </Card>
      ) : null}
      <OptionTiles
        options={step.item.options ?? NUMBERS}
        columns={letterId ? 2 : undefined}
        kind={letterId ? 'letter' : undefined}
        busy={busy}
        onPick={actions.tap}
      />
    </ItemFrame>
  );
}
