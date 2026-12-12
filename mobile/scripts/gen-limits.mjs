// Copies the values the app needs from backend/assessment_config.json (time limits, the quiet
// that ends a reading, the list of grades and the oldest age) into src/api/limits.ts. Part of
// `npm run gen:api`.
import { readFileSync, writeFileSync } from 'node:fs';

const config = JSON.parse(
  readFileSync(new URL('../../backend/assessment_config.json', import.meta.url), 'utf8'),
);
const { reading_speech, stage4, child_setup } = config;
// The backend accepts exactly the grades in its reading-speed benchmark table.
const grades = Object.keys(stage4.wpm_benchmark_by_grade)
  .map(Number)
  .sort((a, b) => a - b);
const live = config.live_mic;
// The longest the server's microphone stays open for a passage: waiting for speech, the longest
// recording and its closing silence.
const passage_mic_open_s =
  live.no_speech_timeout_s + live.max_passage_s + live.passage_end_silence_s;
// The longest a listen can take on the server (backend app/speech/client.py listen_timeout_s):
// the microphone, then the models.
const listen_timeout_s = passage_mic_open_s + reading_speech.worker_timeout_s;
// The longest the server's microphone stays open for one spoken word: waiting for speech, then
// the longest recording.
const item_mic_open_s = live.no_speech_timeout_s + live.max_item_s;

writeFileSync(
  new URL('../src/api/limits.ts', import.meta.url),
  `// Generated from backend/assessment_config.json by \`npm run gen:api\`. Do not edit.
export const MAX_RECORDING_S = ${reading_speech.max_recording_s};
export const MODEL_TIMEOUT_S = ${reading_speech.worker_timeout_s};
export const END_SILENCE_S = ${reading_speech.end_silence_s};
export const GRADES: readonly number[] = [${grades.join(', ')}];
export const MAX_CHILD_AGE_YEARS = ${child_setup.max_age_years};
export const LISTEN_TIMEOUT_S = ${listen_timeout_s};
export const ITEM_MIC_OPEN_S = ${item_mic_open_s};
export const PASSAGE_MIC_OPEN_S = ${passage_mic_open_s};
`,
);
