// Placeholder until FE-9. The story itself is never read aloud: the child reads it.
import { AppText } from '../../components';
import { strings } from '../../strings';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, StartListening } from './parts';

export function PassageScreen({ step, busy, actions }: ItemScreenProps) {
  const { title, text } = promptOf(step);
  return (
    <ItemFrame step={step} instruction={strings.assessment.readStory}>
      <Card>
        <AppText variant="title" center>
          {title}
        </AppText>
        <AppText variant="choiceWord">{text}</AppText>
      </Card>
      <StartListening busy={busy} onStart={() => actions.listen('')} />
    </ItemFrame>
  );
}
