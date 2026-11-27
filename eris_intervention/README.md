# ERIS Intervention Module

> Adaptive reading intervention selection using multi-armed bandits
> Q-learning • Evidence-based priors • Session-level recovery tracking

## Overview

The `eris_intervention` module implements personalized intervention selection for children's reading errors:
- **Error-triggered interventions** - Responds to phonological, word-level, and hesitation errors
- **Multi-armed bandit** - Epsilon-greedy Q-learning adapts to each learner
- **Evidence-based priors** - Initial Q-values from published research
- **Recovery tracking** - Learns from whether errors recur after intervention

## Module Structure

```
eris_intervention/
├── __init__.py              # Module exports
├── engine.py                # on_error_detected, on_recovery_observed
├── selector.py              # Epsilon-greedy intervention selection
├── eligibility.py           # Error type → intervention mappings
├── library.py               # Intervention metadata (InterventionSpec, SCRUM-72)
├── evidence_priors.py       # Research-based initial Q-values
├── matrix.py                # Effectiveness matrix (Q-table)
├── reward.py                # Recovery observation and reward
├── session_bridge.py        # Live session integration (InterventionController)
├── assessment_bridge.py     # Seed state from assessment results
├── types.py                 # LearnerState, InterventionRecord
├── simulation.py            # Synthetic learner scenarios
├── candidates.py            # Candidate generation
(tests live in the repo-level tests/ directory, e.g. tests/test_session_bridge.py)
```

## Key Components

### 1. InterventionController (`session_bridge.py`)

Live-session orchestrator that bridges `eris` detection with intervention selection:

```python
from eris import start_session
from eris_intervention import InterventionController, new_learner_state, new_learner_matrix, build_shared_matrix

# Create learner state and matrix
learner_state = new_learner_state()
learner_matrix = new_learner_matrix(build_shared_matrix())

# Create controller
controller = InterventionController(
    learner_state,
    learner_matrix,
    epsilon=0.2,                    # 20% exploration
    recovery_window_segments=1,     # Check next segment for recurrence
    min_reliability="medium"        # Filter low-confidence detections
)

# Start session with controller callback
session = start_session(
    deadline_s=3.0,
    on_segment_done=controller.on_segment_done
)

# Process reading segments
result = session.process_segment("seg_1", audio_16k, reference_text)

# Get triggered interventions
interventions = controller.last_interventions
# [{'error_type': 'hesitation', 'intervention_id': 'syllable_highlight', ...}]

# End of session: interventions still in their recovery window are recorded as
# outcome "session_ended" (not scored). Returns this session's unscored counts.
unresolved = controller.close()
# {'inconclusive': 0, 'session_ended': 1}
```

**Features:**
- Filters non-error diagnostic categories (`word_substitution`, `insertion`)
- Normalizes error types (`phonological_omission` → `phonological_substitution`)
- Applies reliability filtering (default: medium/high only)
- Duration-tiered hesitation response (3s/6s thresholds)
- Tracks pending interventions for recovery observation
- Ranks competing error types in a segment and triggers at most `max_interventions_per_segment` (default 1); see `docs/intervention-prioritization.md` (SCRUM-68/69)

### 2. Q-Learning Engine (`engine.py`)

Core detect → intervene → observe → learn loop:

```python
from eris_intervention import on_error_detected, on_recovery_observed

# When error detected
intervention_id = on_error_detected(
    learner_state,
    learner_matrix,
    error_type="phonological_substitution",
    item_id="seg_001",
    epsilon=0.2
)
# Logs to intervention_history, bumps error_profile

# When recovery window closes
new_q = on_recovery_observed(
    learner_state,
    learner_matrix,
    error_type="phonological_substitution",
    item_id="seg_002",
    recurred=False  # Error did not recur
)
# Updates Q-value: Q_new = Q_old + 0.2 * (reward - Q_old)
```

**Learning Rate:** `LEARNING_RATE = 0.2` (configurable)

### 3. Intervention Selector (`selector.py`)

Epsilon-greedy bandit policy:

```python
from eris_intervention import select_intervention

intervention_id = select_intervention(
    error_type="hesitation",
    learner_matrix=learner_matrix,
    epsilon=0.2,              # Explore 20% of the time
    candidates=None           # Optional: restrict selection pool
)

# Returns: "syllable_highlight" | "pronunciation_playback" | ... | None
```

**Optional `candidates` parameter** (added in SCRUM-107):
- When provided, restricts selection to specified list
- Used for duration-tiered hesitation (3-6s excludes `pronunciation_playback`)
- When `None`, uses all eligible interventions

### 4. Eligibility Mappings (`eligibility.py`)

Error type → eligible interventions:

```python
from eris_intervention import ELIGIBLE_INTERVENTIONS, eligible_interventions_for

# Full mapping
print(ELIGIBLE_INTERVENTIONS)
# {
#     "phonological_substitution": ["phoneme_audio_cue", "syllable_highlight", ...],
#     "hesitation": ["syllable_highlight", "pronunciation_playback", ...],
#     ...
# }

# Get interventions for specific error
interventions = eligible_interventions_for("hesitation")
# ["syllable_highlight", "pronunciation_playback", ...]
```

### 5. Evidence Priors (`evidence_priors.py`)

Research-based initial Q-values:

```python
from eris_intervention import EVIDENCE_PRIORS, initial_estimate_for, citation_for

# Get initial Q-value for intervention
q_init = initial_estimate_for("phonological_substitution", "phoneme_audio_cue")
# 0.65 (from published research)

# Get research citation
citation = citation_for("phonological_substitution", "phoneme_audio_cue")
# "Torgesen et al. (2001) - Phonological awareness intervention"

# Default for unseen pairs: 0.5 (neutral)
```

### 6. Effectiveness Matrix (`matrix.py`)

Q-value storage (error_type × intervention_id → effectiveness):

```python
from eris_intervention import build_shared_matrix, new_learner_matrix

# Shared baseline (evidence priors)
shared = build_shared_matrix()

# Learner-specific matrix (starts with shared priors)
learner_matrix = new_learner_matrix(shared)

# Access Q-values
q_value = learner_matrix["hesitation"]["syllable_highlight"]

# Update Q-value (usually via on_recovery_observed)
learner_matrix["hesitation"]["syllable_highlight"] = 0.72
```

### 7. Learner State (`types.py`)

Tracks intervention history and error profile:

```python
from eris_intervention import new_learner_state, LearnerState

learner_state = new_learner_state()

# Structure:
# {
#     "intervention_history": [
#         {"error_type": str, "intervention_id": str, "reward": float | None,
#          "outcome": "pending" | "resolved" | "inconclusive" | "session_ended"},
#         # reward is set only when outcome == "resolved"; "inconclusive" and
#         # "session_ended" records are closed without a score (see session_bridge.py)
#         ...
#     ],
#     "error_profile": {
#         "hesitation": 12,
#         "phonological_substitution": 8,
#         ...
#     }
# }
```

### 8. Duration-Tiered Hesitation (SCRUM-107)

Three-tier response based on pause duration:

```python
# < 3s: Normal bandit selection
# 3-6s: Restricted bandit (excludes pronunciation_playback)
# >= 6s: Forced pronunciation_playback (safety net, not logged to history)

# Implemented in InterventionController.on_segment_done()
# Uses word timestamps from ASR to compute actual pause duration
```

## Assessment Integration

Seed learner state from assessment results:

```python
from eris_assessment import AssessmentEngine
from eris_intervention import seed_learner_state_from_assessment, extract_top_error_hint

# Run assessment
engine = AssessmentEngine()
# ... administer tasks ...

# Seed intervention system
learner_state = seed_learner_state_from_assessment(engine.profile)

# Extract initial error hints
top_errors = extract_top_error_hint(engine.profile)
# ["phonological_substitution", "decoding_hesitation", ...]
```

## Error Types

| Error Type | Description | Example Interventions |
|------------|-------------|----------------------|
| `phonological_substitution` | k→t, f→v | phoneme_audio_cue, syllable_highlight |
| `phonological_omission` | Missing phoneme | (same as substitution) |
| `visual_reversal` | b/d confusion | minimal_pair_contrast, visual_cue |
| `whole_word_guessing` | Wild word guess | word_shape_cue, slow_reveal |
| `hesitation` | Pause before word | syllable_highlight, pronunciation_playback |
| `repetition` | Repeated word | continuation_prompt |
| `omission` | Skipped word | word_highlight, re_prompt |

**Note:** `word_substitution` and `insertion` are NOT error types - they are internal diagnostic categories filtered out by `InterventionController`.

## Intervention IDs

The 10 interventions in use. Which error types each is eligible for comes from
`eligibility.py` (`ELIGIBLE_INTERVENTIONS`, the source of truth). Per-intervention
metadata (modality, delivery, target skills, intrusiveness, whether it reveals the word,
cooldown group) lives in `library.py` (`INTERVENTION_LIBRARY`). Those metadata values
are **provisional**, pending pedagogical review; see the note at the top of `library.py`.

| id | What it does | Eligible for |
|---|---|---|
| `phoneme_audio_cue` | Play the target sound | phonological_substitution |
| `pronunciation_playback` | Play the whole word (reveals it) | hesitation |
| `syllable_highlight` | Highlight syllables | phonological_substitution, hesitation, omission |
| `morpheme_highlight` | Highlight word parts | whole_word_guessing |
| `letter_anchoring` | Mark easily confused letters | visual_reversal |
| `spacing` | Increase letter and word spacing | visual_reversal, whole_word_guessing, omission |
| `font_size_increase` | Increase text size | hesitation |
| `sentence_shortening` | Show shorter chunks of text | whole_word_guessing, hesitation, repetition, omission |
| `moving_word_highlight` | Moving highlight along the line | repetition |
| `paced_word_highlight` | Word-by-word paced highlight | omission |

## Q-Learning Details

### Reward Function

Binary recovery reward (`reward.py`):
- **1.0** - Error did NOT recur (recovery observed)
- **0.0** - Same error type recurred (intervention ineffective)

### Update Rule

```python
# Q-value update (Temporal Difference learning)
LEARNING_RATE = 0.2
Q_new = Q_old + LEARNING_RATE * (reward - Q_old)

# Example:
# Q_old = 0.5, reward = 1.0 (recovery)
# Q_new = 0.5 + 0.2 * (1.0 - 0.5) = 0.6
```

### Exploration-Exploitation

Epsilon-greedy with `DEFAULT_EPSILON = 0.2`:
- **80%** - Exploit: choose intervention with highest Q-value
- **20%** - Explore: choose random eligible intervention

## Testing

Run integration tests:

```bash
# Run the session bridge tests (from the repo root)
python -m pytest -q tests/test_session_bridge.py

# Expected: all tests pass
```

**Test Coverage:**
- New error triggers intervention
- Recurrence lowers Q-value
- Recovery raises Q-value
- Error type normalization (`phonological_omission` → `phonological_substitution`)
- Reliability filtering (low/medium/high)
- word_substitution/insertion filtering
- Duration-tiered hesitation (3s/6s thresholds)
- Mid-tier learning roundtrip (Q-value update proof)

## Simulation

Test personalization with synthetic learners:

```python
from eris_intervention import SyntheticLearner, scenario_strong_responder, scenario_weak_responder

# Strong responder (high recovery rate)
learner = SyntheticLearner(scenario_strong_responder())

# Simulate intervention
success = learner.observe_intervention("hesitation", "syllable_highlight")
# Returns True/False based on scenario

# Weak responder (low recovery rate)
learner = SyntheticLearner(scenario_weak_responder())
```

## Current Implementation (SCRUM-107)

**Recent Fixes:**
1. **word_substitution filtering** - Diagnostic category, not error type
2. **Duration-tiered hesitation** - 3s/6s thresholds with restricted selection
3. **Mid-tier Q-learning fix** - Proper `on_error_detected()` logging for 3-6s tier
4. **Learning roundtrip test** - Proves Q-value updates after recovery observation

**Status:**
- ✅ Core Q-learning loop working (detect → select → observe → learn)
- ✅ Evidence-based priors loaded
- ✅ Session-level recovery tracking
- ✅ Duration-tiered hesitation response
- ✅ All 16 tests passing

## Performance

**Overhead:** Minimal (~1-2ms per segment)
- Selection: O(k) where k = eligible interventions (~5-10)
- Q-update: O(1) dict lookup
- Does NOT affect `eris` module's 4-6x real-time processing

## Configuration Options

### InterventionController Parameters

```python
controller = InterventionController(
    learner_state,
    learner_matrix,
    epsilon=0.2,                    # Exploration rate (default: 0.2)
    recovery_window_segments=1,     # Segments to wait before resolving (default: 1)
    min_reliability="medium",       # Filter threshold (default: "medium")
    max_interventions_per_segment=None,  # None = from assessment_config.json (default 1)
    priority_weights=None,          # None = from assessment_config.json
)
```

**`min_reliability` options:**
- `low` - Accept all detections (high false positive rate)
- `medium` - Accept medium/high (default, balanced)
- `high` - Accept only high-confidence (conservative)

## Current Limitations

1. **Single Intervention Per Error Type** - At most one intervention per error_type per segment
2. **Recovery Window = 1 Segment** - May be too short for real sessions (configurable)
3. **Binary Reward** - No graded reward (partial credit, speed bonus, etc.)
4. **No Contextual Features** - Q-learning uses only error_type (no learner context, time of day, etc.)
5. **Epsilon-Greedy** - Simple policy (Thompson Sampling, LinUCB planned for Phase 5)
6. **No Intervention Fade** - Q-values don't decay over time
7. **Abnormal Exit Skips `close()`** - `scripts/live_mic_test.py` only calls `controller.close()` on a normal `q` exit. A Ctrl+C exit skips it, so interventions still in their recovery window stay `"pending"` in the saved state instead of being marked `"session_ended"`. State is still saved after every segment, and pending-forever records are never scored by mistake (resolution always takes the newest pending record)

## Future Enhancements (Phase 5+)

- Thompson Sampling / LinUCB policies
- Contextual features (learner state, session time, error frequency)
- Composite reward (accuracy + speed + engagement)
- Intervention history discounting (fade old observations)
- Multi-intervention selection (combo interventions)
- Streaming hesitation detection (real-time escalation)

## See Also

- **eris/** - Core detection engine that triggers interventions
- **eris_assessment/** - Assessment tasks that seed learner state
- **Root README.md** - Project overview and installation

## License

[Your License Here - e.g., MIT]

---

**Part of the ERIS project - AI-Assisted Adaptive Reading Support for children with dyslexia**
