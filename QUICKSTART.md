# ERIS Quick Start Guide

Get started with ERIS reading assessment in 5 minutes.

## Installation

### 1. Install System Dependencies

**eSpeak-NG** (text-to-phoneme):
```bash
# Ubuntu/Debian
sudo apt-get install espeak-ng

# macOS
brew install espeak-ng

# Windows
# Download from: https://github.com/espeak-ng/espeak-ng/releases
```

### 2. Install Python Package

```bash
# Clone repository
git clone <repository-url>
cd Eris-AI-Assisted-Adaptive-Reading-Support-System-for-Children-with-Dyslexia

# Install in development mode (recommended)
pip install -e .

# Or install from requirements.txt
pip install -r requirements.txt
```

### 3. Optional: Install Nemotron (for word-level ASR)

```bash
# Requires CUDA for GPU acceleration
pip install nemo_toolkit[asr]
```

## Basic Usage

### CPU Optimization (Recommended First Step)

ERIS defaults to CPU for compatibility. For better performance, optimize thread usage:

```python
from eris import set_cpu_threads, get_device_info

# Check your hardware
info = get_device_info()
print(f"Device: {info['device_name']}")
print(f"Recommended: {info['recommended_device']}")

# Optimize CPU threads (call once at startup)
set_cpu_threads()  # Uses all physical cores
# Or specify: set_cpu_threads(4)
```

### Simple Assessment

```python
from eris import assess
import librosa

# Load audio file (16kHz mono)
audio, sr = librosa.load("recording.wav", sr=16000, mono=True)

# Reference text the child was expected to read
reference_text = "the cat sat on the mat"

# Run assessment (downloads models on first run)
result = assess(audio, reference_text, recording_id="test_001")

# View results
print(f"Status: {result['status']}")
print(f"WER: {result['summary']['wer']}")
print(f"Candidate errors: {result['summary']['reportable_events']}")

# Inspect errors
for error in result['candidate_errors']:
    print(f"{error['type']}: {error}")
```

### Phone-Only Analysis (Faster)

```python
from eris import assess_phone_only

# Only run phoneme analysis (no word-level ASR)
result = assess_phone_only(
    audio,
    reference_text,
    recording_id="test_001",
    save_report=True,  # Save JSON to disk
    verbose=True       # Print summary
)

print(result['summary'])
```

### Multi-Segment Session

```python
from eris import start_session

# Create session with 3-second processing deadline
session = start_session(deadline_s=3.0)

# Process segments
for i, (audio_chunk, text_chunk) in enumerate(reading_segments):
    result = session.process_segment(
        segment_id=f"seg_{i}",
        audio_16k=audio_chunk,
        reference_text=text_chunk
    )
    
    # Check if we met the deadline
    if not result['deadline']['met']:
        print(f"Warning: segment {i} exceeded deadline")
    
    # Process errors for intervention
    for error in result['candidate_errors']:
        if error['review_required']:
            # Trigger intervention...
            pass

# View accumulated profile
print(f"Total segments: {session.profile['segments']}")
print(f"Missed deadlines: {session.profile['missed_deadlines']}")
```

## Understanding Results

### Result Structure

```python
{
    "segment_id": "test_001",
    "status": "final",  # or "degraded", "failed"
    "reference_text": "the cat sat on the mat",
    
    # Word-level analysis
    "word_events": [
        {
            "word_index": 0,
            "word": "the",
            "status": "correct",  # or "substituted", "omitted"
            "heard": "the",
            "start": 0.5,
            "end": 0.8
        }
    ],
    
    # Errors requiring review
    "candidate_errors": [
        {
            "type": "phonological_substitution",
            "word": "cat",
            "word_index": 1,
            "expected": "k",
            "observed": "t",
            "reliability": "high",  # or "medium", "low"
            "review_required": true
        }
    ],
    
    # Summary statistics
    "summary": {
        "reference_words": 6,
        "wer": 0.0,
        "words_correct": 6,
        "words_substituted": 0,
        "words_omitted": 0,
        "phone_candidates_reported": 1,
        "reportable_events": 1
    },
    
    # Performance timing
    "timing": {
        "total_s": 2.5,
        "real_time_factor": 0.5  # (2.5s processing / 5s audio)
    }
}
```

### Error Types

- **phonological_substitution**: Wrong sound (e.g., "k" → "t")
- **phonological_omission**: Missing sound (e.g., final consonant dropped)
- **word_substitution**: Wrong word (e.g., "cat" → "hat")
- **omission**: Skipped word
- **repetition**: Word repeated
- **insertion**: Extra word added
- **long_pause**: Significant hesitation

### Reliability Levels

- **high**: Both ASR and phoneme model agree, good timing alignment
- **medium**: Some disagreement or near-miss word substitution
- **low**: Significant disagreement or poor timing alignment

## Testing

### Verify Installation

```bash
python test_package.py
```

Expected output:
```
============================================================
ERIS Package Structure Test
============================================================
✓ Imports: PASS
✓ Structure: PASS
✓ Documentation: PASS
✓ API Signatures: PASS
============================================================
```

### Test with LibriSpeech (Adult Speech Baseline)

```python
from datasets import load_dataset
from eris import assess_phone_only
import numpy as np

# Load clean adult speech
ds = load_dataset("librispeech_asr", "clean", split="test", streaming=True)
example = next(iter(ds))

audio = np.array(example["audio"]["array"], dtype=np.float32)
text = example["text"]

result = assess_phone_only(audio, text, example["id"])

# Adult speech should have very low error rate after reduction handling
error_rate = result['summary']['error_rate_after_reduction_handling']
print(f"Adult speech error rate: {error_rate:.2%}")
# Expected: < 5%
```

## Examples

See `notebooks/example_usage.ipynb` for:
- Loading audio files
- Batch processing
- Custom configuration
- Result visualization
- Integration patterns

## Migration from Notebooks

If you have existing notebooks using the old structure:

1. Read `notebooks/MIGRATION_GUIDE.md`
2. Update imports from notebook cells to package imports
3. Replace model loading with `from eris.models import load_pasketti`
4. Replace function definitions with `from eris import assess`

## Troubleshooting

### Import Error
```
ModuleNotFoundError: No module named 'eris'
```
**Solution**: Make sure you're in the repository root and ran `pip install -e .`

### eSpeak Not Found
```
FileNotFoundError: espeak-ng not found
```
**Solution**: Install espeak-ng system package (see Installation above)

### CUDA Out of Memory
```
RuntimeError: CUDA out of memory
```
**Solution**: ERIS uses CPU by default. This shouldn't occur unless you explicitly enabled GPU.

### Slow Processing on CPU

Expected CPU performance (modern CPU):
- **Pasketti phoneme model**: ~3-5x real-time (5s audio = 15-25s processing)
- **Nemotron word ASR**: ~1-2x real-time (5s audio = 5-10s processing)

**To optimize CPU performance:**
```python
from eris import set_cpu_threads

# Call once at startup (before loading models)
set_cpu_threads()

# Then use normally
from eris import assess
result = assess(audio, text, "test")
```

**For GPU acceleration** (if you have CUDA):
```python
import os
os.environ["ERIS_DEVICE"] = "cuda"

# Must set BEFORE importing eris
from eris import assess
```
## Performance Expectations

Expected CPU performance on modern processors (Intel i5/i7, AMD Ryzen 5/7):

| Component | Real-Time Factor | Example |
|-----------|------------------|---------|
| Pasketti (phonemes) | 3-5x | 5s audio = 15-25s processing |
| Nemotron (words) | 1-2x | 5s audio = 5-10s processing |
| Combined pipeline | 4-6x | 5s audio = 20-30s processing |

*Real-time factor = processing time / audio duration*

First call is slow because models are downloaded (~500MB total). Subsequent calls are fast because models stay cached in memory.

## Next Steps

- Check `notebooks/example_usage.ipynb` for full examples
- Read `README.md` for project overview and architecture
- See `notebooks/MIGRATION_GUIDE.md` to update old notebooks

## Support

For issues, questions, or contributions:
1. Check existing documentation
2. Run `python test_package.py` to verify installation
3. Open an issue with error logs and system info

## License

[Add license information]

## Citation

[Add citation information if publishing research]
