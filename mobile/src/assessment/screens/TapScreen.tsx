// Placeholder until FE-8.
import { AppText } from '../../components';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, OptionTiles } from './parts';

// "How many sounds?" items come without options: offer numbers.
const NUMBERS = ['1', '2', '3', '4', '5'];

export function TapScreen({ step, busy, actions }: ItemScreenProps) {
  const { instruction, word } = promptOf(step);
  return (
    <ItemFrame step={step} instruction={instruction}>
      {word ? (
        <Card>
          <AppText variant="word">{word}</AppText>
        </Card>
      ) : null}
      <OptionTiles options={step.item.options ?? NUMBERS} busy={busy} onPick={actions.tap} />
    </ItemFrame>
  );
}
