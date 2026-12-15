// Turns an assessment result into what the grown-ups' screen shows. Plain functions: no screen, no
// API call. The wording comes from src/strings; this file only picks and orders it.
import type { SessionResult, SkillName } from '../api/client';
import { strings } from '../strings';

const words = strings.grownUps;

export type SkillRow = {
  skill: SkillName;
  label: string;
  /** Whole percent read as expected; null when the skill was not reached (never shown as 0). */
  percent: number | null;
};

export type Summary = {
  level: string;
  /** Only when the story questions were asked. */
  comprehension: string | null;
  focus: string[];
  skills: SkillRow[];
  errors: string[];
  /** The error list rests on very little reading. */
  fewWords: boolean;
  setup: string[];
};

/** Rounded down, like the reading history, so 100% always means everything. */
function toPercent(score: number | null | undefined): number | null {
  if (score === null || score === undefined || Number.isNaN(score)) return null;
  return Math.min(100, Math.max(0, Math.floor(score * 100)));
}

/** A value from the API with no words yet is left out, not shown as a blank line. */
function known<T extends string>(table: Record<T, string>, values: readonly T[]): string[] {
  return values.flatMap((value) => (value in table ? [table[value]] : []));
}

/**
 * What to show for a result, or null when there is nothing to show: no level was chosen, or the
 * session left the child's profile as it was (not enough was heard), so its figures are not the
 * profile's.
 */
export function summarise(result: SessionResult): Summary | null {
  const profile = result.learner_profile;
  if (!result.learner_profile_updated || !profile?.reading_profile) return null;

  const level = words.levels[profile.reading_profile];
  if (!level) return null;

  const skills = result.skill_profile?.skills;
  const environment = profile.reading_environment;
  const comprehension =
    profile.comprehension_status === 'not_assessed'
      ? null
      : (words.comprehension[profile.comprehension_status] ?? null);

  return {
    level,
    comprehension,
    focus: known(words.focus, profile.instructional_focus),
    skills: (Object.keys(words.skills) as SkillName[]).map((skill) => ({
      skill,
      label: words.skills[skill],
      percent: toPercent(skills?.[skill]?.score),
    })),
    errors: known(words.errors, profile.top_error_types),
    fewWords: profile.error_evidence_level === 'low',
    setup: [
      words.setup.fontSize(environment.font_size_pt),
      words.setup.spacing[environment.letter_spacing],
      words.setup.unit[environment.reading_unit_size],
    ].filter(Boolean),
  };
}
