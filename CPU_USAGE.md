# Running ERIS on CPU

ERIS is optimized to run on CPU by default, making it accessible without GPU hardware.

## Performance Expectations

### Typical CPU Performance

On a modern CPU (e.g., Intel i5/i7, AMD Ryzen 5/7):

| Component | Real-time Factor | Example |
|-----------|------------------|---------|
| Pasketti (phonemes) | ~3-5x | 5s audio → 15-25s |
| Nemotron (words) | ~1-2x | 5s audio → 5-10s |
| **Combined pipeline** | ~4-6x | 5s audio → 20-30s |

Real-time factor = processing_time / audio_duration

### Is This Fast Enough?

**For Live Intervention** (3-second deadline):
- ✅ Process segments < 1 second audio
- ✅ Use phone-only mode for ~2 second segments
- ⚠️ Full pipeline struggles with >1s segments on CPU

**For Post-Session Analysis**:
- ✅ Any length works fine
- Process entire reading session after completion
- No deadline pressure

## Optimization

### 1. Set CPU Threads

Call this **once at startup** before loading models:

```python
from eris import set_cpu_threads, get_device_info

# Check hardware
info = get_device_info()
print(f"Running on: {info['device_name']}")
print(f"CPU cores: {info['cpu_cores']}")

# Optimize for your CPU
set_cpu_threads()  # Auto-detects physical cores

# Now load models and use normally
from eris import assess
result = assess(audio, text, "test")
```

### 2. Use Phone-Only Mode

If word-level ASR isn't critical, phone-only mode is ~3x faster:

```python
from eris import assess_phone_only

# Faster: only runs Pasketti, not Nemotron
result = assess_phone_only(audio, text, "test")

# Still get phone-level errors
for error in result['candidate_errors']:
    print(f"{error['word']}: {error['expected']} → {error['observed']}")
```

### 3. Shorter Segments

Break long readings into smaller chunks:

```python
from eris import start_session

session = start_session(deadline_s=3.0)

# Process in 1-second chunks instead of 5-second
chunk_size = 16000  # 1 second at 16kHz

for i in range(0, len(audio), chunk_size):
    chunk = audio[i:i+chunk_size]
    result = session.process_segment(f"chunk_{i}", chunk, text_chunks[i])
    
    if result['deadline']['met']:
        print(f"✓ Chunk {i} processed in time")
```

### 4. Preload Models at Startup

First-time model loading is slow (downloads ~500MB). Do this at startup:

```python
# startup.py - run once when app starts
from eris.models import load_pasketti, load_nemotron

print("Loading models (this takes ~1-2 minutes first time)...")
pasketti = load_pasketti(device="cpu")
nemotron = load_nemotron(device="cpu")
print(f"✓ Models ready on {pasketti['device']}")

# Models now cached for subsequent imports
```

Then in your main code:
```python
from eris import assess
# Models already loaded, assessment starts immediately
```

## CPU vs GPU Comparison

| Aspect | CPU | GPU (CUDA) |
|--------|-----|------------|
| Setup | No special hardware | Requires NVIDIA GPU + CUDA |
| Cost | $0 extra | $200-2000+ for GPU |
| Speed | 3-6x real-time | 0.3-0.5x real-time |
| Memory | ~2GB RAM | ~2GB VRAM |
| Power | ~50W | ~150-300W |
| Deployment | Any machine | GPU-enabled machines only |

**Recommendation**: Start with CPU. Only move to GPU if you need <1s real-time processing.

## Example: CPU-Optimized Setup

```python
"""
cpu_optimized_eris.py - Example CPU setup
"""
from eris import set_cpu_threads, get_device_info, assess_phone_only
import librosa
import time

# Step 1: Optimize CPU
print("=== CPU Optimization ===")
set_cpu_threads()
info = get_device_info()
print(f"Device: {info['device_name']}")
print(f"Threads: {info['cpu_cores']}")

# Step 2: Load audio
audio, sr = librosa.load("recording.wav", sr=16000, mono=True)
reference_text = "the cat sat on the mat"

print(f"\nAudio: {len(audio)/16000:.1f}s")

# Step 3: Benchmark
print("\n=== Phone-Only Mode (Faster) ===")
start = time.time()
result = assess_phone_only(audio, reference_text, "test")
elapsed = time.time() - start

print(f"Processing: {elapsed:.2f}s")
print(f"Real-time factor: {elapsed / (len(audio)/16000):.2f}x")
print(f"Errors found: {len(result['candidate_errors'])}")

# Step 4: Full pipeline (if time allows)
# from eris import assess
# result = assess(audio, reference_text, "test")
```

Expected output:
```
=== CPU Optimization ===
CPU threads set to 8 for optimized inference
Device: Intel Core i7-9700K
Threads: 8

Audio: 5.0s

=== Phone-Only Mode (Faster) ===
Processing: 12.34s
Real-time factor: 2.47x
Errors found: 3
```

## When to Use GPU

Consider GPU if:
1. You need sub-realtime processing (process faster than audio duration)
2. You're processing batches of recordings efficiently
3. You already have GPU infrastructure
4. Cost of GPU is justified by reduced processing time

For most educational use cases (post-session analysis), **CPU is sufficient**.

## Scaling on CPU

### Option 1: Process in Parallel

Use multiple CPU cores to process multiple segments simultaneously:

```python
from concurrent.futures import ProcessPoolExecutor
from eris import assess_phone_only

def process_segment(audio_path, text):
    audio, sr = librosa.load(audio_path, sr=16000)
    return assess_phone_only(audio, text, audio_path)

# Process multiple recordings in parallel
with ProcessPoolExecutor(max_workers=4) as executor:
    results = executor.map(
        process_segment,
        audio_files,
        reference_texts
    )
```

### Option 2: Use Smaller Models

For even faster CPU processing, consider:
- **Pasketti-tiny**: Smaller phoneme model (if available)
- **Whisper-tiny**: Alternative ASR (faster but less accurate)
- Trade accuracy for speed based on your requirements

## Troubleshooting

### Still Too Slow?

1. **Check CPU usage**: Should be ~100% during inference
   - If lower, model might not be optimized for CPU
   
2. **Verify threading**: 
   ```python
   import torch
   print(torch.get_num_threads())  # Should match physical cores
   ```

3. **Profile bottlenecks**:
   ```python
   result = assess(audio, text, "test")
   print(result['timing'])
   # Shows: asr_s, phone_s, fuse_s, total_s
   ```

4. **Consider phone-only mode**: Often sufficient for intervention

### Memory Issues?

ERIS uses ~2GB RAM with models loaded. If you have <4GB RAM:
- Close other applications
- Process shorter segments
- Use only phone-only mode (saves ~500MB)

## Summary

✅ **CPU is the default and recommended starting point**
- No special hardware needed
- Good enough for most use cases
- ~3-6x real-time processing
- Call `set_cpu_threads()` for optimization

⚡ **Use GPU only if you need <1x real-time**
- Requires NVIDIA GPU + CUDA setup
- ~10x faster than CPU
- More complex deployment

For typical educational assessment workflows, CPU performance is adequate!
