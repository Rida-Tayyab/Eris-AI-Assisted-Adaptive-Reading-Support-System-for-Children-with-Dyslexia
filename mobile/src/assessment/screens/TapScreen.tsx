// Tapped items. 1E (letter ID) shows its four look-alike letters as a 2 x 2 grid of big letters.
// 1B and 1C are said aloud in the assessment plan; until the backend serves them as spoken items
// they are tapped here, as the backend sends them (a number for 1B, the letters for 1C).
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
