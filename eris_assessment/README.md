# ERIS Assessment Module

> Psychometric reading assessment tasks for skill profiling
> Audio-based scoring • Fluency metrics • Nonword decoding

## Overview

The `eris_assessment` module provides structured assessment tasks that measure discrete reading skills:
- Phonological awareness (blending, segmenting)
- Letter-sound knowledge
- Sight word recognition
- Nonword decoding (pseudoword reading)
- Connected text accuracy
- Reading fluency (WPM, pausing patterns)

Each task returns structured results with `correct`/`incorrect` scoring, response times, and skill-specific metadata.

## Module Structure

```
eris_assessment/
├── __init__.py       # Module exports
├── engine.py         # AssessmentEngine orchestrator
├── types.py          # SkillProfile, skill constants
├── scorers.py        # Individual task scorers
└── nonword.py        # Nonword decoding logic
```

## Key Components

### 1. AssessmentEngine (`engine.py`)

Central orchestrator that accumulates results into a skill profile:

```python
from eris_assessment import AssessmentEngine

engine = AssessmentEngine()

# Administer tasks
result1 = engine.administer_blending(audio, "cat", "item_001")
result2 = engine.administer_segmenting(audio, "dog", "item_002")
result3 = engine.administer_nonword(audio, "blem", "item_003")

# Access cumulative profile
profile = engine.profile
print(f"Phonological awareness: {profile.phonological_awareness}")
print(f"Decoding: {profile.decoding}")
```

### 2. Task Scorers (`scorers.py`)

Individual scoring functions for each assessment task:

**Available Tasks:**

1. **Blending** - Synthesize phonemes into words
   ```python
   result = engine.administer_blending(
       audio_16k, 
       expected_word="cat",
       item_id="blend_001",
       response_time_ms=1500
   )
   ```

2. **Segmenting** - Break words into phonemes
   ```python
   result = engine.administer_segmenting(
       audio_16k,
       target_word="dog",
       item_id="seg_001",
       response_time_ms=2000
   )
   ```

3. **Letter-Sound** - Produce sound for a letter
   ```python
   result = engine.administer_letter_sound(
       audio_16k,
       letter="b",
       item_id="ls_001",
       response_time_ms=800
   )
   ```

4. **Sight Word** - Read high-frequency word
   ```python
   result = engine.administer_sight_word(
       audio_16k,
       word="the",
       item_id="sw_001",
       level=1,
       response_time_ms=500
   )
   ```

5. **Nonword Decoding** - Read pseudoword
   ```python
   result = engine.administer_nonword(
       audio_16k,
       nonword_text="blem",
       item_id="nw_001",
       response_time_ms=1200
   )
   ```

6. **Connected Text** - Read passage
   ```python
   result = engine.administer_connected_text(
       audio_16k,
       passage_text="The cat sat on the mat.",
       item_id="ct_001"
   )
   ```

7. **Fluency** - Timed passage reading with WPM
   ```python
   result = engine.administer_fluency(
       audio_16k,
       passage_text="The quick brown fox...",
       item_id="fl_001",
       grade_wpm_benchmark=90,
       long_pause_s=1.0
   )
   ```

### 3. Nonword Decoding (`nonword.py`)

Specialized logic for pseudoword assessment:

```python
from eris_assessment.nonword import score_nonword

result = score_nonword(
    audio_16k,
    nonword_text="blim",
    item_id="nw_005",
    response_time_ms=1500
)

# Returns phoneme-level comparison
print(result['phoneme_accuracy'])  # Proportion correct phonemes
print(result['is_correct'])        # Full word correct
```

### 4. SkillProfile (`types.py`)

Cumulative skill tracker:

```python
from eris_assessment.types import SkillProfile

profile = SkillProfile()

# Skills tracked:
# - phonological_awareness: List[dict]
# - letter_sound_knowledge: List[dict]
# - sight_word_recognition: List[dict]
# - decoding: List[dict]
# - connected_text: List[dict]
# - fluency: List[dict]

# Each skill contains results from administered items
profile.add(result)

# Compute aggregates
pa_correct = sum(1 for r in profile.phonological_awareness if r['is_correct'])
pa_total = len(profile.phonological_awareness)
pa_rate = pa_correct / pa_total if pa_total > 0 else 0
```

## Result Format

Each task returns a structured dict:

```python
{
    "item_id": str,                    # Unique item identifier
    "skill": str,                      # Skill category
    "is_correct": bool,                # Overall correctness
    "response_time_ms": int | None,    # Optional response time
    
    # Task-specific fields
    "expected": str,                   # Expected response
    "observed": str,                   # Child's response (transcript)
    "phoneme_accuracy": float,         # (nonword only)
    "wpm": float,                      # (fluency only)
    "long_pauses": int,                # (fluency only)
    ...
}
```

## Assessment Workflow

### Full Battery

```python
from eris_assessment import AssessmentEngine
import librosa

engine = AssessmentEngine()

# 1. Phonological Awareness
for item in blending_items:
    audio, _ = librosa.load(item['audio_path'], sr=16000)
    engine.administer_blending(audio, item['word'], item['id'])

for item in segmenting_items:
    audio, _ = librosa.load(item['audio_path'], sr=16000)
    engine.administer_segmenting(audio, item['word'], item['id'])

# 2. Letter-Sound Knowledge
for item in letter_items:
    audio, _ = librosa.load(item['audio_path'], sr=16000)
    engine.administer_letter_sound(audio, item['letter'], item['id'])

# 3. Decoding
for item in nonword_items:
    audio, _ = librosa.load(item['audio_path'], sr=16000)
    engine.administer_nonword(audio, item['nonword'], item['id'])

# 4. Sight Words
for item in sight_word_items:
    audio, _ = librosa.load(item['audio_path'], sr=16000)
    engine.administer_sight_word(audio, item['word'], item['id'], item['level'])

# 5. Connected Text
for passage in passages:
    audio, _ = librosa.load(passage['audio_path'], sr=16000)
    engine.administer_connected_text(audio, passage['text'], passage['id'])

# 6. Fluency
for passage in fluency_passages:
    audio, _ = librosa.load(passage['audio_path'], sr=16000)
    engine.administer_fluency(
        audio, 
        passage['text'], 
        passage['id'],
        grade_wpm_benchmark=passage['benchmark']
    )

# Generate report
profile = engine.profile
print(f"Phonological awareness: {len(profile.phonological_awareness)} items")
print(f"Decoding: {len(profile.decoding)} items")
print(f"Fluency: {len(profile.fluency)} items")
```

### Integration with Intervention

```python
from eris_assessment import AssessmentEngine
from eris_intervention import seed_learner_state_from_assessment

# Run assessment
engine = AssessmentEngine()
# ... administer tasks ...

# Seed intervention system
learner_state = seed_learner_state_from_assessment(engine.profile)

# learner_state now contains:
# - Initial skill levels
# - Error profile hints
# - Baseline for adaptation
```

## Skill Categories

| Skill | Task Type | Measures |
|-------|-----------|----------|
| **Phonological Awareness** | Blending, Segmenting | Phoneme manipulation |
| **Letter-Sound Knowledge** | Letter-Sound | Grapheme-phoneme mapping |
| **Sight Word Recognition** | Sight Word | High-frequency word automaticity |
| **Decoding** | Nonword | Phonological decoding of novel words |
| **Connected Text** | Connected Text | Passage-level accuracy |
| **Fluency** | Fluency | Reading rate (WPM), prosody |

## Fluency Metrics

The fluency scorer computes:

```python
{
    "wpm": float,                  # Words per minute
    "wcpm": float,                 # Words correct per minute
    "accuracy": float,             # Proportion correct words
    "long_pauses": int,            # Pauses >= long_pause_s
    "hesitations": int,            # Brief pauses
    "fluency_meets_benchmark": bool,
    ...
}
```

**Grade-level benchmarks** (ORF norms):
- Grade 1: ~60 WPM
- Grade 2: ~90 WPM  
- Grade 3: ~110 WPM
- Grade 4+: ~120-140 WPM

## Nonword Decoding

Pseudoword reading assesses pure decoding without lexical support:

```python
result = engine.administer_nonword(audio, "blurch", "nw_010")

print(result['expected'])           # /b l ɜr tʃ/
print(result['observed'])           # Child's phoneme sequence
print(result['phoneme_accuracy'])   # 0.75 (3/4 phonemes correct)
print(result['is_correct'])         # False (not all phonemes matched)
```

## Dependencies

**Uses:**
- `eris` module (for ASR and phoneme analysis)
- Standard Python libraries (no additional deps)

**System Requirements:**
- Same as `eris` module (eSpeak-NG, PyTorch)

## Current Limitations

1. **Audio-Based Only** - Cannot assess visual tasks (letter naming, word recognition cards)
2. **English Only** - en-US pronunciation norms
3. **No Adaptive Item Selection** - Items presented in fixed order
4. **Manual Audio Capture** - No built-in recording interface
5. **CPU Performance** - Inherits `eris` module's 4-6x real-time processing

## Testing

```bash
# Test with sample audio
python -c "
from eris_assessment import AssessmentEngine
import numpy as np

engine = AssessmentEngine()

# Synthetic audio (replace with real recording)
audio = np.random.randn(16000).astype(np.float32)

result = engine.administer_nonword(audio, 'blim', 'test_001')
print(f\"Result: {result['is_correct']}\")
"
```

## See Also

- **eris/** - Core detection engine for error analysis
- **eris_intervention/** - Adaptive intervention selection based on assessment
- **Root README.md** - Project overview

---

**Part of the ERIS project - AI-Assisted Adaptive Reading Support for children with dyslexia**
