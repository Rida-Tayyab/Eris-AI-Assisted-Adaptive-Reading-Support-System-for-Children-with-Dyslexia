// A question about the story: read aloud (with "Hear it again"), big answer tiles, one tap answers.
// The story is not shown again: the child answers from what they read.
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { OptionTiles } from './parts';

export function QuestionScreen({ step, busy, actions }: ItemScreenProps) {
  return (
    <ItemFrame step={step} instruction={promptOf(step).question}>
      <OptionTiles options={step.item.options ?? []} busy={busy} onPick={actions.tap} />
    </ItemFrame>
  );
}
