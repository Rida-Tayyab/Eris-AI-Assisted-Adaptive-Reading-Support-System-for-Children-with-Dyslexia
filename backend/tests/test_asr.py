"""D3-2: the ASR interface, FakeASR, word-mode judging and backend selection.

Everything here runs on FakeASR and plain numpy: no model download, no network. The one test
that runs the real model is marked slow and skips itself when the model is not installed.
"""
import copy
from types import SimpleNamespace

import numpy as np
import pytest

from app.assessment.scoring import SpeechInput, score_speech_response
from app.config import get_config
from app.speech import asr
from app.speech.asr import (
    ANALYSIS_VERSION,
    SCRIPTED_RESULTS_PATH,
    ASRConfigError,
    ASRMode,
    ASRResult,
    ASRWord,
    FakeASR,
    FakeASRKeyError,
    RealASR,
    ctc_forced_align,
    judged_for_scoring,
    load_fake_results,
    make_asr_backend,
    model_spec,
    pipeline_version,
    to_speech_words,
)
from app.speech.pipeline import ASRSpeechPipeline


@pytest.fixture
def cfg() -> dict:
    return copy.deepcopy(get_config())


@pytest.fixture
def scripted() -> FakeASR:
    return FakeASR.from_file(SCRIPTED_RESULTS_PATH)


def _audio(trim_offset_ms=0, ttfs=0, speech_ms=0):
    return SimpleNamespace(path=None, trim_offset_ms=trim_offset_ms,
                           time_to_first_speech_ms=ttfs, speech_duration_ms=speech_ms)


def _score(words, expected, cfg, speech_ms=400):
    return score_speech_response(expected, [], SpeechInput(to_speech_words(words), speech_ms), cfg)


# --- FakeASR -----------------------------------------------------------------------------------


def test_fake_returns_the_scripted_result_for_its_key(scripted):
    r = scripted.transcribe(None, "word", "sun")
    assert r.transcript == "sun" and r.expected_fit == 0.95
    assert r.words == (ASRWord("sun", 120, 520, 0.93),)
    assert (r.mode, r.expected_text, r.model_name) == (ASRMode.WORD, "sun", "fake")
    assert scripted.calls == ["word:sun"]


def test_fake_key_ignores_case_and_punctuation(scripted):
    assert scripted.transcribe(None, "passage", "The cat sat on the mat.").transcript == (
        "the cat sat on the mat"
    )


def test_fake_explicit_key(scripted):
    assert scripted.transcribe(None, "word", "anything", key="word:ship").transcript == "sip"


def test_fake_fails_clearly_for_an_unknown_key(scripted):
    with pytest.raises(FakeASRKeyError, match="'word:zebra'.*known: .*word:sun"):
        scripted.transcribe(None, "word", "zebra")


def test_echo_fallback_hears_the_expected_text():
    r = FakeASR.echo().transcribe(_audio(trim_offset_ms=440, ttfs=500, speech_ms=800),
                                  "word", "hello")
    assert [w.word for w in r.words] == ["hello"]
    assert r.words[0].start_ms == 60 and r.words[0].end_ms == 860  # trimmed-clip time


def test_scripted_file_loads_and_is_valid():
    results = load_fake_results(SCRIPTED_RESULTS_PATH)
    assert {"word:sun", "word:dap", "word:blim", "word:ship", "word:frog"} <= set(results)
    for r in results.values():
        assert all(0 <= w.confidence <= 1 for w in (*r.words, *r.alignment))


def test_confidence_outside_0_1_is_refused():
    with pytest.raises(ValueError):
        ASRWord("x", 0, 10, 1.2)


# --- pipeline_version --------------------------------------------------------------------------


def test_pipeline_version_names_model_version_and_analysis_code():
    v = pipeline_version("wav2vec2-base-960h", "abc123")
    assert v == f"wav2vec2-base-960h@abc123+{ANALYSIS_VERSION}"


def test_pipeline_version_changes_with_model_name_or_version():
    base = pipeline_version("m", "1")
    assert pipeline_version("n", "1") != base
    assert pipeline_version("m", "2") != base
    one, two = FakeASR(model_version="1"), FakeASR(model_version="2")
    assert one.pipeline_version() != two.pipeline_version()


def test_pipeline_version_changes_with_analysis_code(monkeypatch):
    before = pipeline_version("m", "1")
    monkeypatch.setattr(asr, "ANALYSIS_VERSION", "asr-999")
    assert pipeline_version("m", "1") != before


def test_real_backend_version_comes_from_the_pinned_revision(cfg):
    spec = model_spec(cfg["asr_backend"], None)
    backend = RealASR(spec, cfg["asr_backend"])
    assert backend.pipeline_version() == pipeline_version(spec.name, spec.revision)
    assert not backend.loaded  # building it loads nothing


# --- Mapping to SpeechInput --------------------------------------------------------------------


def test_mapping_keeps_words_timings_and_confidence():
    words = [ASRWord("the", 300, 420, 0.95), ASRWord("cat", 460, 760, 0.5)]
    out = to_speech_words(words)
    assert [(w.word, w.start, w.end, w.confidence) for w in out] == [
        ("the", 0.3, 0.42, 0.95), ("cat", 0.46, 0.76, 0.5)
    ]


def test_shifted_moves_words_and_alignment(scripted):
    r = scripted.transcribe(None, "passage", "the cat sat on the mat").shifted(1000)
    assert r.words[0].start_ms == 1300 and r.alignment[-1].end_ms == 2760


# --- Word mode ---------------------------------------------------------------------------------


def test_a_nonword_heard_as_said_is_not_replaced(scripted, cfg):
    r = scripted.transcribe(None, "word", "dap")
    judged = judged_for_scoring(r, cfg["asr_backend"]["word_fit"])
    assert [w.word for w in judged] == ["dap"]
    assert _score(judged, "dap", cfg).correct is True


def test_a_nonword_turned_into_a_real_word_is_judged_by_its_fit(scripted, cfg):
    r = scripted.transcribe(None, "word", "blim")
    assert r.transcript == "blame"  # the free transcript is kept as heard
    judged = judged_for_scoring(r, cfg["asr_backend"]["word_fit"])
    assert [w.word for w in judged] == ["blim"]
    assert _score(judged, "blim", cfg).correct is True


def test_a_poor_fit_is_reported_and_counts_as_a_different_word(scripted, cfg):
    r = scripted.transcribe(None, "word", "ship")
    assert r.expected_fit < cfg["asr_backend"]["word_fit"]["reject_max"]
    assert r.details()["expected_fit"] == 0.04
    verdict = _score(judged_for_scoring(r, cfg["asr_backend"]["word_fit"]), "ship", cfg)
    assert (verdict.status, verdict.correct, verdict.said_word) == ("scored", False, "sip")


def test_an_unsure_fit_is_not_scored_wrong(scripted, cfg):
    r = scripted.transcribe(None, "word", "frog")
    judged = judged_for_scoring(r, cfg["asr_backend"]["word_fit"])
    assert judged[0].confidence == pytest.approx(0.3)
    verdict = _score(judged, "frog", cfg)
    assert (verdict.status, verdict.unscorable_reason) == ("unscorable", "low_confidence")


def test_without_a_fit_score_the_free_words_stand(cfg):
    r = ASRResult((ASRWord("vogue", 0, 300, 0.9),), "vogue", "m", "1", 5, ASRMode.WORD, "vog")
    assert judged_for_scoring(r, cfg["asr_backend"]["word_fit"]) == r.words


def test_fit_thresholds_come_from_config(scripted, cfg):
    cfg["asr_backend"]["word_fit"]["accept_min"] = 0.25
    judged = judged_for_scoring(scripted.transcribe(None, "word", "frog"),
                                cfg["asr_backend"]["word_fit"])
    assert judged[0].confidence == pytest.approx(0.3) and judged[0].word == "frog"


# --- The pipeline the audio endpoint uses ------------------------------------------------------


def test_pipeline_moves_times_back_to_recording_time(scripted, cfg):
    heard = ASRSpeechPipeline(scripted, cfg).hear_word(_audio(trim_offset_ms=440), "sun")
    assert (heard.words[0].start, heard.words[0].end) == (0.56, 0.96)
    assert heard.details["transcript"] == "sun" and heard.details["expected_fit"] == 0.95


def test_pipeline_passage_counts_sure_aligned_words(scripted, cfg):
    heard = ASRSpeechPipeline(scripted, cfg).hear_passage(_audio(), "The cat sat on the mat.")
    assert (heard.words_total, heard.words_correct) == (6, 6)


def test_pipeline_reports_the_backends_version(scripted, cfg):
    p = ASRSpeechPipeline(scripted, cfg)
    assert (p.asr_model, p.pipeline_version) == ("fake", scripted.pipeline_version())


# --- Backend selection -------------------------------------------------------------------------


def test_fake_backend_by_default(cfg):
    assert isinstance(make_asr_backend("fake", None, cfg["asr_backend"]), FakeASR)


def test_real_backend_is_selected_by_name_and_model(cfg):
    b = make_asr_backend("real", "faster-whisper-medium", cfg["asr_backend"])
    assert isinstance(b, RealASR) and b.model_name == "faster-whisper-medium"
    assert make_asr_backend("REAL", None, cfg["asr_backend"]).model_name == (
        cfg["asr_backend"]["default_model"]
    )


def test_unknown_backend_fails_clearly(cfg):
    with pytest.raises(ASRConfigError, match="ASR_BACKEND must be one of fake, real, got 'gpu'"):
        make_asr_backend("gpu", None, cfg["asr_backend"])


def test_unknown_model_fails_clearly(cfg):
    with pytest.raises(ASRConfigError, match="ASR_MODEL 'nope' is not in asr_backend.models"):
        make_asr_backend("real", "nope", cfg["asr_backend"])


def test_unknown_engine_fails_clearly(cfg):
    cfg["asr_backend"]["models"]["x"] = {"engine": "magic", "hf_id": "a/b", "revision": "1"}
    with pytest.raises(ASRConfigError, match="engine must be one of"):
        make_asr_backend("real", "x", cfg["asr_backend"])


def test_app_startup_fails_on_an_unknown_backend(monkeypatch):
    from app.main import create_app

    monkeypatch.setenv("ASR_BACKEND", "whisperish")
    with pytest.raises(ASRConfigError, match="ASR_BACKEND"):
        create_app()


def test_app_uses_the_configured_backend(monkeypatch):
    from app.main import create_app

    monkeypatch.setenv("ASR_BACKEND", "fake")
    monkeypatch.setenv("ASR_FAKE_RESULTS", str(SCRIPTED_RESULTS_PATH))
    backend = create_app().state.asr_backend
    assert isinstance(backend, FakeASR) and "word:sun" in backend.results


# --- CTC forced alignment (the fit score of the real engine) -----------------------------------


def _frames(rows: list[int], n_tokens: int = 4, p: float = 0.9) -> np.ndarray:
    lp = np.full((len(rows), n_tokens), np.log((1 - p) / (n_tokens - 1)))
    lp[np.arange(len(rows)), rows] = np.log(p)
    return lp


def test_forced_alignment_follows_the_frames():
    # blank=0; tokens 1,2 ("a","b"): frames say blank a a blank b blank
    lp = _frames([0, 1, 1, 0, 2, 0])
    path, total = ctc_forced_align(lp, [1, 2], blank=0)
    assert path.tolist() == [-1, 0, 0, -1, 1, -1]
    assert total == pytest.approx(6 * np.log(0.9))


def test_forced_alignment_needs_a_blank_between_repeated_tokens():
    path, _ = ctc_forced_align(_frames([1, 0, 1]), [1, 1], blank=0)
    assert path.tolist() == [0, -1, 1]
    # Two frames cannot hold "a a": the blank between them needs a frame of its own.
    assert ctc_forced_align(_frames([1, 1]), [1, 1], blank=0)[0] is None


def test_forced_alignment_of_the_wrong_text_scores_lower():
    lp = _frames([0, 1, 1, 0, 2, 0])
    assert ctc_forced_align(lp, [1, 3], 0)[1] < ctc_forced_align(lp, [1, 2], 0)[1]


# --- Real model smoke test ---------------------------------------------------------------------


@pytest.mark.slow
def test_real_model_returns_the_interface_shape(cfg):
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from tests import audio_fixtures as af

    backend = RealASR(model_spec(cfg["asr_backend"], None), cfg["asr_backend"],
                      local_files_only=True)  # never download in the test suite
    try:
        backend.load()
    except OSError as exc:  # not in the local model cache
        pytest.skip(f"real ASR model not installed: {exc}")
    x = af.speech_samples().astype(np.float32)
    for mode, text in ((ASRMode.WORD, "hello"), (ASRMode.PASSAGE, "hello there")):
        r = backend.transcribe(x, mode, text)
        assert r.model_name == backend.model_name and r.model_version == backend.model_version
        assert r.processing_ms >= 0 and isinstance(r.transcript, str)
        assert all(0 <= w.confidence <= 1 and w.start_ms <= w.end_ms for w in r.words)
    assert r.alignment or r.words or r.transcript == ""
    fit = backend.transcribe(x, ASRMode.WORD, "hello").expected_fit
    assert fit is not None and 0 <= fit <= 1
