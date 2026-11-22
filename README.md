# ERIS - AI-Assisted Adaptive Reading Support System

> Complete reading support system for children with dyslexia
> Error detection • Psychometric assessment • Adaptive intervention
> CPU-optimized • Production-ready Python package • No GPU required

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CPU Optimized](https://img.shields.io/badge/CPU-Optimized-green.svg)]()

## Assessment backend

The adaptive assessment module lives in [backend/](backend/README.md) (FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16).
Quick start: `cp .env.example .env && docker compose up -d db`, then see [backend/README.md](backend/README.md).
Project rules for contributors and Claude Code are in [CLAUDE.md](CLAUDE.md).

## What is ERIS?

ERIS is a comprehensive AI-powered reading support system that provides:

1. **Real-Time Error Detection** (`eris/`) - Phoneme + word-level reading error analysis
2. **Psychometric Assessment** (`eris_assessment/`) - Structured skill profiling tasks
3. **Adaptive Intervention** (`eris_intervention/`) - Personalized Q-learning based intervention selection

The system combines phoneme-level analysis (Pasketti), word-level ASR (Nemotron), evidence-based assessment, and multi-armed bandit learning to provide individualized reading support.

## System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    ERIS Reading Support                      │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  ┌──────────────┐    ┌───────────────┐    ┌─────────────┐ │
│  │   eris/      │───>│ eris_assess/  │───>│ eris_interv/│ │
│  │              │    │               │    │             │ │
│  │ Error        │    │ Skill         │    │ Adaptive    │ │
│  │ Detection    │    │ Assessment    │    │ Learning    │ │
│  └──────────────┘    └───────────────┘    └─────────────┘ │
│       │                     │                     │         │
│       v                     v                     v         │
│  Candidate              Skill Profile      Personalized     │
│  Errors                 (6 skills)         Interventions    │
│                                                              │
└─────────────────────────────────────────────────────────────┘
```

## Three Core Modules

### 1. Error Detection (`eris/`)

Real-time phoneme + word-level error analysis:

```python
from eris import assess

result = assess(audio_16k, reference_text, recording_id="seg_001")

# Returns candidate errors with confidence levels
for error in result['candidate_errors']:
    print(f"{error['type']}: {error['word']} - {error['reliability']}")
```

**Key Features:**
- Word-level ASR (Nemotron) - omissions, substitutions, insertions
- Phoneme-level analysis (Pasketti + eSpeak) - phonological errors
- Evidence-based classification with reduction rules
- Confidence scoring (high/medium/low)
- 4-6x real-time on CPU

**Error Types:** phonological_substitution, visual_reversal, whole_word_guessing, hesitation, repetition, omission

👉 **See [eris/README.md](eris/README.md) for detailed documentation**

### 2. Psychometric Assessment (`eris_assessment/`)

Structured assessment tasks for skill profiling:

```python
from eris_assessment import AssessmentEngine

engine = AssessmentEngine()

# Administer tasks
engine.administer_blending(audio, "cat", "item_001")
engine.administer_nonword(audio, "blem", "item_002")
engine.administer_fluency(audio, passage, "item_003", grade_wpm_benchmark=90)

# Get skill profile
profile = engine.profile
# - phonological_awareness
# - letter_sound_knowledge  
# - sight_word_recognition
# - decoding
# - connected_text
# - fluency
```

**Tasks:** Blending, Segmenting, Letter-Sound, Sight Word, Nonword Decoding, Connected Text, Fluency (WPM)

👉 **See [eris_assessment/README.md](eris_assessment/README.md) for task details**

### 3. Adaptive Intervention (`eris_intervention/`)

Q-learning based personalized intervention selection:

```python
from eris import start_session
from eris_intervention import InterventionController, new_learner_state, new_learner_matrix, build_shared_matrix

# Create learner state and matrix
learner_state = new_learner_state()
learner_matrix = new_learner_matrix(build_shared_matrix())

# Create controller
controller = InterventionController(learner_state, learner_matrix, epsilon=0.2)

# Start session with adaptive intervention
session = start_session(deadline_s=3.0, on_segment_done=controller.on_segment_done)

# Process segments - interventions triggered automatically
result = session.process_segment("seg_1", audio, text)

# Get what intervention was selected
interventions = controller.last_interventions
# [{'error_type': 'hesitation', 'intervention_id': 'syllable_highlight', ...}]
```

**Features:**
- Multi-armed bandit (epsilon-greedy Q-learning)
- Evidence-based priors from published research
- Recovery tracking (learns from error recurrence)
- Duration-tiered hesitation response (3s/6s thresholds)
- Personalized to each learner

👉 **See [eris_intervention/README.md](eris_intervention/README.md) for Q-learning details**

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
pip install -e ".[full]"
```

### Basic Usage - Error Detection

```python
from eris import set_cpu_threads, assess
import librosa

# 1. Optimize CPU (call once at startup)
set_cpu_threads()

# 2. Load audio
audio, sr = librosa.load("recording.wav", sr=16000, mono=True)
reference_text = "the cat sat on the mat"

# 3. Run assessment
result = assess(audio, reference_text, recording_id="test_001")

# 4. View results
print(f"Status: {result['status']}")
print(f"WER: {result['summary']['wer']:.2%}")
print(f"Errors: {result['summary']['reportable_events']}")

for error in result['candidate_errors']:
    if error['reliability'] in ('high', 'medium'):
        print(f"  {error['type']}: {error['word']}")
```

### Full System - Assessment to Intervention

```python
from eris import set_cpu_threads, start_session
from eris_assessment import AssessmentEngine
from eris_intervention import (
    InterventionController, 
    seed_learner_state_from_assessment,
    new_learner_matrix,
    build_shared_matrix
)
import librosa

# Setup
set_cpu_threads()

# PHASE 1: Run assessment battery
engine = AssessmentEngine()

# ... administer assessment tasks ...
# engine.administer_blending(audio, word, item_id)
# engine.administer_nonword(audio, nonword, item_id)
# etc.

# PHASE 2: Seed intervention system from assessment
learner_state = seed_learner_state_from_assessment(engine.profile)
learner_matrix = new_learner_matrix(build_shared_matrix())

# PHASE 3: Start adaptive intervention session
controller = InterventionController(learner_state, learner_matrix)
session = start_session(deadline_s=3.0, on_segment_done=controller.on_segment_done)

# PHASE 4: Process reading segments
for segment in reading_segments:
    audio, _ = librosa.load(segment['audio_path'], sr=16000)
    result = session.process_segment(segment['id'], audio, segment['text'])
    
    # Check what interventions were triggered
    for intervention in controller.last_interventions:
        print(f"Intervention: {intervention['intervention_id']} for {intervention['error_type']}")
        # Show intervention to child...

# PHASE 5: System learns from recovery patterns
# Q-values automatically updated based on whether errors recur
```

## Data Flow

```
Audio Recording
    │
    ├──> eris/ (Error Detection)
    │    ├─> Word Branch (Nemotron ASR)
    │    ├─> Phone Branch (Pasketti + eSpeak)
    │    └─> Classifier (with reduction rules)
    │         └─> candidate_errors [{type, word, reliability, ...}]
    │
    ├──> eris_assessment/ (Skill Profiling)
    │    ├─> Blending, Segmenting (phonological awareness)
    │    ├─> Nonword Decoding
    │    ├─> Fluency (WPM, pausing)
    │    └─> SkillProfile {6 skill categories}
    │         └─> seed_learner_state_from_assessment()
    │
    └──> eris_intervention/ (Adaptive Learning)
         ├─> on_error_detected() -> select_intervention()
         │    └─> Epsilon-greedy Q-learning
         ├─> Show intervention to child
         ├─> on_recovery_observed() 
         │    └─> Update Q-values based on recurrence
         └─> Personalized intervention selection
```

## Key Features

### Error Detection (eris/)
- ✅ CPU-First Design - No GPU required, runs on standard computers
- ✅ Reasonable Performance - 3-6x real-time on modern CPUs
- ✅ Evidence-Based Classification - Distinguishes variants from errors
- ✅ Confidence Scoring - High/medium/low reliability per detection
- ✅ Production Package - Pip-installable, not notebook-dependent

### Assessment (eris_assessment/)
- ✅ Psychometric Tasks - Blending, segmenting, decoding, fluency
- ✅ Skill Profiling - 6 core reading skill categories
- ✅ Audio-Based Scoring - Automated ASR-based evaluation
- ✅ Response Time Tracking - Optional millisecond timing
- ✅ Fluency Metrics - WPM, accuracy, pause detection

### Intervention (eris_intervention/)
- ✅ Q-Learning Adaptation - Learns from recovery patterns
- ✅ Evidence-Based Priors - Initial Q-values from research
- ✅ Epsilon-Greedy Selection - Balances exploration/exploitation
- ✅ Duration-Tiered Response - 3s/6s hesitation thresholds
- ✅ Recovery Tracking - Detects if errors recur after intervention

## Performance

**CPU Performance** (Intel i5/i7, AMD Ryzen 5/7):

| Module | Real-Time Factor | 5s Audio Example |
|--------|------------------|------------------|
| eris (combined) | 4-6x | 20-30s |
| eris_assessment | Inherits eris | 20-30s per task |
| eris_intervention | <1ms overhead | Negligible |

**Optimization:**
```python
from eris import set_cpu_threads

# Call once at startup
set_cpu_threads()  # Auto-detects physical cores
```

## Module Documentation

| Module | Purpose | Documentation |
|--------|---------|---------------|
| **eris/** | Error detection | [eris/README.md](eris/README.md) |
| **eris_assessment/** | Skill assessment | [eris_assessment/README.md](eris_assessment/README.md) |
| **eris_intervention/** | Adaptive learning | [eris_intervention/README.md](eris_intervention/README.md) |

## Repository Structure

```
eris/
├── README.md                      # This file (project overview)
├── requirements.txt               # Python dependencies
├── setup.py                       # Package installation
│
├── eris/                          # Core error detection module
│   ├── README.md                  # Module documentation
│   ├── service.py                 # Main API (assess, start_session)
│   ├── pipeline.py                # Word + phone fusion
│   ├── classifier.py              # Error classification
│   ├── models.py                  # Model loaders
│   └── ...
│
├── eris_assessment/               # Assessment tasks module
│   ├── README.md                  # Module documentation
│   ├── engine.py                  # AssessmentEngine
│   ├── scorers.py                 # Task scorers
│   ├── nonword.py                 # Nonword decoding
│   └── types.py                   # SkillProfile
│
├── eris_intervention/             # Adaptive intervention module
│   ├── README.md                  # Module documentation
│   ├── session_bridge.py          # InterventionController
│   ├── engine.py                  # Q-learning core
│   ├── selector.py                # Bandit selection
│   ├── eligibility.py             # Error → intervention mappings
│   ├── evidence_priors.py         # Research-based Q-values
│   ├── matrix.py                  # Effectiveness matrix
│   └── test_session_bridge.py     # Integration tests
│
└── notebooks/                     # Research and examples
    ├── example_usage.ipynb
    └── MIGRATION_GUIDE.md
```

## Use Cases

### 1. Post-Session Analysis
```python
from eris import assess

# Analyze completed reading session
result = assess(audio, reference_text, recording_id)

# Identify persistent patterns
phonological_errors = [e for e in result['candidate_errors'] 
                       if e['type'].startswith('phonological')]
```

### 2. Adaptive Tutoring System
```python
from eris import start_session
from eris_intervention import InterventionController

# Real-time intervention during reading
session = start_session(on_segment_done=controller.on_segment_done)

for segment in reading_session:
    result = session.process_segment(seg_id, audio, text)
    
    # Show selected interventions
    for intervention in controller.last_interventions:
        display_intervention(intervention['intervention_id'])
```

### 3. Skill Assessment & Progress Tracking
```python
from eris_assessment import AssessmentEngine

# Pre-assessment
engine = AssessmentEngine()
# ... administer tasks ...
baseline_profile = engine.profile

# Post-intervention (weeks later)
engine2 = AssessmentEngine()
# ... administer same tasks ...
progress_profile = engine2.profile

# Compare skill growth
```

### 4. Research & Validation
```python
from eris import assess_phone_only
from datasets import load_dataset

# Validate on adult baseline (LibriSpeech)
ds = load_dataset("librispeech_asr", "clean", split="test", streaming=True)

for sample in ds:
    result = assess_phone_only(sample["audio"]["array"], sample["text"], sample["id"])
    
    # Adult speech: <5% error rate after reduction
    error_rate = result['summary']['error_rate_after_reduction_handling']
```

## Testing

```bash
# Test error detection
python -c "from eris import assess; print('ERIS detection loaded')"

# Test assessment module
python -c "from eris_assessment import AssessmentEngine; print('Assessment module loaded')"

# Test intervention module (run full test suite)
python -m eris_intervention.test_session_bridge
# Expected: 16 PASSED tests
```

## Models & Dependencies

### Models (auto-downloaded on first use)

| Model | Purpose | Size | License |
|-------|---------|------|---------|
| [Pasketti](https://huggingface.co/drivendata/pasketti-phonetic) | Phoneme recognition | ~300MB | Apache 2.0 |
| [Nemotron](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) | Word ASR | ~250MB | NVIDIA License |
| eSpeak-NG | Expected pronunciation | System package | GPL v3 |

### Dependencies

**Required:**
- Python 3.8+
- PyTorch (CPU)
- Transformers 4.57.6
- librosa, soundfile
- eSpeak-NG (system package)

**Optional:**
- nemo_toolkit[asr] (for full word+phone mode)
- CUDA toolkit (for GPU acceleration)

See [requirements.txt](requirements.txt) for complete list.

## Current Status

### Implemented ✅
- Core error detection (word + phone)
- Reduction rules for false positive filtering
- Confidence scoring (high/medium/low)
- Assessment task battery (6 skill categories)
- Q-learning intervention selection
- Evidence-based priors
- Recovery tracking and Q-value updates
- Duration-tiered hesitation (3s/6s)
- Session-level integration

### In Progress 🚧
- Child speech acoustic model tuning
- Real-time streaming detection
- Expanded intervention library
- Clinical validation studies

### Planned 📋
- Thompson Sampling / LinUCB policies (Phase 5)
- Contextual features for Q-learning
- Multi-intervention combos
- Visual task assessment (letter naming, etc.)
- Additional language support

## Current Limitations

1. **CPU Performance** - 4-6x real-time (use short segments for live intervention)
2. **Adult Speech Tuned** - Validated on LibriSpeech adults, needs child-speech tuning
3. **Post-Session Focus** - Not true real-time streaming (yet)
4. **English Only** - Currently supports en-US pronunciation
5. **No Visual Analysis** - Cannot detect b/d reversals from audio alone
6. **Recovery Window = 1 Segment** - May need longer window for real sessions
7. **Not Clinical** - Assessment tool, not a diagnostic instrument

## Contributing

Contributions welcome! Areas of interest:
- Child speech acoustic models
- Real-time streaming optimization
- Additional language support
- Clinical validation
- Intervention effectiveness research
- Performance optimization

## License

[Add license information - e.g., MIT License]

## Acknowledgments

- **Pasketti** - DrivenData phoneme recognition model
- **Nemotron** - NVIDIA streaming ASR
- **eSpeak-NG** - Open source text-to-speech
- **LibriSpeech** - Adult speech baseline validation
- **Research Community** - Evidence-based intervention priors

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

## Support

- 📖 Check module-specific READMEs for detailed documentation
- 🐛 Report bugs via GitHub Issues
- 📧 Contact: [your-email@example.com]

---

**Made with care for children with dyslexia** ❤️
