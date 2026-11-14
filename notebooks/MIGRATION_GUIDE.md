# Migration Guide: Using the Refactored ERIS Package

## What Changed

The ERIS codebase has been refactored from notebook-embedded code into a proper Python package:

### Before (Notebook-based)
```
notebooks/
  pasketti-model-and-nemotron.ipynb  ← All logic in cells
  eris_fixes.py
  eris_pipeline.py
  pasketti_classifier.py
```

### After (Package-based)
```
eris/                       ← Importable package
  __init__.py              ← Main API
  service.py               ← Integration layer
  models.py                ← Singleton model loaders
  phone_branch.py          ← Extracted from notebook
  pipeline.py              ← Moved from notebooks/
  classifier.py            ← Moved from notebooks/
  utils.py                 ← Moved from notebooks/eris_fixes.py

notebooks/
  pasketti-model-and-nemotron.ipynb  ← Update to import from eris
  example_usage.ipynb      ← New: demonstrates API
```

## How to Update Existing Notebooks

### Step 1: Replace Manual Model Loading

**Old way (notebook cell):**
```python
processor = Wav2Vec2Processor.from_pretrained(MODEL_ID)
model = WavLMForCTC.from_pretrained(MODEL_ID).to(device).eval()
vocab = processor.tokenizer.get_vocab()
id_to_token = {v: k for k, v in vocab.items()}
blank_id = processor.tokenizer.pad_token_id
```

**New way:**
```python
from eris.models import load_pasketti

# Load once - subsequent calls return cached instance
pasketti = load_pasketti()
# Returns dict with: model, processor, vocab, id_to_token, blank_id, device
```

### Step 2: Replace `run_pasketti_eris()` Definition

**Old way (notebook cell defining the function):**
```python
def run_pasketti_eris(audio_16k, reference_text, recording_id, ...):
    # Uses global: processor, model, vocab, device, OUTPUT_DIR
    ...
```

**New way:**
```python
from eris.phone_branch import run_pasketti_eris
from eris.models import load_pasketti

pasketti = load_pasketti()

# Call with explicit parameters
result = run_pasketti_eris(
    audio_16k, reference_text, recording_id,
    model=pasketti["model"],
    processor=pasketti["processor"],
    vocab=pasketti["vocab"],
    id_to_token=pasketti["id_to_token"],
    blank_id=pasketti["blank_id"],
    device=pasketti["device"]
)
```

**Or use the high-level API:**
```python
from eris import assess_phone_only

result = assess_phone_only(audio_16k, reference_text, recording_id)
```

### Step 3: Update Imports

**Old notebook imports:**
```python
import eris_fixes
import pasketti_classifier as pc
import eris_pipeline
```

**New imports:**
```python
from eris import utils as eris_fixes
from eris import classifier as pc
from eris import pipeline as eris_pipeline

# Or use the high-level API:
from eris import assess, assess_phone_only, start_session
```

### Step 4: Full Pipeline Usage

**Old way (manual coordination):**
```python
# Manually load models, run ASR, run phone branch, fuse results
...
```

**New way:**
```python
from eris import assess

# Single call does it all
result = assess(audio_16k, reference_text, recording_id)

# Access results
print(result["summary"])
print(result["candidate_errors"])
print(result["word_events"])
```

## Example: Minimal Working Notebook

```python
# Cell 1: Setup
from eris import assess, assess_phone_only
import librosa
import numpy as np

# Cell 2: Load audio
audio, sr = librosa.load("recording.wav", sr=16000, mono=True)
reference_text = "the cat sat on the mat"

# Cell 3: Run assessment
result = assess(audio, reference_text, "test_001")

# Cell 4: View results
print(f"Status: {result['status']}")
print(f"WER: {result['summary']['wer']}")
print(f"Errors found: {result['summary']['reportable_events']}")

for error in result["candidate_errors"]:
    if error["type"].startswith("phonological"):
        print(f"{error['word']}: {error['expected']} → {error['observed']}")
```

## Testing the Migration

Run this in a notebook to verify everything works:

```python
# Test imports
from eris import assess, assess_phone_only, start_session, get_pipeline
from eris.models import load_pasketti, load_nemotron

print("✓ Imports successful")

# Test model loading (cached after first call)
pasketti = load_pasketti()
print(f"✓ Pasketti loaded on {pasketti['device']}")

# Test with dummy data
dummy_audio = np.random.randn(16000).astype(np.float32)
dummy_text = "test"

try:
    result = assess_phone_only(dummy_audio, dummy_text, "test")
    print(f"✓ Phone-only assessment works")
except Exception as e:
    print(f"⚠ Phone assessment failed: {e}")
```

## Benefits of This Refactoring

1. **Single source of truth**: Models defined once in `models.py`
2. **No copy-paste**: Import instead of redefining functions
3. **Testing**: Can write unit tests for individual modules
4. **Reusability**: Other scripts/services can import `eris` package
5. **Type hints**: IDEs provide autocomplete and type checking
6. **Maintainability**: Fix bugs in one place, not multiple notebooks
7. **Deployment**: Package can be installed with `pip install -e .`

## Troubleshooting

### Import errors
If you get `ModuleNotFoundError: No module named 'eris'`:
```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd().parent))  # If in notebooks/ subdirectory
```

### Model not found
If you get errors about missing models:
- Pasketti: `transformers` will auto-download from Hugging Face
- Nemotron: Requires `nemo_toolkit[asr]` installation
- eSpeak: Requires system package (`apt-get install espeak-ng`)

### Old .py files still present
If you see import conflicts, the old files may still exist in `notebooks/`:
```bash
git status  # Check if old .py files are still there
git rm notebooks/eris_fixes.py notebooks/eris_pipeline.py notebooks/pasketti_classifier.py
```
