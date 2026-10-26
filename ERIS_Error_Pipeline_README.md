# ERIS MVP 1 --- Reading Error Pipeline

> **Current status:** Offline, recording-level integration baseline.
> This is an engineering prototype for collecting reading evidence, not
> a live-streaming system or a clinically validated dyslexia detector.

## 1. What the pipeline does

The current pipeline takes a completed reading recording and the exact
reference passage shown to the reader. It processes the audio and
exports a JSON report containing the ASR transcript,
reference-to-transcript alignment, phone-level evidence, timestamp
availability, and conservative event candidates.

**Pipeline:** reference passage + audio → audio preparation → Moonshine
Base ASR → word-sequence alignment → POWSM-CTC phone recognition →
eSpeak-NG expected pronunciation → phone-sequence alignment → rule-based
event candidates → JSON report.

The core principle is **evidence first, labels second**. A difference
between the passage and an ASR transcript is not automatically a reading
error. ASR can misrecognize speech, phone recognizers can produce
uncertain tokens, and pronunciation conventions can differ between
tools. The pipeline preserves uncertainty rather than treating every
mismatch as confirmed.

## 2. Current scope

### Implemented in the current baseline

-   Load audio, convert to mono where necessary, and resample to 16 kHz.
-   Run Moonshine Base transcription and request word timestamps.
-   Normalize text and align reference words with ASR words using
    minimum edit distance.
-   Run POWSM-CTC phone recognition over chunks.
-   Generate expected per-word pronunciations using eSpeak-NG (`en-us`).
-   Align expected and observed phone sequences.
-   Apply conservative rule-based event classification.
-   Export a structured JSON report and display a word-event summary.
-   Optionally load real word-level timestamps from an external aligner
    JSON if Moonshine timestamps cannot be parsed.

### Not yet established

-   Live microphone streaming or stable partial-transcript handling.
-   Validated acoustic forced alignment.
-   Validated phone-level error rates or a child-speech error
    classifier.
-   Visual reversal or whole-word guessing detection from audio alone.
-   Self-correction detection; it is excluded by design in the current
    classifier.
-   Clinical diagnosis or claims about dyslexia.

## 3. Pipeline stages

### Stage 1 --- Audio preparation

The pipeline loads audio using `soundfile`. If the file is multichannel,
it averages channels to mono. It resamples to **16 kHz** when necessary
and writes a prepared WAV file under the output directory. The report
records the original sample rate, model sample rate, and duration.

**Check:** confirm the prepared audio is intelligible and duration
matches the source. Resampling does not repair poor-quality audio.

### Stage 2 --- Moonshine Base ASR and timestamps

The pipeline calls the `moonshine-voice` CLI using the Base model
configuration and requests word timestamps. It records transcript,
runtime, raw output tail, parsed timestamps, and timestamp status.

CLI output can vary by package version, so the parser supports common
timestamped JSON and text formats. It deliberately does **not** copy a
sentence-level timestamp onto every word in that sentence. If no genuine
word times can be parsed, the report preserves that fact.

An external aligner JSON may be supplied if Moonshine does not provide
parseable word times. It must contain actual aligner output; guessed
timestamps are not an acceptable fallback.

**Important:** ASR output is a hypothesis, not ground truth. ASR can
omit, merge, repeat, or misrecognize words, especially in child speech.

### Stage 3 --- Reference-to-ASR word alignment

The pipeline normalizes text and aligns the reference passage against
the recognized transcript using minimum edit distance. Operations
include: - `equal`: normalized tokens match. - `substitute`: a reference
token aligns with a different recognized token. - `delete`: a reference
token has no aligned ASR token. - `insert`: an ASR token has no aligned
reference token.

The report includes word edit distance and a WER-like value calculated
as edit distance divided by the number of reference words.

This is a **sequence comparison**, not acoustic forced alignment. A
matching token does not prove that its timestamp accurately covers the
word, and a mismatch does not prove that the reader made an error.

### Stage 4 --- POWSM-CTC phone recognition

The pipeline runs the ESPnet POWSM-CTC phone recognizer on the prepared
audio. The current implementation processes chunks, with a configured
chunk size of **20 seconds**, and retains raw chunk outputs and parsed
observed phone tokens.

This is not equivalent to real-time streaming. Live streaming must
handle partial inputs, revisions, chunk boundaries, and timing across
incoming audio. The current phone-recognition flow does not itself
provide reliable word-level phone boundaries.

### Stage 5 --- Expected pronunciation with eSpeak-NG

For each normalized reference word, the pipeline calls eSpeak-NG using
the `en-us` voice and requests IPA output. The IPA is normalized and
tokenized into a phone-like sequence.

eSpeak-NG provides a **pronunciation baseline**, not ground truth for a
particular child. Accents, acceptable pronunciation variants, and
differences in model conventions can affect comparisons.

### Stage 6 --- Phone-sequence alignment

The pipeline aligns expected phone tokens against POWSM-CTC observed
tokens using sequence alignment. It records operations, edit distance,
and expected/observed phone counts.

This stage is preliminary. The tools may represent sounds differently;
tokenization and normalization are not yet validated comprehensively.
Apparent mismatches may be caused by inventory or tokenization
differences rather than a reading error.

**Do not report phone edit distance as a validated reading-error rate**
until phone inventories, normalization, alignment, and references have
been reviewed against manually checked examples.

### Stage 7 --- Conservative event classification

  -----------------------------------------------------------------------
  Category                Current treatment       Limitation
  ----------------------- ----------------------- -----------------------
  Phonological            Low-confidence          Phone inventory,
  substitution            phone-alignment         normalization, and
                          candidates              alignment need
                                                  validation; model
                                                  errors can create false
                                                  positives.

  Hesitation / pause      Evaluated only when     Missing or inaccurate
                          actual word-level       times make this
                          timestamps are          unavailable or
                          available               unreliable. Default
                                                  threshold is 1000 ms
                                                  and needs calibration.

  Repetition              Candidate only when     ASR may suppress
                          repeated tokens appear  repetitions; no
                          in ASR transcript       candidate does not
                                                  prove none occurred.

  Visual reversal-related Not inferred from audio Requires independent
  confusion               phone mismatch alone    evidence from the
                                                  displayed letters/word
                                                  and learner response.

  Whole-word guessing     Not assigned without    A correct spoken word
                          independent evidence    alone cannot show
                                                  whether the learner
                                                  decoded or guessed it.

  Self-correction         Excluded by design      Not part of the current
                                                  MVP 1 output.
  -----------------------------------------------------------------------

These are candidate events, not diagnoses. Downstream code should
preserve category status, confidence, and supporting evidence.

## 4. Repository layout

``` text
repository/
├── ERIS_Error_Pipeline_Clean.ipynb
├── eris_fixes.py
├── README.md
└── eris_output/                 # generated locally; normally not committed
    ├── <recording_id>_16k.wav
    └── <recording_id>_eris_report.json
```

The notebook contains the integration flow. `eris_fixes.py` is the
companion file for phone-normalization/parsing fixes developed during
experimentation. Keep both synchronized. Before merging, check whether
the latest fixes are imported or duplicated in notebook cells; avoid
maintaining two divergent implementations.

Do not commit child recordings, identifiable learner data, generated
audio, model weights, API keys, or large datasets. Use synthetic/sample
data or properly authorized, de-identified examples in the public
repository.

## 5. Environment and setup

The notebook currently targets a fresh Kaggle environment:

``` bash
pip install soundfile numpy pandas scipy espnet espnet_model_zoo moonshine-voice
apt-get update
apt-get install espeak-ng
```

The workflow uses Python, NumPy, pandas, SciPy, SoundFile, PyTorch
through model dependencies, Moonshine Voice, ESPnet/ESPnet Model Zoo,
and eSpeak-NG. Model downloads may require network access. Dependency
versions are not pinned in this README yet; capture and pin them after
the team confirms a stable environment.

### Configure a recording

In the notebook's run cell, set:

``` python
AUDIO_PATH = "/path/to/your/recording.wav"
REFERENCE_TEXT = "Paste the exact passage shown to the reader here."
EXTERNAL_ALIGNER_JSON = None
```

If `REFERENCE_TEXT` is empty, the notebook looks for a `.txt` file with
the same base name as the audio file. `EXTERNAL_ALIGNER_JSON` should
point only to real word-level timestamp JSON from an aligner.

Run the notebook from top to bottom in a fresh runtime. The current
POWSM chunk configuration is 20 seconds; verify the notebook's
input-length guard before relying on it in another environment.

### JSON report

The report is saved under `eris_output/` by default and currently uses
schema version `3.0-eris-integration`. It contains: - `recording`:
recording ID, paths, sample rate, duration, and reference text. -
`stages.audio`: preparation status and sample rates. - `stages.asr`:
transcript, runtime, timestamps and their source/status, word alignment,
edit distance, and WER-like value. - `stages.phonetics`: model name,
observed phones, raw chunks, parsed chunks, and runtime. -
`stages.expected_pronunciation`: eSpeak-NG IPA and phone tokens for each
reference word. - `stages.phone_alignment`: operations, edit distance,
and token counts. - `stages.classification`: word events, hesitation and
repetition candidates, category status, and evidence notes. -
`integration_notes`: caveats that downstream code should preserve.

Do not turn missing timestamps, unknown phones, or low-confidence
candidates into confirmed errors.

## 6. Current testing status

The notebook has been exercised as an integration scaffold, including a
test recording and JSON export. This shows that the stages can connect
and a report can be produced; it does **not** establish accuracy on
children's reading.

Clean adult speech such as LibriSpeech is useful for smoke-testing
mechanics, but not for validating ERIS on its target population. Build
an evaluation set pairing the exact reference passage with recordings
and human-reviewed event labels. Reviewers should inspect audio around
candidate timestamps and record uncertainty rather than forcing labels.

## 7. Known limitations

1.  No validated child-speech performance: adult read-speech smoke tests
    cannot establish accuracy for children or readers with dyslexia.
2.  ASR errors can masquerade as reading errors.
3.  Word-sequence alignment is not forced acoustic alignment.
4.  Phone alignment is preliminary; phone inventories may differ.
5.  eSpeak-NG is not speaker-specific ground truth.
6.  Timestamp coverage can be incomplete; hesitation analysis must be
    marked unavailable when genuine times are missing.
7.  Repetition can be missed if ASR collapses repeated speech.
8.  Visual reversal and whole-word guessing need independent visual/task
    evidence.
9.  This is not real-time yet; chunked phone inference is not a full
    streaming implementation.
10. No clinical claims: outputs are candidates for engineering
    evaluation and human review.

## 8. Immediate engineering priorities

### A. Calibrate the offline baseline

-   Inspect phone candidates word by word.
-   Review actual eSpeak and POWSM token strings before changing
    normalization.
-   Label each candidate as audible mismatch, model error,
    phone-inventory difference, or unresolved.
-   Audit word timestamps against audio; parser success does not
    guarantee accurate boundaries.
-   Validate the hesitation threshold on reviewed pauses.
-   Build a small gold set with reference words, reviewed timestamps,
    event labels, and reviewer confidence.
-   Measure precision and recall per supported category, including
    sample size and uncertainty.

### B. Measure real-time readiness

-   Benchmark audio preparation, Moonshine, POWSM-CTC, pronunciation
    generation, alignment, classification, and total runtime separately.
-   Record audio duration, environment, stage latency, total latency,
    and real-time factor (runtime divided by audio duration).
-   Prototype chunked input, partial transcripts, and transcript
    revisions.
-   Test chunk-boundary words/pauses, timestamp continuity,
    duplicate/missing words, and changes to earlier partial results.
-   Compare streaming outputs with the offline baseline on the same
    reviewed recordings.

### C. Prepare the passage library and integration contract

-   Create stable passage IDs and exact reference text.
-   Tag passages by intended reading profile, complexity, and
    instructional focus.
-   Version the schema and keep the reference text used in a session
    immutable.
-   Agree on the JSON contract between passage selection, recording, the
    error pipeline, and the application.
-   Keep the **passage library** separate from the **reviewed evaluation
    set**: one supplies reading material; the other tests whether
    pipeline outputs are correct.

## 9. Person 3 --- Reading passage library

**Goal:** Build a small, structured, reviewed library that ERIS can
select consistently for assessment and practice. This is not just a
folder of stories; it is a versioned content resource for the reading
interface, speech pipeline, assessment flow, and future adaptive
selector.

### Workstream 1 --- Define a schema

Each passage should have at least: - `passage_id`: stable unique ID. -
`title`: human-readable title. - `text`: exact text displayed to the
learner. - `language` and, if relevant, dialect/locale. -
`intended_profile`: one proposed profile or `unassigned`. -
`complexity`: documented level/score and the rule used to assign it. -
`instructional_focus`: primary skill targeted. - `word_count` and
sentence count, calculated consistently. - `source_type`: team-authored,
licensed, public-domain, or other documented source. -
`source_attribution` and `license` where applicable. - `review_status`,
`reviewer`, and `version`. - `notes`: ambiguous words, unusual names,
dialect, or pronunciation concerns.

Optional later fields: target phoneme patterns, multisyllabic words,
high-frequency words, nonword probes, comprehension questions, and
vocabulary notes. Only add these when the team has consistent annotation
rules.

### Workstream 2 --- Use the project's three passage dimensions

1.  **Reading Profile:** Emerging Decoder, Developing Decoder,
    Developing Reader, Growing Fluency, Independent Reader.
2.  **Passage Complexity:** a documented description of text difficulty.
3.  **Instructional Focus:** the skill the passage is meant to practice.

Do not collapse these into one vague Easy/Medium/Hard label. Two
passages can have similar complexity but different instructional
focuses. The profile names and any numerical bands are proposed design
elements, not validated clinical cutoffs; document provisional rules and
revise them when evidence is available.

### Workstream 3 --- Build a useful first batch

Start with a small reviewed MVP library, such as **3--5 passages per
proposed profile (15--25 total)**. This is a practical starting target,
not a validated requirement.

For each passage: - Keep content age-appropriate, respectful, and
engaging. - Use clear syntax and controlled difficulty for early
profiles. - Increase decoding and sentence demands gradually, not only
passage length. - Check that text does not unintentionally depend on
cultural knowledge, rare vocabulary, or unfamiliar names. - Review
punctuation, contractions, repeated words, and pronunciation variants. -
Confirm the displayed passage can be retrieved exactly, since the
pipeline compares speech against that reference. - Never silently edit a
passage after recordings are collected under its ID; create a new
version when text changes.

### Workstream 4 --- Support different assessment task types

The library should distinguish: - **Connected-text passages:** word
accuracy, reading rate, pauses, and fluency. - **Targeted word lists:**
focused decoding or spelling-to-sound patterns. - **Nonword probes:**
decoding rather than memorized word recognition. - **Comprehension
questions:** understanding for tasks that include comprehension. -
**Letter/visual discrimination tasks:** independent evidence for visual
reversal-related confusion; this cannot be inferred from audio alone.

A passage is not a substitute for a controlled word list or a visual
discrimination task.

### Workstream 5 --- Suggested repository structure

``` text
data/
├── passage_library.json
├── passage_library.csv
├── passage_schema.json
├── README.md
└── evaluation/
    ├── evaluation_manifest.csv
    └── annotation_guidelines.md
```

Keep exact text and metadata in the library. Keep sensitive child
recordings outside the public repository unless consent and access
controls permit storage. The evaluation manifest should map approved
recordings to passage IDs/versions without exposing personal data.

### Workstream 6 --- Coordinate with the other team members

-   Give Person 1A stable passage IDs and exact reference text for
    reviewed test cases.
-   Give Person 1B short and longer passages/recordings to test latency
    and chunk boundaries.
-   Agree with the integration owner on the passage lookup format and
    report fields.
-   Record passage ID **and version** for every evaluation recording.
-   Keep two resources distinct:
    -   **Passage library:** approved content for learners to read.
    -   **Evaluation set:** recordings and human-reviewed labels for
        measuring pipeline performance. Some passages may overlap, but
        the purpose and annotations differ.

### Person 3 deliverables

1.  Documented passage metadata schema.
2.  Versioned library of reviewed passages, initially around 15--25 as a
    practical MVP target.
3.  Rules for provisional profile, complexity, and instructional-focus
    tags.
4.  Source and licensing details for every passage.
5.  A small selection for pipeline smoke tests and latency tests.
6.  An evaluation manifest mapping recordings to exact passage
    IDs/versions.
7.  A short coverage/gaps report identifying what still needs expert
    review.

**Definition of done:** the application can request a passage by stable
ID, retrieve exact text and metadata, display it to the learner, and use
that same text/version as the reference for speech analysis. Another
teammate can add a passage by following the schema without asking how to
format it.

## 10. Suggested one-week plan

  --------------------------------------------------------------------------------
  Day               Person 1A --- Calibration  Person 1B ---     Person 3 ---
                                               Real-time         Passage library
                                               readiness         
  ----------------- -------------------------- ----------------- -----------------
  1                 Define annotation sheet    Define latency    Propose schema,
                    and review rules           measurements and  profile tags,
                                               benchmark         complexity and
                                               recordings        focus rules

  2                 Review phone mismatches    Benchmark each    Create first
                    and timestamp examples     current stage     passages and
                                                                 source/license
                                                                 records

  3                 Build reviewed labels and  Prototype chunked Validate text,
                    preliminary                audio and partial word counts,
                    precision/recall           transcript        metadata, and
                                               handling          progression

  4                 Re-test changed            Test chunk        Export JSON/CSV
                    thresholds/normalization   boundaries,       and evaluation
                    on fixed examples          revisions, and    manifest
                                               timestamp         
                                               continuity        

  5                 Write baseline results and Compare streaming Integrate passage
                    failure cases              output with       lookup and
                                               offline output    document content
                                                                 gaps
  --------------------------------------------------------------------------------

Use one fixed test set for regression testing. Do not change test labels
simply to make the pipeline look better; record disagreements and
unresolved examples.

## 11. Merge checklist

-   [ ] Run the notebook from top to bottom in a fresh runtime.
-   [ ] Commit `ERIS_Error_Pipeline_Clean.ipynb` and `eris_fixes.py`
    together.
-   [ ] Resolve duplicated or unsynchronized phone-normalization logic.
-   [ ] Confirm JSON schema and timestamp status are preserved.
-   [ ] Inspect unknown phone tokens and false-positive examples.
-   [ ] Keep model outputs, large datasets, private recordings, and
    generated artifacts out of Git unless explicitly intended and
    permitted.
-   [ ] Pin dependency versions after the environment is stable.
-   [ ] Include the passage schema and sample metadata.
-   [ ] Document limitations and avoid claims of clinical validity.
-   [ ] Run a fixed regression set before merging future changes.

## 12. Terminology

-   **ASR:** Automatic Speech Recognition; estimates the words spoken in
    audio.
-   **Reference passage:** Exact text displayed to the learner.
-   **Word-sequence alignment:** Matches reference tokens to ASR tokens
    using sequence edits; it does not locate acoustic boundaries.
-   **Phone:** A speech-sound unit represented here with phone/IPA-like
    tokens.
-   **Phone candidate:** Possible discrepancy between expected and
    observed phone sequences; not necessarily a confirmed reading error.
-   **Precision:** Of events flagged by the system, the proportion
    reviewers confirm.
-   **Recall:** Of events reviewers identify, the proportion the system
    flags.
-   **Real-time factor (RTF):** Processing time divided by audio
    duration. RTF below 1 means a stage processed faster than the audio
    duration in that setup; user-perceived delay also depends on
    chunking and waiting for enough audio.
-   **Smoke test:** Checks whether components run together; it does not
    establish accuracy.

------------------------------------------------------------------------

## Current project principle

**First make the evidence trustworthy, then make it fast, and keep
reading content controlled and versioned.** ERIS should adapt using
evidence with explicit uncertainty, not treat every model mismatch as a
reading difficulty.
