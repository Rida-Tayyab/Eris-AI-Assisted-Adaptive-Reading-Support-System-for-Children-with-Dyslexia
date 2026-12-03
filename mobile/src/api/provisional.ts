// PROVISIONAL: routes the app needs that the backend does not serve yet (ASM-9, ASM-13). The paths and
// shapes here are placeholders. When the routes exist, run `npm run gen:api`, move client.ts and
// fake.ts to the types in schema.ts, and delete this file.
import type { components } from './schema';

/** POST /sessions/{session_id}/mic-check. No body: the speech worker records on the laptop. */
export type MicCheckResult = { ok: true } | { ok: false; reason: 'too_quiet' };

/** POST /sessions/{session_id}/listen: one recorded answer (a word or a passage). */
export type ListenBody = {
  item_id: number;
  target: 'item' | 'passage' | 'question';
  attempt_no: number;
  response_time_ms?: number;
  /** base64 of a 16 kHz mono 16-bit PCM WAV, as /reading-sessions/.../listen takes. */
  wav_base64: string;
};

/** The reply to listen: the answer was stored, or nothing was heard and the app asks again. */
export type ListenResult = components['schemas']['ResponseStored'] | { status: 'move_closer' };

/** POST /children */
export type NewChild = {
  display_name: string;
  birth_date: string; // YYYY-MM-DD
  grade: number;
  consent_audio: boolean;
};

/** GET /children and the reply to POST /children */
export type Child = NewChild & { id: number };

/** GET /children/{child_id}: has_assessment is true once an assessment has finished. */
export type ChildDetail = Child & { has_assessment: boolean };
