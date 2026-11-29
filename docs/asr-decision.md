# Speech recognition: model choice (D3-2)

`backend/app/speech/asr.py`. The rest of the assessment only sees `ASRBackend.transcribe(audio, mode, expected_text)`
and an `ASRResult` (words with start/end ms and a 0-1 confidence, the free transcript, model name and version, processing
time). The model is picked in `assessment_config.json` (`asr_backend`) and by settings; no code change is needed to swap it.
Results describe reading-support needs only; this is not a diagnostic tool.

## Decision

**Default: `wav2vec2-base-960h`** (`facebook/wav2vec2-base-960h`, revision `22aad52d`), engine `wav2vec2_ctc`.
`faster-whisper-medium` stays available as a second entry (`ASR_MODEL=faster-whisper-medium`) for passages, where it is
more accurate, once speed allows.

Why wav2vec 2.0 for the assessment:

- **It writes what it hears.** It is a character model with no language model, so it does not turn a made-up word into a
  real one. Whisper heard the nonword *vog* as "vogue" and *dap* as "dab".
- **It can score the expected word.** Forced alignment of the expected letters gives `expected_fit` (0-1). Word mode then
  judges with the fit, not the free transcript alone (below). Whisper has no such score here.
- **It is fast enough for a child waiting for the next item.** About 0.15 s per word clip on CPU, against about 12.4 s for
  Whisper medium, which pads every clip to 30 s.

## How word mode uses the fit

`judged_for_scoring` (thresholds in `asr_backend.word_fit`):

| Fit to the expected word | What D2-1 scores |
|---|---|
| `>= accept_min` (0.5) | The expected word, whatever the free transcript made of it. |
| `< reject_max` (0.1) | The free transcript as heard: evidence of a different word, so usually *wrong*. |
| In between | The free words, with confidence capped at the fit. D2-1 then finds the answer too unsure (`low_confidence`): it is retried, never counted wrong. |

The aim is that a correctly read word is not marked wrong. An unsure case costs a retry instead. `accept_min` must stay at or
below `asr.min_confidence`.

Passage mode returns the free transcript and the expected text aligned to the audio (`alignment`: per-word timing and fit).
The word-by-word comparison with the text is D3-3; until then `words_correct` is a provisional count of aligned words with
fit `>= asr.min_confidence`.

## Comparison

`scripts/asr_eval.py`, run on 10 clips: 8 single words and 2 passages of 16 and 15 words. The clips are adult text-to-speech
(Windows voices David, Zira and Hazel), built one word at a time so every word's true start and end are known. Words cover
real words (*sun, ship, frog*), nonwords (*dap, blim, vog*) and two misreads (*sin* for *sun*, *dop* for *dap*).
CPU only (Windows laptop), both models loaded once.

| | wav2vec2-base-960h | faster-whisper-medium (int8) |
|---|---|---|
| Single words: outcome after D2-1 scoring | 4 correct, 2 retried, 2 misreads caught; **none marked wrong when read right** | 1 correct, 5 retried, 2 misreads caught |
| Single words: free transcript exactly right | 3 of 8 | 4 of 8 |
| Nonwords kept as said | 3 of 3 (via the fit) | 1 of 3 (*vog* → "vogue", *dap* → "dab") |
| Passages: word error rate of the free transcript | 12.5% and 13.3% | 0% and 0% |
| Passages: mean word timing error | 52-73 ms (alignment), 55-79 ms (free) | 88-89 ms |
| Time per word clip (0.3-0.7 s of audio) | 0.14-0.16 s (first call 0.39 s) | 12.4-12.8 s |
| Time per passage (7.5-8.7 s of audio) | 0.9-1.1 s | 14.3 s |
| Load time / memory added | 22-37 s / about 830 MB | 11 s / about 860 MB |

Timing error is the mean of start and end error over words matched in order. Whisper's word probabilities on isolated
words are low (for example *sun* was heard right but scored too unsure), so in word mode it mostly asks for a retry.

## Limits

- **Child speech and accented speech are expected to be harder.** Both models were trained on adult read English
  (LibriSpeech for wav2vec2). These clips are synthetic adult speech, so the figures above are an upper bound. The
  thresholds are provisional until checked on recordings of children (with consent).
- Short isolated words are hard for wav2vec2 (*frog* → "bub"). The fit keeps that from becoming a wrong answer, but it costs
  a retry. Each clip is padded with `asr_backend.pad_ms` of silence before the model; times are shifted back.
- wav2vec2's free transcript drops or mangles small words in passages ("a b green" for "a big green"). The aligned timings
  are still usable. Passage accuracy should come from the D3-3 comparison, not the raw transcript.
- Repetitions and hesitations: a character model tends to keep a repeated word, whereas Whisper tends to drop it. Pauses
  come from the D3-1 VAD segments, not the model.
- Timestamps have 20 ms resolution (wav2vec2 frames). Long passages are processed in `chunk_s` windows with
  `chunk_overlap_s` of overlap; a word cut exactly at a chunk edge may lose some timing accuracy.
- Ten clips is a first check, not an evaluation.

## Not used here: the Nemotron + Pasketti worker

The reading-session feature already runs Nemotron (word ASR) and Pasketti (phone-level analysis) in a separate worker
(`backend/app/speech/worker.py`). They were not used for this first assessment backend because NeMo, their checkpoints and
eSpeak NG (needed for Pasketti's expected phones) were not available in this environment. Pasketti's phone-level fit would
suit nonwords well. Either model can be added later as another `ASRBackend` engine and entry in `asr_backend.models`,
selected through configuration only.

## Running it

| Setting | Values |
|---|---|
| `ASR_BACKEND` | `fake` (default; every test) or `real`. Anything else stops the app at startup. |
| `ASR_MODEL` | A key of `asr_backend.models`; unset uses `default_model`. |
| `ASR_FAKE_RESULTS` | Optional JSON of scripted results for `fake` (format: `backend/app/speech/fake_asr_results.json`). |

The real model needs `pip install -r backend/requirements-asr.txt` (torch, transformers, faster-whisper). It loads once at
startup and serves one request at a time. `pipeline_version()` (for example
`wav2vec2-base-960h@22aad52d435eb6dbaf354bdad9b0da84ce7d6156+asr-1`) is stored in every `asr_json` and in the skill snapshot.
Raw audio is never stored by this code.

Re-run the comparison (Windows, models in the local Hugging Face cache, output outside the repository):

    .venv/Scripts/python scripts/asr_eval.py <out_dir> --models wav2vec2-base-960h,faster-whisper-medium
