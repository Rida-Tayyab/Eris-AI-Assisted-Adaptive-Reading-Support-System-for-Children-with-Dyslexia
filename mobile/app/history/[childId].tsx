// For grown-ups: the child's past reading sessions, newest first. The list is read from the server
// each time the page comes into view, so it is the same after a reload. It holds figures about the
// reading, so none of the child's own screens show it (DESIGN.md).
import { Redirect, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { getReadingHistory, type PastReadingSession } from '../../src/api/client';
import { AppText, BigButton } from '../../src/components';
import { Page } from '../../src/components/Page';
import { strings } from '../../src/strings';
import { useTheme } from '../../src/theme';

const when = (iso: string) =>
  new Date(iso).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });

function SessionCard({ session }: { session: PastReadingSession }) {
  const { colors, shadows, radius, edgeWidth } = useTheme();
  const { history } = strings;
  return (
    <View
      testID={`reading-${session.reading_session_id}`}
      style={[
        styles.card,
        {
          backgroundColor: colors.surface,
          borderRadius: radius.popup,
          borderWidth: edgeWidth,
          borderColor: colors.edge,
          boxShadow: shadows.raised,
        },
      ]}>
      <AppText variant="title">{session.passage_title ?? history.story}</AppText>
      <AppText variant="instruction" muted>
        {when(session.started_at)}
      </AppText>
      {session.status !== 'closed' && (
        <AppText variant="instruction">{history.unfinished}</AppText>
      )}
      <AppText variant="instruction">
        {session.words_read
          ? history.words(session.words_as_written, session.words_read)
          : history.noWords}
      </AppText>
      <AppText variant="instruction">
        {history.sentences(session.sentences_read, session.sentences_total)}
      </AppText>
      <AppText variant="instruction">{history.help(session.interventions_shown)}</AppText>
    </View>
  );
}

function History({ childId }: { childId: number }) {
  const [sessions, setSessions] = useState<PastReadingSession[] | null>(null);
  const [problem, setProblem] = useState(false);
  // Only the newest request may change the page. Leaving the screen counts as a newer one, so a
  // reply that arrives late, even after coming back, is dropped.
  const latest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latest.current;
    setProblem(false);
    try {
      const reply = await getReadingHistory(childId);
      if (request === latest.current) setSessions(reply.sessions);
    } catch {
      if (request === latest.current) setProblem(true);
    }
  }, [childId]);

  useFocusEffect(
    useCallback(() => {
      load();
      return () => {
        latest.current += 1;
      };
    }, [load]),
  );

  return (
    <Page title={strings.history.title} backTo={`/result/${childId}`}>
      <AppText variant="instruction" muted center>
        {strings.history.adults}
      </AppText>
      {!sessions && !problem && (
        <AppText variant="instruction" center>
          {strings.history.loading}
        </AppText>
      )}
      {sessions?.length === 0 && (
        <AppText variant="instruction" center>
          {strings.history.empty}
        </AppText>
      )}
      {sessions?.map((session) => (
        <SessionCard key={session.reading_session_id} session={session} />
      ))}
      {problem && (
        <>
          <AppText variant="instruction" center accessibilityRole="alert">
            {strings.history.problem}
          </AppText>
          <BigButton label={strings.actions.retry} onPress={load} />
        </>
      )}
    </Page>
  );
}

export default function HistoryScreen() {
  const childId = Number(useLocalSearchParams<{ childId: string }>().childId);
  if (!Number.isInteger(childId) || childId < 1) return <Redirect href="/" />;
  return <History childId={childId} />;
}

const styles = StyleSheet.create({
  card: { padding: 20, gap: 6 },
});
