# ERIS - AI-Assisted Adaptive Reading Support System

> Phoneme-level reading error detection for children with dyslexia  
> CPU-optimized • Production-ready Python package • No GPU required

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CPU Optimized](https://img.shields.io/badge/CPU-Optimized-green.svg)]()

## Assessment backend

The adaptive assessment module lives in [backend/](backend/README.md) (FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16).
Quick start: `cp .env.example .env && docker compose up -d db`, then see [backend/README.md](backend/README.md).
Project rules for contributors and Claude Code are in [CLAUDE.md](CLAUDE.md).

## What is ERIS?

ERIS analyzes children's reading by combining:
- **Word-level ASR** (Nemotron) - What was said: omissions, substitutions, insertions
- **Phoneme-level analysis** (Pasketti) - How it was said: phonological errors

The system provides **evidence-based assessment** with explicit confidence levels, designed for post-session analysis and adaptive learning interventions.

## Key Features

- **CPU-First Design** - No GPU required, runs on standard computers
- **Production Package** - Pip-installable, not notebook-dependent
- **Reasonable Performance** - 3-6x real-time on modern CPUs
- **Evidence-Based** - Distinguishes pronunciation variants from genuine errors
- **Confidence Scoring** - High/medium/low reliability for each detection
- **Easy Integration** - Simple Python API for applications

## Quick Start

### Installation

```bash
# Clone repository
git clone https://github.com/your-username/eris.git
cd eris

# Install system dependency (text-to-phoneme)
# Ubuntu/Debian:
sudo apt-get install espeak-ng

# macOS:
brew install espeak-ng

# Windows: Download from https://github.com/espeak-ng/espeak-ng/releases

# Install Python package
pip install -e .

# Optional: Install NeMo for full word+phone analysis
# (Without NeMo, assess() runs in phone-only mode)
pip install -e ".[full]"
```

**Note**: The basic install (`pip install -e .`) runs in phone-only mode. For full word-level error detection (omissions, substitutions, insertions), install the `[full]` extra which includes `nemo_toolkit[asr]`.

### Basic Usage

```python
from eris import set_cpu_threads, assess
import librosa

# 1. Optimize CPU (call once at startup)
set_cpu_threads()

# 2. Load audio
audio, sr = librosa.load("recording.wav", sr=16000, mono=True)
reference_text = "the cat sat on the mat"

# 3. Run assessment (models download automatically on first run)
result = assess(audio, reference_text, recording_id="test_001")

# 4. View results
print(f"Status: {result['status']}")
if result['summary']['wer'] is not None:
    print(f"Word Error Rate: {result['summary']['wer']:.2%}")
else:
    print("Word Error Rate: unavailable (phone-only mode)")
print(f"Errors found: {result['summary']['reportable_events']}")

# 5. Inspect candidate errors
for error in result['candidate_errors']:
    if error['type'].startswith('phonological'):
        print(f"  {error['word']}: {error['expected']} → {error['observed']}")
        print(f"    Reliability: {error['reliability']}")
```

**Output:**
```
Status: final
Word Error Rate: 0.00%
Errors found: 3
  cat: k → t
    Reliability: high
  sat: t → d
    Reliability: medium
```

## Performance

Expected CPU performance on modern processors (Intel i5/i7, AMD Ryzen 5/7):

| Component | Real-Time Factor | Example |
|-----------|------------------|---------|
| Pasketti (phonemes) | 3-5x | 5s audio → 15-25s |
| Nemotron (words) | 1-2x | 5s audio → 5-10s |
| **Combined** | **4-6x** | **5s audio → 20-30s** |

*Real-time factor = processing time / audio duration*

### Test Performance

Test with real audio to verify everything works.

## Documentation

| Document | Description |
|----------|-------------|
| [QUICKSTART.md](QUICKSTART.md) | 5-minute getting started guide |
| [notebooks/MIGRATION_GUIDE.md](notebooks/MIGRATION_GUIDE.md) | Update existing notebooks |
| [notebooks/example_usage.ipynb](notebooks/example_usage.ipynb) | Detailed API examples |

## Architecture

### Package Structure

```
eris/
├── __init__.py          # Main API
├── service.py           # Integration layer
├── models.py            # Singleton model loaders
├── phone_branch.py      # Pasketti phoneme analysis
├── pipeline.py          # Word + phone fusion
├── classifier.py        # Error classification
└── utils.py             # Core utilities (alignment, eSpeak, etc.)
```

### Data Flow

```
Audio Input (16kHz mono)
    ↓
ERISSegmentPipeline
    ├→ Word Branch (Nemotron ASR)
    │   └→ What was said: transcript, word times, omissions, substitutions
    │
    └→ Phone Branch (Pasketti + eSpeak)
        └→ How it was said: expected vs observed phonemes
    ↓
Fusion Layer
    └→ Combine evidence, assess reliability, filter false positives
    ↓
Result: {
    word_events,      # Correct/substituted/omitted
    candidate_errors, # Phonological + word-level
    summary,          # WER, counts, statistics
    timing            # Processing time, real-time factor
}
```

## Key Concepts

### Evidence-Based Classification

ERIS distinguishes between:

1. **Genuine Errors** - Actual reading difficulties
2. **Pronunciation Variants** - Dialectal differences, connected speech (e.g., "cat" → /kæt/ or /kət/)
3. **Model Artifacts** - System representation mismatches

**Example:** Adult speech shows "error rate" of 40% before classification, <5% after applying reduction rules.

### Confidence Levels

Each detection includes reliability:
- **High**: Both ASR and phoneme model agree, good timing
- **Medium**: Some disagreement or near-miss word
- **Low**: Significant disagreement or poor timing alignment

### Phone Error Classification

Automatically filters out:
- Vowel reduction (unstressed "a" → schwa)
- Connected speech (d-deletion, flapping, cot-caught merger)
- Notation differences (r vs ɹ, IPA variants)
- Function word variation ("a" = /eɪ/ or /ə/)
- Diphthong off-glides

Still detects:
- Consonant substitutions (k→t, f→v)
- Final consonant deletion
- Vowel substitutions in stressed syllables
- Affrication, stopping of fricatives

## API Reference

### Main Functions

```python
from eris import assess, assess_phone_only, start_session

# Full assessment (word + phone)
assess(audio_16k, reference_text, recording_id)

# Phone-only (3x faster, no word ASR)
assess_phone_only(audio_16k, reference_text, recording_id)

# Multi-segment session with deadline
session = start_session(deadline_s=3.0)
result = session.process_segment(seg_id, audio, text)
```

### CPU Optimization

```python
from eris import set_cpu_threads, get_device_info

# Optimize CPU threads (call once at startup)
set_cpu_threads()  # Auto-detects physical cores

# Check hardware
info = get_device_info()
print(f"Device: {info['device_name']}")
print(f"Threads: {info['cpu_cores']}")
```

### GPU Usage (Optional)

```python
import os

# Set before importing eris
os.environ["ERIS_DEVICE"] = "cuda"

from eris import assess
# Now uses GPU
```

## Repository Contents

```
Eris/
├── eris/                      # Main package
├── notebooks/                 # Examples and research notebooks
├── requirements.txt           # Dependencies
├── setup.py                   # Installation config
├── README.md                  # This file
└── QUICKSTART.md             # Quick start guide
```

## Testing

### Test with LibriSpeech (Adult Speech Baseline)
```python
from datasets import load_dataset
from eris import assess_phone_only
import numpy as np

ds = load_dataset("librispeech_asr", "clean", split="test", streaming=True)
example = next(iter(ds))

audio = np.array(example["audio"]["array"], dtype=np.float32)
result = assess_phone_only(audio, example["text"], example["id"])

# Adult speech should have <5% error rate after reduction handling
print(f"Error rate: {result['summary']['error_rate_after_reduction_handling']:.2%}")
```

## Use Cases

### Post-Session Assessment
Analyze completed reading sessions to identify:
- Persistent phonological patterns
- Word-level difficulties
- Reading fluency metrics

### Adaptive Learning
Use evidence to:
- Select appropriate passage difficulty
- Focus intervention on specific phoneme pairs
- Track progress over time

### Research
Build learner profiles:
- Phone pair frequencies
- Error patterns vs adult baseline
- Confidence-weighted metrics

## Current Limitations

1. **CPU Performance** - 4-6x real-time (use segments <1s for live intervention)
2. **Adult Speech Optimized** - Validated on adult LibriSpeech, needs child-speech tuning
3. **Post-Session Focus** - Not real-time streaming (yet)
4. **English Only** - Currently supports en-US pronunciation
5. **No Visual Analysis** - Cannot detect visual reversals (b/d) from audio alone
6. **Not Clinical** - Assessment tool, not a diagnostic instrument

## Technical Details

### Models Used

| Model | Purpose | Size | License |
|-------|---------|------|---------|
| [Pasketti](https://huggingface.co/drivendata/pasketti-phonetic) | Phoneme recognition | ~300MB | Apache 2.0 |
| [Nemotron](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) | Word ASR | ~250MB | NVIDIA License |
| eSpeak-NG | Expected pronunciation | System package | GPL v3 |

### Dependencies

- Python 3.8+
- PyTorch (CPU)
- Transformers 4.57.6
- librosa, soundfile
- NeMo Toolkit (optional, for Nemotron)
- eSpeak-NG (system package)

See [requirements.txt](requirements.txt) for complete list.

## Contributing

Contributions welcome! Areas of interest:
- Child speech acoustic models
- Additional language support
- Real-time streaming
- Performance optimization
- Clinical validation

## License

[Add license information - e.g., MIT License]

## Acknowledgments

- **Pasketti** - DrivenData phoneme recognition model
- **Nemotron** - NVIDIA streaming ASR
- **eSpeak-NG** - Open source text-to-speech
- **LibriSpeech** - Adult speech baseline validation

## Support

- Check [QUICKSTART.md](QUICKSTART.md) for getting started and common issues
- Report bugs via GitHub Issues
- Contact: [your-email@example.com]

## Citation

If you use ERIS in your research, please cite:

```bibtex
@software{eris2024,
  title = {ERIS: AI-Assisted Adaptive Reading Support System},
  author = {Your Name},
  year = {2024},
  url = {https://github.com/your-username/eris}
}
```

---

**Made with care for children with dyslexia**
