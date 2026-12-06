// Placeholder until FE-7.
import { AppText } from '../../components';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, StartListening } from './parts';

export function SpeechScreen({ step, busy, actions }: ItemScreenProps) {
  const { instruction, word, nonword, grapheme } = promptOf(step);
  const shown = word ?? nonword ?? grapheme;
  return (
    <ItemFrame step={step} instruction={instruction}>
      {shown ? (
        <Card>
          <AppText variant={grapheme ? 'letter' : 'word'}>{shown}</AppText>
        </Card>
      ) : null}
      <StartListening busy={busy} onStart={() => actions.listen()} />
    </ItemFrame>
  );
}
