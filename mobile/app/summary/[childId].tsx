// For grown-ups: what the assessment found, in plain words: reading level, skills and reading
// patterns. It holds figures, so none of the child's own screens show it (DESIGN.md). The words
// come from the server's profile; the app only names them and makes no decisions of its own.
import { Redirect, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { type ReactNode, useCallback, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { getLearnerProfile, getResult, type LearnerProfile, type SessionResult } from '../../src/api/client';
import { AppText, BigButton } from '../../src/components';
import { Page } from '../../src/components/Page';
import { strings } from '../../src/strings';
import { useTheme } from '../../src/theme';

type Skills = NonNullable<SessionResult['skill_profile']>['skills'];
type SkillKey = keyof typeof strings.summary.skills.names;

const LEVELS = Object.keys(strings.summary.level.names) as (keyof typeof strings.summary.level.names)[];
const SKILL_KEYS = Object.keys(strings.summary.skills.names) as SkillKey[];

function Card({ title, children }: { title: string; children: ReactNode }) {
  const { colors, shadows, radius, edgeWidth } = useTheme();
  return (
    <View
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
      <AppText variant="title" accessibilityRole="header">
        {title}
      </AppText>
      {children}
    </View>
  );
}

/** One skill: its name, the figure as text, and a bar that backs the text up. */
function SkillRow({ name, fraction }: { name: string; fraction: number }) {
  const { colors } = useTheme();
  const percent = strings.summary.skills.percent(fraction);
  return (
    <View style={styles.skill} accessible accessibilityLabel={`${name}: ${percent}`}>
      <View style={styles.skillText}>
        <AppText variant="instruction">{name}</AppText>
        <AppText variant="instruction" muted>
          {percent}
        </AppText>
      </View>
      <View style={[styles.track, { backgroundColor: colors.sunken }]}>
        <View
          style={[styles.fill, { backgroundColor: colors.accent, width: `${Math.round(fraction * 100)}%` }]}
        />
      </View>
    </View>
  );
}

function Summary({ childId }: { childId: number }) {
  const router = useRouter();
  const { summary } = strings;
  const [profile, setProfile] = useState<LearnerProfile | null>(null);
  const [skills, setSkills] = useState<Skills | null>(null);
  const [problem, setProblem] = useState(false);
  // Only the newest request may change the page; leaving the screen counts as a newer one.
  const latest = useRef(0);

  const load = useCallback(async () => {
    const request = ++latest.current;
    setProblem(false);
    try {
      const learner = await getLearnerProfile(childId);
      if (request !== latest.current) return;
      setProfile(learner);
      // The skills belong to the session that made this profile. Without them the rest still shows.
      const result = await getResult(Number(learner.last_session_id)).catch(() => null);
      if (request === latest.current) setSkills(result?.skill_profile?.skills ?? null);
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

  const level = profile?.reading_profile ? LEVELS.indexOf(profile.reading_profile) : -1;
  const shownSkills = SKILL_KEYS.flatMap((key) => {
    const fraction = skills?.[key]?.score;
    return typeof fraction === 'number' ? [{ key, fraction }] : [];
  });

  return (
    <Page title={summary.title} backTo={`/result/${childId}`}>
      <AppText variant="instruction" muted center>
        {summary.intro}
      </AppText>
      {!profile && !problem && (
        <AppText variant="instruction" center>
          {summary.loading}
        </AppText>
      )}
      {problem && (
        <>
          <AppText variant="instruction" center accessibilityRole="alert">
            {summary.problem}
          </AppText>
          <BigButton label={strings.actions.retry} onPress={load} />
        </>
      )}
      {profile && (
        <>
          {profile.assessment_outcome === 'insufficient_data' && (
            <AppText variant="instruction" center>
              {summary.notEnough}
            </AppText>
          )}
          <Card title={summary.level.title}>
            <AppText variant="word">
              {level >= 0 ? summary.level.names[LEVELS[level]] : summary.level.none}
            </AppText>
            {level >= 0 && (
              <AppText variant="instruction" muted>
                {summary.level.of(level + 1, LEVELS.length)}
              </AppText>
            )}
          </Card>
          <Card title={summary.focus.title}>
            {profile.instructional_focus.length === 0 && (
              <AppText variant="instruction">{summary.focus.none}</AppText>
            )}
            {profile.instructional_focus.map((area) => (
              <AppText key={area} variant="instruction">
                {`• ${summary.focus.areas[area]}`}
              </AppText>
            ))}
          </Card>
          <Card title={summary.skills.title}>
            {shownSkills.length === 0 ? (
              <AppText variant="instruction">{summary.skills.none}</AppText>
            ) : (
              <>
                <AppText variant="instruction" muted>
                  {summary.skills.note}
                </AppText>
                {shownSkills.map(({ key, fraction }) => (
                  <SkillRow key={key} name={summary.skills.names[key]} fraction={fraction} />
                ))}
              </>
            )}
          </Card>
          <Card title={summary.patterns.title}>
            {profile.top_error_types.length === 0 && (
              <AppText variant="instruction">{summary.patterns.none}</AppText>
            )}
            {profile.top_error_types.map((type) => (
              <AppText key={type} variant="instruction">
                {`• ${summary.patterns.types[type]}`}
              </AppText>
            ))}
            <AppText variant="instruction" muted>
              {summary.patterns.evidence[profile.error_evidence_level]}
            </AppText>
          </Card>
          <BigButton
            variant="secondary"
            label={summary.history}
            onPress={() => router.push(`/history/${childId}`)}
          />
        </>
      )}
    </Page>
  );
}

export default function SummaryScreen() {
  const childId = Number(useLocalSearchParams<{ childId: string }>().childId);
  if (!Number.isInteger(childId) || childId < 1) return <Redirect href="/" />;
  return <Summary childId={childId} />;
}

const styles = StyleSheet.create({
  card: { padding: 20, gap: 8 },
  skill: { gap: 6 },
  skillText: { flexDirection: 'row', justifyContent: 'space-between', gap: 12 },
  track: { height: 10, borderRadius: 5, overflow: 'hidden' },
  fill: { height: 10, borderRadius: 5 },
});
