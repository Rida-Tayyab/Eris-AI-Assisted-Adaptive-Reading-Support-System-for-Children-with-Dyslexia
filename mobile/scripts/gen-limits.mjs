// Copies the time limits the app needs from backend/assessment_config.json into
// src/api/limits.ts. Part of `npm run gen:api`.
import { readFileSync, writeFileSync } from 'node:fs';

const config = new URL('../../backend/assessment_config.json', import.meta.url);
const { max_recording_s, worker_timeout_s } = JSON.parse(
  readFileSync(config, 'utf8'),
).reading_speech;

writeFileSync(
  new URL('../src/api/limits.ts', import.meta.url),
  `// Generated from backend/assessment_config.json by \`npm run gen:api\`. Do not edit.
export const MAX_RECORDING_S = ${max_recording_s};
export const MODEL_TIMEOUT_S = ${worker_timeout_s};
`,
);
