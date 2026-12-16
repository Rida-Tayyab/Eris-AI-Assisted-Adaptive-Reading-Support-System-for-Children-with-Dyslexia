// The mic check: the child says what the instruction asks, and the backend says whether it came
// through. The server listens on its own microphone, so the app sends no audio. Only a "passed"
// reply moves the assessment past this step.
import { useEffect, useState } from 'react';

import { AppText, FriendlyPopup } from '../../components';
import { readAloud, stopReading } from '../../speech';
import { strings } from '../../strings';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { StartListening } from './parts';

/** How long "We can hear you!" stays up before the assessment carries on. */
export const MIC_PASSED_PAUSE_MS = 1500;

export function MicCheckScreen({ step, busy, notHeard, stored, actions }: ItemScreenProps) {
  // The "too quiet" reply whose popup has been closed.
  const [closed, setClosed] = useState(0);

  useEffect(() => {
    if (!stored) return;
    const stop = readAloud(strings.assessment.micHeard);
    const timer = setTimeout(actions.carryOn, MIC_PASSED_PAUSE_MS);
    return () => {
      clearTimeout(timer);
      stop();
    };
  }, [stored, actions]);

  const start = () => {
    // The microphone must hear the child, not the app reading the instruction.
    stopReading();
    actions.micCheck();
  };

  return (
    <ItemFrame
      step={step}
      heading={strings.assessment.welcome}
      instruction={promptOf(step).instruction}
    >
      {stored ? (
        <AppText variant="title" center accessibilityLiveRegion="polite">
          {strings.assessment.micHeard}
        </AppText>
      ) : (
        <StartListening busy={busy} onStart={start} />
      )}
      <FriendlyPopup
        visible={notHeard > closed}
        title={strings.moveCloser.title}
        message={strings.moveCloser.message}
        onClose={() => setClosed(notHeard)}
      />
    </ItemFrame>
  );
}
