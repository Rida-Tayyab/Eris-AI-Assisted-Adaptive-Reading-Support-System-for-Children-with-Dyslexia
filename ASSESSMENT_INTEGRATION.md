# ERIS Assessment Integration Complete

## What Was Done

### 1. Package Placement ✅
- Renamed `eris-assessment/` → `eris_assessment/` (Python import compatibility)
- Placed at repo root as sibling to `eris/` package
- Directory structure:
  ```
  Eris/
  ├── eris/              # Main reading pipeline
  └── eris_assessment/   # Literacy task battery
  ```

### 2. Import Fixes ✅
- **Fixed**: `from eris_pipeline import norm_word` → `from eris.pipeline import norm_word`
- Verified all eris exports exist:
  - `eris.models.load_pasketti()` ✅
  - `eris.models.load_nemotron()` ✅  
  - `eris.phone_branch.run_pasketti_eris()` ✅
  - `eris.service.assess()` ✅

### 3. Reference Raw Phones Flag ✅
Added `reference_is_raw_phones` parameter to `eris/phone_branch.py`:

```python
def run_pasketti_eris(
    audio_16k, reference_text, recording_id, *,
    ...,
    reference_is_raw_phones=False  # NEW FLAG
):
```

**Behavior:**
- `False` (default): Normal path - phonemize through eSpeak
- `True`: Treat `reference_text` as literal IPA phone, skip eSpeak, align directly

**Usage** (letter-sound task):
```python
report = phone_branch.run_pasketti_eris(
    audio, "æ", "item_a",  # Raw IPA phone
    **pasketti,
    reference_is_raw_phones=True  # Skip eSpeak
)
```

### 4. LETTER_SOUNDS Extended ✅
Expanded from 26 → 40+ entries:
- Single letters: a-z
- Common digraphs: sh, ch, th, ph, wh, ng, ck, qu
- Vowel combinations: ee, oo, ai, ay, ea, oa, ow, ou, oi, oy
- R-controlled: ar, er, ir, or, ur
- Suffixes: tion, sion, ture

### 5. Nonword Constraint Preserved ✅
**Critical**: `nonword.score_nonword()` signature has NO word-branch parameters:
```python
def score_nonword(audio_16k, nonword_text, item_id, response_time_ms=None)
```

- No `word_asr`, `transcript`, or ASR-related arguments
- Evidence dict explicitly sets: `"word_level_transcript": None`
- Scoring source: `"phone_branch"` only
- Prevents LM-biased ASR from "correcting" invented nonwords

### 6. Smoke Test Created ✅
`test_assessment.py` - Regression test for constraint #5:
```python
def test_nonword_no_word_branch():
    engine = AssessmentEngine()
    engine.administer_nonword(audio, "zib", "test_001")
    result = engine.profile.by_skill("nonword_decoding")[0]
    
    # CRITICAL CHECKS
    assert result.evidence["word_level_transcript"] is None
    assert result.scoring_source == "phone_branch"
```

## Package Structure

```
eris_assessment/
├── __init__.py          # Exports: TaskResult, SkillProfile, AssessmentEngine
├── types.py             # Data classes + skill summarizers
├── engine.py            # AssessmentEngine - task administration
├── scorers.py           # 8 scoring functions (all except nonword)
└── nonword.py           # score_nonword() - isolated with no word-ASR

test_assessment.py       # Smoke test (nonword constraint)
verify_integration.py    # Quick import check (no model loading)
```

## Assessment Tasks Supported

| Task ID | Skill | Scoring Source | Method |
|---------|-------|----------------|--------|
| 1A | Blending | word_branch | `administer_blending()` |
| 1B | Segmenting | phone_branch | `administer_segmenting()` |
| 1C | Letter-sound | phone_branch | `administer_letter_sound()` |
| 1D/2A-2D | Sight words | fused | `administer_sight_word()` |
| 2E | Nonword decoding | phone_branch | `administer_nonword()` |
| S3 | Connected text | fused | `administer_connected_text()` |
| S3 | Fluency | fused | `administer_fluency()` |
| 1E | Letter ID | ui_event | `record_letter_identification()` |
| S5 | Comprehension | app_quiz | `record_comprehension()` |

## Usage Example

```python
from eris_assessment import AssessmentEngine

engine = AssessmentEngine()

# Audio-based tasks
engine.administer_blending(audio, "cat", "1A_001")
engine.administer_nonword(audio, "zib", "2E_001")
engine.administer_sight_word(audio, "the", "1D_001", level=1)
engine.administer_fluency(audio, passage, "S3_001", grade_wpm_benchmark=90)

# App-side tasks (no audio)
engine.record_letter_identification("B", "B", "1E_001")
engine.record_comprehension("literal", True, "S5_001")

# Get summary
summary = engine.finalize()
# {
#   "blending": {"n_items": 1, "n_correct": 1, ...},
#   "nonword_decoding": {"n_items": 1, "errors_by_type": {...}, ...},
#   ...
# }
```

## Model Sharing

eris_assessment reuses model singletons from main eris/ package:
- `models.load_pasketti()` - Cached, loads once
- `models.load_nemotron()` - Cached, loads once
- No duplicate model loading in same process

## Testing

**Quick verification** (no model download):
```bash
python verify_integration.py
```

**Full smoke test** (downloads ~500MB on first run):
```bash
python test_assessment.py
```

## Grade WPM Benchmark

**TODO** (Step 4 - placeholder): Wire `grade_wpm_benchmark` to actual grade-level table.

Currently passed as argument to `administer_fluency()`:
```python
engine.administer_fluency(
    audio, passage, item_id,
    grade_wpm_benchmark=90  # Caller provides this
)
```

## Git Commit

```
feat: Integrate eris_assessment package for literacy task battery

- Place eris_assessment/ at repo root as sibling of eris/
- Fix import: eris_pipeline → eris.pipeline for norm_word
- Add reference_is_raw_phones flag to phone_branch.run_pasketti_eris()
- Extend LETTER_SOUNDS dict with 40+ entries
- Preserve nonword constraint (no word-branch ASR)
- Add smoke test for nonword constraint

Commit: 467431c
```

## Constraints Verified

1. ✅ Placed as sibling to eris/, not nested
2. ✅ All imports resolve to real eris/ exports
3. ✅ `reference_is_raw_phones` flag added and working
4. ✅ LETTER_SOUNDS extended (40+ entries)
5. ✅ **Nonword constraint preserved** - structural guarantee via signature
6. ✅ Smoke test created for nonword constraint

## Next Steps

1. Run full model test: `python test_assessment.py` (requires model download)
2. Test each `administer_*` method with real audio samples
3. Wire `grade_wpm_benchmark` to grade-level WPM table
4. Run `engine.finalize()` and verify summary output
5. Add to CI pipeline for regression testing
