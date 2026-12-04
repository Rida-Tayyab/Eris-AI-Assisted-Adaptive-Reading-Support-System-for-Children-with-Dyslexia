// Placeholder until FE-7.
import { AppText } from '../../components';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, StartListening } from './parts';

export function SpeechScreen({ step, busy, actions }: ItemScreenProps) {
  const { instruction, word, nonword } = promptOf(step);
  const shown = word ?? nonword;
  return (
    <ItemFrame step={step} instruction={instruction}>
      {shown ? (
        <Card>
          <AppText variant="word">{shown}</AppText>
        </Card>
      ) : null}
      <StartListening busy={busy} onStart={() => actions.listen('')} />
    </ItemFrame>
  );
}
