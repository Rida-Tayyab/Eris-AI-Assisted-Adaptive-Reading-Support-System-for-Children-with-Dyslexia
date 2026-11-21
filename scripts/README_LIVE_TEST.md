# Live Microphone Intervention Loop Test

Test the complete SCRUM-107 intervention system with your microphone!

## Quick Start

```bash
python scripts/live_mic_test.py
```

## What It Does

1. **Loads the intervention system** - Creates a learner state with Q-learning matrix
2. **Records your voice** - Press ENTER to start/stop recording
3. **Detects errors** - Shows phonological errors, hesitations, etc.
4. **Triggers interventions** - Picks interventions using epsilon-greedy selection
5. **Tracks recovery** - Monitors if errors recur or are resolved
6. **Updates Q-values** - Learns which interventions work

## Example Session

```
SEGMENT 1
==========
Please read aloud: "the cat sat on the mat"

[You press ENTER and read the text]
[You press ENTER again to stop]

DETECTION RESULTS
Status: final
Transcript: "the cat sat on the mat"
Errors detected: 2
  - phonological_substitution in 'cat' (reliability: high)
  - hesitation in 'mat' (reliability: medium)

INTERVENTIONS TRIGGERED
  Error: phonological_substitution
  Intervention: phoneme_audio_cue
  Word: cat
  Q-value: 0.700

  Error: hesitation
  Intervention: font_size_increase
  Word: mat
  Q-value: 0.350

SESSION PROFILE
Segments: 1
Error counts:
  phonological_substitution: 1
  hesitation: 1

Press ENTER to continue, 'q' to quit:
```

## Options

```bash
# Adjust exploration rate (higher = more random intervention selection)
python scripts/live_mic_test.py --epsilon 0.3

# Change recovery window (how many segments to wait before marking error as recovered)
python scripts/live_mic_test.py --recovery-window 3

# Use different learner ID (for multiple test users)
python scripts/live_mic_test.py --learner-id alice
```

## What to Try

1. **Make deliberate errors** - Mispronounce words to trigger phonological errors
2. **Pause before words** - Hesitate to trigger hesitation interventions  
3. **Read multiple segments** - Watch the Q-values update as the system learns
4. **Repeat errors** - See recovery tracking in action (recurrence lowers Q-values)
5. **Fix errors** - After an intervention, read correctly to show recovery (raises Q-values)

## Files Created

- `learner_states/live_test_learner_state.json` - Learner skill/error profile and history
- `learner_states/live_test_learner_matrix.json` - Q-learning matrix with updated values

## Technical Details

- Records at 16kHz mono (standard for ERIS)
- Uses epsilon-greedy intervention selection (default ε=0.2)
- Default recovery window: 2 segments
- Minimum reliability: medium (filters out low-confidence detections)
- Processing deadline: 10 seconds per segment

## Troubleshooting

**"ERROR: sounddevice not installed"**
```bash
pip install sounddevice
```

**No microphone detected**
- Check your system microphone permissions
- Try listing available devices: `python -c "import sounddevice; print(sounddevice.query_devices())"`

**Models take too long to load**
- First run downloads models (~500MB total)
- Subsequent runs are faster (~30 seconds to load)
- Consider using GPU: `set ERIS_DEVICE=cuda` before running

**Processing timeout**
- Increase deadline: `--deadline 20.0`
- Use shorter phrases (3-5 words)
- Enable GPU acceleration

## Next Steps

Once you've tested the loop:
1. Review the learner state files to see how Q-values changed
2. Try different intervention parameters
3. Test with multiple users (different --learner-id)
4. Integrate the pattern into your reading application

---

**This demonstrates the complete SCRUM-107 integration:**
- ✓ Error detection (eris/pipeline.py)
- ✓ Intervention triggering (eris_intervention/session_bridge.py)
- ✓ Q-learning updates (eris_intervention/engine.py)
- ✓ Recovery tracking (session_bridge.InterventionController)