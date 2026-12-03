// Placeholder until FE-6.
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { StartListening } from './parts';

export function MicCheckScreen({ step, busy, actions }: ItemScreenProps) {
  return (
    <ItemFrame step={step} instruction={promptOf(step).instruction}>
      <StartListening busy={busy} onStart={() => actions.micCheck('')} />
    </ItemFrame>
  );
}
