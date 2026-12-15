// For grown-ups: the reading level, what to practise, the skills, the errors and the reading
// set-up. The child's own screens never show any of this (DESIGN.md rule 1).
import { type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import type { SessionResult } from '../api/client';
import { AppText } from '../components';
import { strings } from '../strings';
import { useTheme } from '../theme';
import { type SkillRow, summarise } from './summary';

const words = strings.grownUps;

function Card({ heading, children }: { heading: string; children: ReactNode }) {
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
      ]}
    >
      <AppText variant="title" accessibilityRole="header">
        {heading}
      </AppText>
      {children}
    </View>
  );
}

/** One skill: a bar and a percentage, or the words "not checked". Never a bar at 0 for a skill
 * that was not reached, and never colour alone: the percentage is written too. */
function SkillBar({ row }: { row: SkillRow }) {
  const { colors, radius } = useTheme();
  const { label, percent } = row;
  return (
    <View
      testID={`skill-${row.skill}`}
      accessible
      accessibilityLabel={
        percent === null ? words.skillNotChecked(label) : words.skillAt(label, percent)
      }
      accessibilityRole={percent === null ? 'text' : 'progressbar'}
      accessibilityValue={percent === null ? undefined : { min: 0, max: 100, now: percent }}
      style={styles.skill}
    >
      <View style={styles.skillText}>
        <AppText variant="instruction" style={styles.skillLabel}>
          {label}
        </AppText>
        <AppText variant="instruction" muted={percent === null}>
          {percent === null ? words.notChecked : words.percent(percent)}
        </AppText>
      </View>
      {percent === null ? null : (
        <View style={[styles.track, { backgroundColor: colors.sunken, borderRadius: radius.pill }]}>
          <View
            style={{
              width: `${percent}%`,
              height: '100%',
              backgroundColor: colors.accent,
              borderRadius: radius.pill,
            }}
          />
        </View>
      )}
    </View>
  );
}

export function GrownUpResult({ result }: { result: SessionResult }) {
  const summary = summarise(result);

  if (!summary) {
    return (
      <AppText variant="instruction" center accessibilityRole="alert">
        {words.notEnough}
      </AppText>
    );
  }

  return (
    <>
      <AppText variant="instruction" muted center>
        {words.intro}
      </AppText>

      <Card heading={words.levelHeading}>
        <AppText variant="instruction" testID="level">
          {summary.level}
        </AppText>
        {summary.comprehension ? (
          <AppText variant="instruction">{summary.comprehension}</AppText>
        ) : null}
      </Card>

      <Card heading={words.focusHeading}>
        {summary.focus.map((line) => (
          <AppText key={line} variant="instruction">
            {line}
          </AppText>
        ))}
      </Card>

      <Card heading={words.skillsHeading}>
        <AppText variant="instruction" muted>
          {words.skillsNote}
        </AppText>
        {summary.skills.map((row) => (
          <SkillBar key={row.skill} row={row} />
        ))}
      </Card>

      <Card heading={words.errorsHeading}>
        {summary.errors.length === 0 ? (
          <AppText variant="instruction">{words.noErrors}</AppText>
        ) : (
          summary.errors.map((line) => (
            <AppText key={line} variant="instruction">
              {`• ${line}`}
            </AppText>
          ))
        )}
        {summary.fewWords ? (
          <AppText variant="instruction" muted>
            {words.fewWords}
          </AppText>
        ) : null}
      </Card>

      <Card heading={words.setupHeading}>
        {summary.setup.map((line) => (
          <AppText key={line} variant="instruction">
            {line}
          </AppText>
        ))}
      </Card>
    </>
  );
}

const styles = StyleSheet.create({
  card: { padding: 20, gap: 8 },
  skill: { gap: 6 },
  skillText: { flexDirection: 'row', justifyContent: 'space-between', gap: 12 },
  skillLabel: { flexShrink: 1 },
  track: { height: 14, overflow: 'hidden' },
});
