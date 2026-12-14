// A tapped item: the options the backend sent, as big tiles, and the tapped one is sent back.
// No Stage 1 item is tapped since backend config 1.12.0 (1B and 1C are spoken, 1E is removed);
// Stage 5 questions have their own screen. This stays for any other item served as tap or choice.
import { AppText } from '../../components';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, OptionTiles } from './parts';

export function TapScreen({ step, busy, actions }: ItemScreenProps) {
  const { instruction, word } = promptOf(step);
  return (
    <ItemFrame step={step} instruction={instruction}>
      {word ? (
        <Card>
          <AppText variant="word">{word}</AppText>
        </Card>
      ) : null}
      <OptionTiles options={step.item.options ?? []} busy={busy} onPick={actions.tap} />
    </ItemFrame>
  );
}
