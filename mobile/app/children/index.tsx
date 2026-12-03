// Who is reading? Lists the children; picking one opens the assessment, or the result screen if
// an assessment has already finished.
import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useRef, useState } from 'react';

import { getChild, listChildren } from '../../src/api/client';
import type { Child } from '../../src/api/provisional';
import { AppText, BigButton } from '../../src/components';
import { Page } from '../../src/components/Page';
import { strings } from '../../src/strings';

export default function ChildSelectScreen() {
  const router = useRouter();
  const [children, setChildren] = useState<Child[] | null>(null);
  const [problem, setProblem] = useState<'load' | 'open' | null>(null);
  const [opening, setOpening] = useState(false);
  const openingNow = useRef(false); // set at once, so a double tap cannot get through
  const focused = useRef(false); // replies that arrive after leaving the screen are dropped

  const load = useCallback(async () => {
    setProblem(null);
    try {
      const list = await listChildren();
      if (focused.current) setChildren(list);
    } catch {
      if (focused.current) setProblem('load');
    }
  }, []);

  // Runs each time the screen comes into view, so a child added just now is in the list.
  useFocusEffect(
    useCallback(() => {
      focused.current = true;
      load();
      return () => {
        focused.current = false;
      };
    }, [load]),
  );

  async function open(childId: number) {
    if (openingNow.current) return;
    openingNow.current = true;
    setOpening(true);
    setProblem(null);
    try {
      // Asked at the moment of picking, so it is current.
      const { has_assessment } = await getChild(childId);
      if (focused.current) {
        router.push(has_assessment ? `/result/${childId}` : `/assessment/${childId}`);
      }
    } catch {
      if (focused.current) setProblem('open');
    } finally {
      openingNow.current = false;
      setOpening(false);
    }
  }

  return (
    <Page title={strings.children.title} backTo="/">
      {!children && !problem && (
        <AppText variant="instruction" center>
          {strings.children.loading}
        </AppText>
      )}
      {children?.length === 0 && (
        <AppText variant="instruction" center>
          {strings.children.empty}
        </AppText>
      )}
      {children?.map((child) => (
        <BigButton
          key={child.id}
          variant="secondary"
          label={strings.children.card(child.display_name, child.grade)}
          disabled={opening}
          onPress={() => void open(child.id)}
        />
      ))}
      {problem && (
        <AppText variant="instruction" center accessibilityRole="alert">
          {strings.children.problem[problem]}
        </AppText>
      )}
      {problem === 'load' && <BigButton label={strings.actions.retry} onPress={load} />}
      <BigButton label={strings.children.add} onPress={() => router.push('/children/new')} />
    </Page>
  );
}
