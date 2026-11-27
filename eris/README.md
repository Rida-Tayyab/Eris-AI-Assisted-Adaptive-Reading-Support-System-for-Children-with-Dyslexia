# ERIS Core Module

> Real-time reading error detection for children with dyslexia
> Word-level + phoneme-level analysis • CPU-optimized • Production-ready

## Overview

The `eris` module is the core detection engine that analyzes children's reading by combining:
- **Word-level ASR** (Nemotron) - Detects what was said: omissions, substitutions, insertions
- **Phoneme-level analysis** (Pasketti + eSpeak) - Detects how it was said: phonological errors

## Module Structure

```
eris/
├── __init__.py           # Main API exports
├── service.py            # High-level integration surface (assess, start_session)
├── models.py             # Singleton model loaders (Pasketti, Nemotron)
├── phone_branch.py       # Pasketti phoneme analysis
├── pipeline.py           # Word + phone fusion, error classification
├── classifier.py         # Error type classification and reduction rules
└── utils.py              # Core utilities (alignment, eSpeak TTS, timing)
```

**Lazy API exports:** `from eris import assess` (and the other names in `__init__.py`) loads `eris.service` / `eris.models` - and therefore torch - only on first use, so importing light submodules like `eris.error_types` or `eris.pipeline` stays fast. As a result, a missing or broken torch install raises its `ImportError` at the first such `from eris import ...`, not at `import eris`.

## Key Components

### 1. Service Layer (`service.py`)

High-level API for integration:

```python
from eris import assess, assess_phone_only, start_session

# Single-segment assessment
result = assess(audio_16k, reference_text, recording_id="seg_001")

# Phone-only mode (faster, no word ASR)
result = assess_phone_only(audio_16k, reference_text, recording_id="seg_001")

# Multi-segment session with deadline enforcement
session = start_session(deadline_s=3.0, on_segment_done=callback)
result = session.process_segment("seg_1", audio, text)
```

**Key Features:**
- Models load once on first use, then stay warm
- Automatic fallback to phone-only if NeMo not installed
- CPU threading optimization via `set_cpu_threads()`
- Optional GPU support via `ERIS_DEVICE=cuda` environment variable

### 2. Pipeline (`pipeline.py`)

Core fusion logic combining word and phoneme branches:

**`ERISSegmentPipeline`**
- Processes single segments with configurable deadline
- Fuses word-level events with phoneme-level errors
- Applies reduction rules to filter false positives
- Returns structured results with confidence levels

**Data Flow:**
```
Audio (16kHz) → Word Branch (Nemotron)
              ↓
              → Phone Branch (Pasketti + eSpeak)
              ↓
              → Fusion & Classification
              ↓
              → {word_events, candidate_errors, summary, timing}
```

### 3. Error Classification (`classifier.py`)

**Error Types Detected:**
- `phonological_substitution` - Consonant/vowel substitutions (k→t, æ→ɛ)
- `phonological_omission` - Missing phonemes
- `visual_reversal` - Inferred from word substitutions (b/d confusion)
- `whole_word_guessing` - Word substitution without phonological similarity
- `hesitation` - Pauses between words
- `repetition` - Repeated words
- `omission` - Skipped words

**Reduction Rules** (automatically applied):
- Vowel reduction in unstressed syllables
- Connected speech phenomena (d-deletion, flapping)
- Dialectal variants (cot-caught merger)
- Function word pronunciation (a = /eɪ/ or /ə/)

## Performance

**Typical CPU Performance** (Intel i5/i7, AMD Ryzen 5/7):

| Component | Real-Time Factor | Example (5s audio) |
|-----------|------------------|--------------------|
| Pasketti (phone) | 3-5x | 15-25s |
| Nemotron (word) | 1-2x | 5-10s |
| **Combined** | **4-6x** | **20-30s** |

## Output Format

```python
{
    "status": "final" | "deadline_exceeded",
    "candidate_errors": [
        {
            "type": str,              # Error type
            "word": str,              # Context word
            "expected": str,          # Expected phoneme/word
            "observed": str,          # Observed phoneme/word
            "reliability": "high" | "medium" | "low",
            ...
        }
    ],
    "summary": {
        "wer": float,                    # Word error rate
        "reportable_events": int,        # High/medium confidence
        ...
    }
}
```

## Integration Example

```python
from eris import start_session
from eris_intervention import InterventionController

# Create controller
controller = InterventionController(learner_state, learner_matrix)

# Start session with callback
session = start_session(
    deadline_s=3.0,
    on_segment_done=controller.on_segment_done
)

# Process segments
result = session.process_segment("seg_1", audio, text)

# Get triggered interventions
interventions = controller.last_interventions
```

## See Also

- **eris_assessment/** - Psychometric assessment tasks
- **eris_intervention/** - Adaptive intervention selection and Q-learning
- **Root README.md** - Project overview and installation

---

**Part of the ERIS project - AI-Assisted Adaptive Reading Support for children with dyslexia**
