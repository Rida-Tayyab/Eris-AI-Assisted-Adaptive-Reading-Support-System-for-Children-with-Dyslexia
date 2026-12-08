// A question about the story: read aloud, big answer tiles, one tap answers. "Look at the story"
// shows the story again and "Back to the question" returns. The story is not read aloud here: the
// child reads it, so the question's own reading is not restarted when it is shown.
import { useState } from 'react';

import { AppText, BigButton } from '../../components';
import { strings } from '../../strings';
import { ItemFrame, type ItemScreenProps, promptOf } from './ItemFrame';
import { Card, OptionTiles } from './parts';

export function QuestionScreen({ step, busy, actions }: ItemScreenProps) {
  const { question, passage } = promptOf(step);
  const [looking, setLooking] = useState(false);
  const story = passage?.text ? passage : null;
  const { lookAtStory, backToQuestion } = strings.assessment;

  return (
    <ItemFrame step={step} instruction={question}>
      {story && looking ? (
        <>
          <Card>
            {story.title ? (
              <AppText variant="title" center>
                {story.title}
              </AppText>
            ) : null}
            <AppText variant="choiceWord">{story.text}</AppText>
          </Card>
          <BigButton label={backToQuestion} variant="secondary" onPress={() => setLooking(false)} />
        </>
      ) : (
        <>
          <OptionTiles options={step.item.options ?? []} busy={busy} onPick={actions.tap} />
          {story ? (
            <BigButton
              label={lookAtStory}
              variant="secondary"
              disabled={busy}
              onPress={() => setLooking(true)}
            />
          ) : null}
        </>
      )}
    </ItemFrame>
  );
}
