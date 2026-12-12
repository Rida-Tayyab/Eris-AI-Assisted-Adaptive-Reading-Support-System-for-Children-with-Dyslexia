# Eris – Assessment Module: Review, DB Decision, 5-Day Plan, Claude Code Plan

## 1. Review of the assessment flow

### Verdict
The flow is sound and matches the proposal: staged tasks, early exit, and a 5-level reading profile plus a comprehension status. It is buildable in 5 days if it is tightened first. Fix the items below before coding.

### What is good
- Early exit keeps the child's burden low (proposal deliverable 1: reduced assessment burden).
- The tasks map cleanly onto the skill profile: blending (1A), segmenting (1B), letter-sound (1C), sight-word reading (1D, 2A-2D), nonword decoding (2E).
- Stage 3 gives real connected-text ASR data (accuracy, WPM, pauses, hesitations), which feeds the error profile.
- Comprehension is only checked once decoding and fluency are fine. That is efficient.

### Must-fix issues

| # | Issue | Recommendation |
|---|-------|----------------|
| 1 | Stage numbering jumps 3 -> 5. "Assess Fluency" is effectively Stage 4. | Rename: S1 Foundational, S2 Decoding, S3 Connected Text (accuracy), S4 Fluency (computed from the S3 passage, no extra task), S5 Comprehension. |
| 2 | The flow outputs only a reading profile and comprehension status. The proposal requires three outputs: reading, skill and error profiles. | Make the engine output all three. Skill profile = per-skill score with confidence. Error profile = counts across the 6 error types from S2/S3 events. Both seed the bandit's initial state. |
| 3 | "Pass/fail" is undefined. Single-item pass/fail is very noisy for children. | Define thresholds per stage in a config file (defaults in section 2). Require a minimum number of scored items before a pass/fail decision. Add a "borderline" band that triggers 1-2 extra items. |
| 4 | Isolated-phoneme ASR (1B segment, 1C letter-sound "sh") is unreliable, especially on children's speech. | Use non-speech responses where possible: 1B as tap-to-select or drag sound tiles (Elkonin boxes); 1C as multiple-choice sound selection. Keep speech only for 1A (blend gives a whole word), 1D, 2A-2E and the S3 passage. **Changed in config 1.12.0** to follow the assessment flow chart and the app (FE-8): the child says a word's sounds one at a time (1B) and a letter's sound (1C). Both are judged by the phone model only (Pasketti), never the word recogniser, as 2E is. The risk stands: check both on the laptop before relying on them. 1B is right only when no sound of the word is judged an error candidate (fixed in review: it used to count a category the classifier never gives, so every answer passed); alignment has no idea of pauses, so the whole word said at once also passes. 1E (hear a letter name, tap it) was removed in the same version: Stage 1 is all spoken, 10 items, and `letter_id` stays null in the skill profile. |
| 5 | An ASR failure (low confidence, silence, noise) could count as a child error. | Each response gets a status: `scored`, `unscorable`, `skipped`. Unscorable items are retried once, then excluded from the score. Add a mic check and a practice item. |
| 6 | Failing Stage 1 exits after about 90 seconds with almost no error-profile data. | Add a floor probe: on S1 fail, still run 2A (simple words) as a short probe, or mark the error profile "low evidence" so the bandit uses priors only. Choose one and document it. |
| 7 | The reading profile alone does not say which text level to give. | Store `decoding_level` (highest S2 level passed, 0-4) and `passage_level` alongside the profile. S3 passage selection uses `decoding_level`. |
| 8 | Fluency (WPM) needs a benchmark. | Collect the child's age and grade at profile creation. Use a grade-based WPM benchmark table (configurable). "Fluency good" = at least 80% of the benchmark and few long pauses. Note that English may be an L2 for your users, which affects ASR and WPM norms. |
| 9 | Comprehension with 2-3 questions is coarse. | Use 4 questions (literal, sequencing, inference, vocabulary or main idea). Pass at 3 of 4 or more. Only classify as "Needs support" at 2 of 4 or fewer. |
| 10 | Strict sequential gating assumes skills develop in order. Dyslexic children are heterogeneous (Peterson & Pennington, 2012, in your own review). | Keep gating for the *reading profile* (it is a placement). Never let it overwrite the skill profile, which keeps per-skill scores even for skills the child was not gated on. |
| 11 | Privacy of children's audio. | Store word-level results, not raw audio, by default. Keep audio only when a debug flag is on, with a parent consent flag in the DB. |

## 2. Proposed decision rules (configurable, to validate with your remedial therapist from the IDEAS interview)

Store these in `assessment_config.json`, loaded at startup.

- **S1 pass:** at least 70% of scorable items correct, minimum 3 scorable items. Otherwise **Emerging Decoder**.
- **S2:** ladder over Levels 1-4 with 3 words per level. A level is passed at 2 of 3 words or better. Stop at the first failed level. S2 pass = Level 3 passed and nonword (2E) correct at 50% or better. Otherwise **Developing Decoder**.
- **S3 accuracy:** accuracy of 90% or higher = good. Below 90% = **Developing Reader**.
- **S4 fluency:** computed from S3. WPM at least 80% of the grade benchmark and at most N long pauses = good. Otherwise **Growing Fluency**.
- **S5:** 3 of 4 or more = **Independent Reader + Good Comprehension**. Otherwise **Independent Reader + Needs Support**.
- Borderline band: within 5 percentage points of a threshold triggers 1-2 extra items. If it is still borderline, choose the lower profile, because supporting too much is safer than too little.

## 3. Database decision: PostgreSQL

**Choice: PostgreSQL 16**, as already in your proposal. Run it in Docker locally. For the final presentation, use a free managed instance (Neon or Supabase).

**Why:**
- The data is relational: parent -> children -> sessions -> stage runs -> item responses, plus profile snapshots. Foreign keys and transactions matter for the evaluation, which needs clean per-child histories.
- **JSONB** covers the semi-structured parts (ASR word events, bandit context, config snapshots) without a second database.
- Time-ordered event queries are needed later for recovery windows and the dashboard, which SQL handles well.
- Your evaluation (adaptive vs fixed policy, p < .05) needs reproducible SQL exports, and Postgres makes that easy.

**Rejected:**
- MongoDB: nothing in this data needs a document store, and the joins for the dashboard are painful.
- SQLite: fine for a throwaway prototype, but it does not match the deployed stack and has weaker JSON and concurrency behavior.
- Firebase: vendor lock-in and weak relational queries for analysis.

**Access layer:** one owner for the schema. Use **Python FastAPI + SQLAlchemy 2 + Alembic** for the assessment module, because assessment, ASR alignment and later the bandit are all Python. Use the TypeScript backend later only for gateway or auth if needed, without duplicating schema ownership.

### Schema (assessment module)

```
parents(id, email, auth_provider, created_at)
children(id, parent_id, display_name, birth_date, grade, consent_audio bool, created_at)

assessment_sessions(id, child_id, started_at, ended_at, status, config_version, final_reading_profile,
                    comprehension_status, decoding_level, passage_level)
stage_runs(id, session_id, stage_no, started_at, ended_at, outcome[pass|fail|borderline|skipped],
           score_json, duration_ms)

items(id, stage_no, task_code[1A..5.5], level, prompt_json, expected_json, active bool)      -- content bank
passages(id, level, title, text, word_count, active bool)
comprehension_questions(id, passage_id, type, question, options_json, correct_option)

item_responses(id, stage_run_id, item_id, status[scored|unscorable|skipped], correct bool,
               response_time_ms, asr_json, events_json, attempt_no, created_at)
reading_events(id, stage_run_id, word_index, expected, recognized, error_type, confidence,
               t_start, t_end)                                                             -- from S2/S3 alignment

skill_profile_snapshots(id, session_id, child_id, scores_json, confidence_json, created_at)
error_profile_snapshots(id, session_id, child_id, counts_json, evidence_level, created_at)
learner_profiles(child_id PK, reading_profile, decoding_level, passage_level, updated_at)   -- current state
```

Indexes: `item_responses(stage_run_id)`, `reading_events(stage_run_id, error_type)`, `assessment_sessions(child_id, started_at)`.

## 4. ClickUp tasks – 5 days

Assumptions: 1-2 developers, with Claude Code doing most of the implementation. Estimates are focused hours per task. If you only have 1 person, cut the Day 4 frontend polish first, not the engine tests.

**Day 1 – Foundations and data**
| Task | Est | Acceptance criteria |
|------|-----|---------------------|
| D1-1 Finalize decision rules and thresholds | 1.5h | `assessment_config.json` committed; therapist-reviewable one-pager of rules |
| D1-2 Repo scaffold (FastAPI, SQLAlchemy, Alembic, pytest, Docker Postgres) | 2h | `docker compose up` starts the DB; `/health` returns 200 |
| D1-3 DB schema and migrations | 2h | `alembic upgrade head` creates all tables; ER diagram exported |
| D1-4 Seed content bank (items for S1/S2, 3+ passages per level 1-4, 4 questions per passage) | 2.5h | `python -m app.seed` loads; counts verified by a test |

**Day 2 – Assessment engine (core logic, no ASR yet)**
| Task | Est | Acceptance criteria |
|------|-----|---------------------|
| D2-1 Item scoring and response-status model | 1.5h | unit tests for scored/unscorable/skipped |
| D2-2 Stage state machine (S1->S2->S3->S4->S5, early exit, borderline extra items) | 3h | table-driven tests cover every branch of the decision tree |
| D2-3 Profile builder (reading, skill, error profile outputs) | 2h | given scripted responses, returns expected profile and snapshots |
| D2-4 REST API: start session, get next item, submit response, finish session | 2h | OpenAPI docs; integration test runs a full simulated session |

**Day 3 – Speech and reading analysis for S2/S3**
| Task | Est | Acceptance criteria |
|------|-----|---------------------|
| D3-1 Audio upload endpoint and VAD/trim | 1.5h | accepts wav/m4a; rejects silence |
| D3-2 ASR wrapper (pre-trained model with word timestamps; interface so the model is swappable) | 2.5h | returns words, timings, confidence for a sample clip |
| D3-3 Expected-vs-said alignment (word level) | 2h | detects omission, insertion, substitution, repetition on test cases |
| D3-4 Error classifier for the 6 types (hesitation by timing; visual reversal via b/d/p/q confusion pairs; whole-word guessing via first-letter match without decoding; phonological substitution via phonetic closeness) | 2h | unit tests per type; confidence gates avoid low-confidence labels |
| D3-5 S3 metrics: accuracy, WPM, long pauses, self-corrections | 1h | matches hand-computed values on fixtures |

**Day 4 – Child-facing UI**
| Task | Est | Acceptance criteria |
|------|-----|---------------------|
| D4-1 Expo (React Native) app skeleton and API client | 1.5h | calls start session on a device or emulator |
| D4-2 Stage 1 and 2 screens (listen, tap, speak; mic check; practice item) | 3h | complete S1 and S2 against the API |
| D4-3 Stage 3 passage screen (record, progress, end) | 2h | uploads audio; shows basic result |
| D4-4 Stage 5 comprehension screens and final profile screen | 1.5h | shows the profile result |

**Day 5 – Integration, validation, documentation**
| Task | Est | Acceptance criteria |
|------|-----|---------------------|
| D5-1 Simulation test: 5 synthetic child types, one per final profile | 2h | each ends in the expected profile |
| D5-2 Real-audio smoke test (teammate or family reading) | 1.5h | error events look plausible; thresholds adjusted if needed |
| D5-3 Assessment duration and early-exit measurement | 1h | avg steps/time per profile (feeds proposal outcome 1) |
| D5-4 Bug fixing and polish | 2h | no blocking bugs in the full flow |
| D5-5 Docs: API, schema, decision rules, known limitations | 1.5h | README plus architecture note added to the project |

## 5. Implementation plan for Claude Code

### Setup
1. Create the repo and put the block below in `CLAUDE.md` at the root.
2. Run each prompt below in a fresh Claude Code session. Review the diff and tests before moving on.
3. Always ask for tests first for the decision logic (state machine and profile builder). Those are the heart of the module.

### CLAUDE.md (paste as-is)
```
# Eris – Assessment Module
Project: adaptive reading assistant for children with reading difficulties (FYP).
This repo currently covers ONLY the adaptive assessment module.

Stack: Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 (Docker), pytest. Frontend: Expo (React Native), TypeScript.

Rules:
- All decision thresholds live in assessment_config.json; never hard-code them.
- The stage state machine must be pure logic (no DB or ASR calls) so it is unit-testable.
- Response status is scored | unscorable | skipped; unscorable never counts as wrong.
- Do not store raw audio unless the DEBUG_STORE_AUDIO flag is set and child.consent_audio is true.
- The assessment outputs three things: reading profile (5 levels), skill profile, error profile.
- Error types: phonological_substitution, visual_reversal, whole_word_guessing, hesitation, repetition, omission.
- This is not a diagnostic tool. Do not use diagnostic language in the UI or code comments.
- Run `pytest -q` and `ruff check .` before declaring any task done.
```

### Repo layout
```
eris/
  backend/
    app/
      main.py
      config.py                 # loads assessment_config.json
      db/ (models.py, session.py)
      assessment/
        state_machine.py        # pure logic
        scoring.py
        profile_builder.py
        service.py              # orchestrates DB + engine
      speech/
        asr.py                  # swappable ASR interface
        alignment.py
        error_classifier.py
        metrics.py
      api/ (sessions.py, audio.py)
      seed/
    alembic/
    tests/
    assessment_config.json
  mobile/                       # Expo app
  docker-compose.yml
  CLAUDE.md
```

### Prompts per day (copy into Claude Code)

**Day 1**
1. "Scaffold the FastAPI backend per the layout in CLAUDE.md with Docker Postgres, SQLAlchemy 2, Alembic and pytest. Add /health and a passing test."
2. "Implement the SQLAlchemy models and an initial Alembic migration for the schema in docs/schema.md [paste section 3]. Add a test that migrates a fresh DB and checks all tables exist."
3. "Create assessment_config.json with the thresholds in docs/rules.md [paste section 2], and a typed loader with validation. Add seed scripts for items, passages (4 levels, 3 per level) and 4 comprehension questions per passage."

**Day 2**
4. "Write the pure state machine in assessment/state_machine.py. Input: config plus list of scored responses so far. Output: next action (next item, extra borderline items, or finish with reading profile). Write table-driven tests for every branch of the decision tree before the implementation."
5. "Implement scoring.py (item scoring, response statuses) and profile_builder.py (reading, skill and error profile snapshots). Test with scripted sessions for each of the 5 final profiles plus Independent with comprehension support needed."
6. "Add the REST API: POST /sessions, GET /sessions/{id}/next-item, POST /sessions/{id}/responses, POST /sessions/{id}/finish. Add an integration test that completes a simulated session through the API."

**Day 3**
7. "Add POST audio upload, with silence detection and trimming. Create an ASR interface in speech/asr.py with one pre-trained model implementation returning word, start, end and confidence. Add a fake ASR for tests."
8. "Implement word-level expected-vs-said alignment (edit-distance based, timing-aware) producing events: match, substitution, omission, insertion, repetition. Add fixtures and tests."
9. "Implement error_classifier.py mapping events to the 6 error types with confidence gating (see rules in docs/errors.md). Implement metrics.py for accuracy, WPM, long pauses and self-corrections. Test each against hand-computed fixtures."

**Day 4**
10. "Create the Expo app with an API client. Build S1 and S2 screens: audio prompt, tap and speak tasks, mic check, practice item, retry on unscorable. Mock the API for offline UI work."
11. "Build the S3 passage reading screen (record, progress bar, end), the S5 comprehension screens and the final profile screen. Keep the UI child-friendly: large text, one action per screen."

**Day 5**
12. "Write simulation tests with 5 synthetic child types that drive the real API and must end in each expected profile. Log average items and time per profile."
13. "Review the codebase for hard-coded thresholds, diagnostic language, missing tests, and audio-storage compliance. List problems; fix the clear ones."
14. "Generate API docs, a schema diagram and a short architecture note describing decision rules and known limitations."

## 6. Open decisions for you
1. Language of the assessment text and ASR: English only, or Urdu too? This changes the ASR model choice, the passages and the WPM benchmarks.
2. Floor probe when S1 fails (issue 6): run 2A anyway, or mark the error profile "low evidence"?
3. Is the 5-day plan for one person or two? The Day 4 UI estimate assumes one dev doing both backend and mobile with Claude Code.
4. Who validates the thresholds (therapist from the IDEAS interview)? Do this before Day 5's real-audio test.