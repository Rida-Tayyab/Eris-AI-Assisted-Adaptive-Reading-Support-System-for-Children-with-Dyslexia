// Copies the values the app needs from backend/assessment_config.json (time limits, the list of
// grades and the oldest age) into src/api/limits.ts. Part of `npm run gen:api`.
import { readFileSync, writeFileSync } from 'node:fs';

const config = new URL('../../backend/assessment_config.json', import.meta.url);
const { reading_speech, stage4, child_setup } = JSON.parse(readFileSync(config, 'utf8'));
// The backend accepts exactly the grades in its reading-speed benchmark table.
const grades = Object.keys(stage4.wpm_benchmark_by_grade)
  .map(Number)
  .sort((a, b) => a - b);

writeFileSync(
  new URL('../src/api/limits.ts', import.meta.url),
  `// Generated from backend/assessment_config.json by \`npm run gen:api\`. Do not edit.
export const MAX_RECORDING_S = ${reading_speech.max_recording_s};
export const MODEL_TIMEOUT_S = ${reading_speech.worker_timeout_s};
export const GRADES: readonly number[] = [${grades.join(', ')}];
export const MAX_CHILD_AGE_YEARS = ${child_setup.max_age_years};
`,
);
