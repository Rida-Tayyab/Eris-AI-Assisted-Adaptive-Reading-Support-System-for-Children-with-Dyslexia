// Placeholder until FE-10.
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { OptionTiles } from './parts';

export function QuestionScreen({ step, busy, actions }: ItemScreenProps) {
  return (
    <ItemFrame step={step} instruction={promptOf(step).question}>
      <OptionTiles options={step.item.options ?? []} busy={busy} onPick={actions.tap} />
    </ItemFrame>
  );
}
