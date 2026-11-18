# ERIS Six-Category Classification Logic

## Overview

The ERIS classification system detects six types of reading errors from audio + reference text:

1. **phonological_substitution** - Phone-level sound substitutions (e.g., /t/ → /k/)
2. **phonological_omission** - Phone-level deletions (e.g., /t/ → [blank])
3. **omission** - Word-level omissions (expected word not spoken)
4. **repetition** - Word repeated in transcript  
5. **visual_reversal** - Letter confusion due to visual similarity (b↔d, p↔q, was↔saw)
6. **whole_word_guessing** - Same first letter/length, no evidence of sounding-out
7. **hesitation** - Pause before word exceeding threshold

Additionally detected but not classified as errors:
- **insertion** - Extra word not in reference (not repetition)
- **word_substitution** - Word substituted without specific pattern (fallback category)

---

## Category Definitions & Detection Rules

### 1. Phonological Substitution

**Definition**: One phone sound replaced by another (e.g., /t/ → /k/ in "cat" → "cak").

**Detection**:
- Phone-level forced alignment shows expected ≠ predicted
- Expected phone probability < 0.05 (model didn't predict it)
- Predicted phone probability > 0.60 (model confident)
- NOT caught by reduction/merger rules

**Evidence Required**:
- Phone-level CTC alignment
- Probability scores

**Example**:
```python
{
    "type": "phonological_substitution",
    "word": "cat",
    "word_index": 2,
    "expected": "t",
    "observed": "k",
    "expected_confidence": 0.15,
    "observed_confidence": 0.85,
    "start": 1.2,
    "end": 1.3,
    "reliability": "high",
    "review_required": False
}
```

---

### 2. Phonological Omission

**Definition**: Expected phone deleted/not produced (e.g., final /t/ in "cat" → "ca").

**Detection**:
- Phone-level forced alignment shows predicted = BLANK
- Model confident in blank prediction (prob > 0.60)
- NOT a known elision context (e.g., final stop before consonant)

**Evidence Required**:
- Phone-level CTC alignment
- Blank token detection

**Sentinel**: `observed` field is `None` (not the string `"<blank>"`)

**Example**:
```python
{
    "type": "phonological_omission",
    "word": "cat",
    "word_index": 2,
    "expected": "t",
    "observed": None,  # None sentinel
    "expected_confidence": 0.10,
    "observed_confidence": 0.90,
    "start": 1.2,
    "end": 1.3,
    "reliability": "high",
    "review_required": True
}
```

---

### 3. Omission (Word-Level)

**Definition**: Expected reference word not found in ASR transcript.

**Detection**:
- Word-level alignment shows "del" operation
- Reference word has no corresponding heard word

**Evidence Required**:
- Word-level ASR transcript
- Word alignment

**Limitation**: Phone-only mode cannot detect word-level omissions.

**Example**:
```python
{
    "type": "omission",
    "word": "the",
    "word_index": 1,
    "evidence": ["asr"],
    "reliability": "medium",
    "review_required": True,
    "note": "reference word not found in ASR output"
}
```

---

### 4. Repetition

**Definition**: Word appears multiple times consecutively in transcript.

**Detection**:
- Word-level alignment shows "ins" operation
- Heard word identical to previous OR next heard word

**Evidence Required**:
- Word-level ASR transcript
- Word alignment

**Example**:
```python
{
    "type": "repetition",
    "heard": "the",
    "after_word_index": 0,
    "start": 0.5,
    "end": 0.7,
    "evidence": ["asr"],
    "reliability": "medium",
    "review_required": True,
    "note": "word repeated in transcript"
}
```

---

### 5. Visual Reversal **[PRIORITY]**

**Definition**: Letter confusion due to visual similarity (mirror images/rotations).

**Known Pairs**:
- Letters: b↔d, p↔q
- Words: was↔saw, on↔no

**Detection Hierarchy**:

1. **High Confidence**: Known word pair (was/saw)
2. **Medium Confidence**: Single letter reversal with phone evidence
3. **Low Confidence**: Single letter reversal without phone evidence

**Detection Logic**:
```python
if (expected_word, heard_word) in KNOWN_WORD_PAIRS:
    confidence = "high"
elif single_letter_difference and letter_pair in REVERSAL_PAIRS:
    if phone_evidence_available:
        confidence = "medium"
    else:
        confidence = "low"
else:
    not_a_reversal
```

**Critical Distinction**: 
- **Visual reversal** = orthographic confusion (letters b/d on page)
- **Phonological /b/↔/d/** = auditory confusion (sounds in speech)

These are DIFFERENT processes. Detection requires LETTER-level evidence, not just phone substitution.

**Safeguards**:
- Don't auto-classify every /b/→/d/ phone substitution as visual reversal
- Require orthographic pattern in written form
- Mark ambiguous cases for review

**Example**:
```python
{
    "type": "visual_reversal",
    "word": "bad",
    "word_index": 3,
    "heard": "dad",
    "similarity": 0.67,
    "reversal_confidence": "medium",
    "start": 1.5,
    "end": 1.8,
    "evidence": ["asr", "orthographic"],
    "reliability": "medium",
    "review_required": True,
    "note": "single_letter_reversal_b→d_at_position_0"
}
```

---

### 6. Whole-Word Guessing **[PRIORITY]**

**Definition**: Child guesses word from visual features (first letter, length) without phonological decoding.

**Requirements** (BOTH must be true):
1. **Orthographic similarity**:
   - Same first letter OR similar length (±2 letters)
2. **Low decoding evidence**:
   - < 50% of phones decoded correctly
   - First 2-3 phones NOT decoded correctly

**Detection Logic**:
```python
if no_phone_evidence:
    cannot_confirm_guessing  # Missing evidence ≠ no decoding
elif same_first_letter and similar_length and < 30% phones correct:
    confidence = "medium"
elif same_first_letter and < 20% phones correct:
    confidence = "low"
elif >50% phones correct:
    not_guessing  # Too much decoding evidence
elif first_2_phones_correct:
    not_guessing  # Initial decoding suggests phonological error
else:
    insufficient_evidence
```

**Safeguards**:
- Don't classify without phone evidence
- Don't classify if phones show clear decoding
- Conservative thresholds (50% correct = NOT guessing)
- Mark all guessing detections for review

**Examples**:

**Positive Case** (house → horse):
```python
{
    "type": "whole_word_guessing",
    "word": "house",
    "word_index": 5,
    "heard": "horse",
    "similarity": 0.73,
    "guessing_confidence": "medium",
    "phones_decoded": 1,  # Only /h/ correct
    "total_phones": 4,
    "start": 2.1,
    "end": 2.4,
    "evidence": ["asr", "pasketti", "orthographic"],
    "reliability": "medium",
    "review_required": True,
    "note": "shared_initial_similar_length_low_decoding_1/4"
}
```

**Negative Case** (cat → cap):
```python
# NOT classified as guessing because first 2 phones correct
# Instead: phonological_substitution /t/→/p/
```

---

### 7. Hesitation

**Definition**: Pause before word exceeding configured threshold.

**Detection**:
- Word-level ASR provides inter-word timing
- `pause_before_s` >= `long_pause_s` threshold (default 1.0s)

**Evidence Required**:
- Word timestamps from ASR

**Example**:
```python
{
    "type": "hesitation",
    "word": "difficult",
    "word_index": 4,
    "duration_s": 1.5,
    "start": 2.0,
    "evidence": ["asr"],
    "reliability": "medium",
    "review_required": False,  # Objective measurement
    "note": "pause of 1.50s before word (threshold: 1.0s)"
}
```

---

## Confidence Gating

All classifications use explicit confidence thresholds:

### Phone-Level Thresholds
```python
LOW_EXPECTED_PROB = 0.05   # Phone alignment unreliable below this
HIGH_PREDICTED_PROB = 0.60 # Model confident above this
```

### Word-Level Thresholds
```python
near_miss_similarity = 0.6      # Word similarity (difflib ratio)
low_asr_confidence = 0.5        # ASR unreliable below this
timing_tolerance_s = 0.5        # ASR/Pasketti timing agreement
```

### Guessing Detection Thresholds
```python
guessing_length_tolerance = 2        # ±2 letters for "similar length"
guessing_max_correct_ratio = 0.5     # >50% correct = NOT guessing
```

### Hesitation Threshold
```python
long_pause_s = 1.0  # Pause duration to classify as hesitation
```

---

## Double-Counting Prevention

**Hierarchy** (checked in this order):

1. **Visual reversal** → suppress constituent phone errors
2. **Whole-word guessing** → suppress constituent phone errors  
3. **Word substitution** + phone errors (default)

**Rule**: When a word-level pattern explains the substitution, constituent phone mismatches are moved to `suppressed_phone_candidates` with a reason.

**Example**:
```python
# house → horse detected as guessing
{
    "type": "whole_word_guessing",
    "word": "house",
    "phones_decoded": 1,
    "total_phones": 4,
    # ...
}

# Constituent phone errors suppressed:
suppressed_phone_candidates = [
    {
        "expected": "aʊ",
        "observed": "ɔ",
        "suppressed_reason": "word_classified_as_guessing"
    },
    # ...
]
```

---

## Evidence Requirements by Category

| Category | Word ASR | Phone Branch | Orthographic | Notes |
|----------|----------|--------------|--------------|-------|
| phonological_substitution | Optional | **Required** | No | Phone branch always runs |
| phonological_omission | Optional | **Required** | No | Phone branch always runs |
| omission | **Required** | Optional | No | Phone-only mode: unavailable |
| repetition | **Required** | Optional | No | Phone-only mode: unavailable |
| visual_reversal | **Required** | Helpful | **Required** | Need letter-level evidence |
| whole_word_guessing | **Required** | **Required** | **Required** | Need all three sources |
| hesitation | **Required** | No | No | Phone-only mode: unavailable |

---

## Phone-Only Mode Limitations

When NeMo is not installed (`pip install -e .` without `[full]`):

✅ **Available**:
- phonological_substitution
- phonological_omission

❌ **Unavailable**:
- omission (word-level)
- repetition
- hesitation

⚠️ **Degraded**:
- visual_reversal (no word substitution to analyze)
- whole_word_guessing (no word substitution to analyze)

**Recommendation**: Install full package for complete classification:
```bash
pip install -e ".[full]"
```

---

## Reduction & Merger Handling

The classifier preserves existing phonological reduction handling to avoid false positives:

### Static Reductions (Always Tolerated)
- **Vowel mergers**: ə↔ɐ, ɔ↔ɑ (cot-caught), ə↔ɪ (weak vowels)
- **Notation equivalents**: r↔ɚ, ɪ↔i, ɔ↔o
- **Weak form vowels**: æ→ə (function word "a"), ʌ→ə ("but")
- **Consonant lenitions**: d↔t (flapping)

### Context-Dependent Reductions
- **Final stop elision**: /t/, /d/ deleted before consonant ("last night")
- **Diphthong off-glides**: ɪ, ʊ after vowels not emitted
- **Syllabic consonants**: schwa absorbed into /l/, /n/, /m/

### Function Word Variation
- Words like "a", "the", "to" have strong/weak forms
- Phone mismatches inside function words NOT reported as errors

### Confidence-Based Fallback
If expected_prob < 0.05 AND predicted_prob > 0.60 AND plausible_reduction:
- Category: `expected_reduction_low_confidence`
- Not included in `candidate_errors`

---

## Configuration

All thresholds are configurable via pipeline config:

```python
from eris import get_pipeline

pipeline = get_pipeline()

# Adjust thresholds
pipeline.cfg["long_pause_s"] = 1.5  # More conservative hesitation
pipeline.cfg["guessing_max_correct_ratio"] = 0.3  # Stricter guessing detection
pipeline.cfg["near_miss_similarity"] = 0.7  # Tighter near-miss threshold

result = pipeline.run(audio, text, "segment_001")
```

---

## Limitations & Future Work

### Current Limitations

1. **Visual reversal detection**:
   - Cannot definitively distinguish visual vs. phonological b/d confusion
   - No interaction data (letter taps, gaze tracking)
   - Conservative detector to avoid over-classification

2. **Whole-word guessing detection**:
   - Cannot prove "no decoding" from absence of evidence
   - Missing phone evidence → cannot classify
   - Child may sub-vocalize without detectable audio

3. **Phone-only mode**:
   - Only 2 of 7 categories available without word ASR
   - No word-level omissions, repetitions, or hesitations

### Missing Evidence

- Letter selection interaction data
- Eye tracking / gaze patterns
- Reading speed per word
- Explicit self-correction attempts
- Touch coordinates on screen

### Future Enhancements

- Integrate interaction data when available
- Add reading speed analysis
- Detect self-correction patterns
- Multi-modal evidence fusion
- Longitudinal progress tracking

---

## Output Schema

All candidate errors follow this schema:

```python
{
    "type": str,  # One of 7 categories
    "word": str,  # Expected word (if word-level)
    "word_index": int,  # Position in reference text
    "expected": str,  # Expected phone (if phone-level)
    "observed": str | None,  # Observed phone (None for omissions)
    "heard": str,  # Recognized word (if word-level)
    "start": float,  # Timestamp start (seconds)
    "end": float,  # Timestamp end (seconds)
    "evidence": list[str],  # ["asr", "pasketti", "orthographic"]
    "reliability": str,  # "high" | "medium" | "low"
    "review_required": bool,  # Needs human review?
    "note": str,  # Classification reason
    # Category-specific fields:
    "duration_s": float,  # For hesitation
    "reversal_confidence": str,  # For visual_reversal
    "guessing_confidence": str,  # For whole_word_guessing
    "phones_decoded": int,  # For whole_word_guessing
    "total_phones": int,  # For whole_word_guessing
}
```

---

## References

- Phone classification: `eris/classifier.py`
- Word+phone fusion: `eris/pipeline.py`
- Configuration: `DEFAULT_CFG` in `pipeline.py`
- Tests: `tests/test_six_categories.py`

**Documentation Version**: 1.0  
**Last Updated**: 2024  
**Classification Version**: 6.0
