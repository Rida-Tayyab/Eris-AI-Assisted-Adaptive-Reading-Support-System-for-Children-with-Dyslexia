# Eris – Assessment Module
Project: adaptive reading assistant for children with reading difficulties (FYP).
This repo currently covers ONLY the adaptive assessment module.

Stack: Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 (Docker), pytest. Frontend: Expo (React Native), TypeScript.

Rules:
- All decision thresholds live in assessment_config.json; never hard-code them.
- The stage state machine must be pure logic (no DB or ASR calls) so it is unit-testable.
- Every response is scored (correct or wrong). No response counts as wrong (reason=no_response). Exception: no speech at all in the mic check or in a whole stage is treated as a microphone problem: the session ends as insufficient_data and the learner profile is not changed.
- Do not store raw audio unless the DEBUG_STORE_AUDIO flag is set and child.consent_audio is true.
- The assessment outputs three things: reading profile (5 levels), skill profile, error profile.
- Error types: phonological_substitution, visual_reversal, whole_word_guessing, hesitation, repetition, omission.
- This is not a diagnostic tool. Do not use diagnostic language in the UI or code comments.
- Run `pytest -q` and `ruff check .` before declaring any task done.