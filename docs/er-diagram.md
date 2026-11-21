# Assessment database: ER diagram

Source of truth: `backend/app/db/models.py` and the migration
`backend/alembic/versions/0001_initial_assessment_schema.py`. Schema design:
`docs/assessment-plan.md`, section 3. GitHub renders the diagram below; to get an image, paste the
code into <https://mermaid.live> and export.

```mermaid
erDiagram
    parents ||--o{ children : "has"
    children ||--o{ assessment_sessions : "takes"
    assessment_sessions ||--o{ stage_runs : "has"
    stage_runs ||--o{ item_responses : "records"
    items ||--o{ item_responses : "answered in"
    stage_runs ||--o{ reading_events : "records"
    passages ||--o{ comprehension_questions : "has"
    assessment_sessions ||--o{ skill_profile_snapshots : "produces"
    assessment_sessions ||--o{ error_profile_snapshots : "produces"
    children ||--o{ skill_profile_snapshots : "has"
    children ||--o{ error_profile_snapshots : "has"
    children ||--o| learner_profiles : "has current"

    parents {
        int id PK
        string email UK
        string auth_provider
        datetime created_at
    }
    children {
        int id PK
        int parent_id FK
        string display_name
        date birth_date
        int grade
        boolean consent_audio
        datetime created_at
    }
    assessment_sessions {
        int id PK
        int child_id FK
        datetime started_at
        datetime ended_at
        string status
        string config_version
        string final_reading_profile
        string comprehension_status
        int decoding_level
        int passage_level
    }
    stage_runs {
        int id PK
        int session_id FK
        int stage_no
        datetime started_at
        datetime ended_at
        string outcome
        jsonb score_json
        int duration_ms
    }
    items {
        int id PK
        int stage_no
        string task_code
        int level
        jsonb prompt_json
        jsonb expected_json
        boolean active
    }
    passages {
        int id PK
        int level
        string title
        text text
        int word_count
        boolean active
    }
    comprehension_questions {
        int id PK
        int passage_id FK
        string type
        text question
        jsonb options_json
        string correct_option
    }
    item_responses {
        int id PK
        int stage_run_id FK
        int item_id FK
        string status
        boolean correct
        int response_time_ms
        int attempt_no
        jsonb asr_json
        jsonb events_json
        datetime created_at
    }
    reading_events {
        int id PK
        int stage_run_id FK
        int word_index
        string expected
        string recognized
        string error_type
        float confidence
        float t_start
        float t_end
    }
    skill_profile_snapshots {
        int id PK
        int session_id FK
        int child_id FK
        jsonb scores_json
        jsonb confidence_json
        datetime created_at
    }
    error_profile_snapshots {
        int id PK
        int session_id FK
        int child_id FK
        jsonb counts_json
        string evidence_level
        datetime created_at
    }
    learner_profiles {
        int child_id PK, FK
        string reading_profile
        int decoding_level
        int passage_level
        datetime updated_at
    }
```

## Notes

- **Enum columns** are text with a named CHECK constraint (no native Postgres enum types):

  | Column | Allowed values |
  |---|---|
  | `item_responses.status` | `scored`, `unscorable`, `skipped` |
  | `stage_runs.outcome` | `pass`, `fail`, `borderline`, `skipped`, `insufficient_data` |
  | `reading_events.error_type` | `phonological_substitution`, `visual_reversal`, `whole_word_guessing`, `hesitation`, `repetition`, `omission` (null = word read correctly) |
  | `error_profile_snapshots.evidence_level` | `low`, `medium`, `high` |

- **No raw audio** is stored anywhere. `children.consent_audio` is the consent flag; audio is kept only
  when it is true and the `DEBUG_STORE_AUDIO` flag is on (see `CLAUDE.md`).
- **ASR provenance:** when `item_responses.asr_json` is set it must contain `asr_model` and
  `pipeline_version`, so a result can be reproduced later (enforced by a CHECK constraint).
- **No thresholds** live in the schema: levels, grades and scores have no range checks. Decision
  rules stay in `backend/assessment_config.json`.
- **Deleting** a parent or child removes their sessions, responses, events and profiles
  (`ON DELETE CASCADE`). Content-bank rows (`items`, `passages`) are never deleted by that.
- Stage 3 and stage 5 results (passage accuracy, comprehension answers) are kept in
  `stage_runs.score_json`; word-level events from reading go in `reading_events`.
