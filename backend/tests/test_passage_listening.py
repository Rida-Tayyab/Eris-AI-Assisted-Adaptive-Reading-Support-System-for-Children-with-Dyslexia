"""ASM-7: passage listening. The child reads the passage once; Stage 3 accuracy and Stage 4
speed and pauses both come from that one reading (one administer_connected_text call).

The metrics are checked on a hand-made reading with known word timings, put through the real
word alignment (eris.pipeline, no models). The capture loop and the server run in fake mode,
as in test_live_listening.py: CI has no microphone, sounddevice, torch or NeMo.
"""
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from eris.assessment_config import guessing_min_distinct_wrong_words
from eris.pipeline import DEFAULT_CFG, passage_reading_metrics, word_events_from_alignment

from app.config import load_config
from app.speech import worker
from tests.reading_helpers import free_port
from tests.test_live_listening import LOUD, QUIET, SETTINGS, blocks, post

CONFIG = load_config()
LONG_PAUSE_MS = CONFIG["stage4"]["long_pause_ms"]
FILLERS = CONFIG["asr"]["filler_words"]
MIN_WRONG = guessing_min_distinct_wrong_words(CONFIG)
BLOCKS_PER_S = round(1 / SETTINGS.block_s)

PASSAGE = "A big dog ran to my red barn and sat."


def metrics(heard: list[tuple[str, float, float]], passage: str = PASSAGE, **kwargs) -> dict:
    timed = [{"word": w, "start": s, "end": e} for w, s, e in heard]
    events, extra = word_events_from_alignment(passage.rstrip(".").split(), timed, DEFAULT_CFG)
    return passage_reading_metrics(passage, events, extra, LONG_PAUSE_MS, MIN_WRONG,
                                   filler_words=FILLERS, **kwargs)


# --- acceptance: a reading with known word timings, checked by hand ------------------------------

# "A big dog ran to my red barn and sat." (10 words). The child says "bog" then "dog"
# (a self-correction), stops for 3 s after "to", says "rid" for "red", and stops after "barn":
# "and" and "sat" are never reached.
READING = [
    ("a", 0.0, 0.3), ("big", 0.5, 0.8), ("bog", 1.0, 1.3), ("dog", 1.5, 1.8),
    ("ran", 2.0, 2.3), ("to", 2.5, 2.8),
    ("my", 5.8, 6.1),  # 5.8 - 2.8 = a 3.0 s pause
    ("rid", 6.3, 6.6), ("barn", 6.8, 7.1),
]


def test_acceptance_a_reading_with_known_timings_gives_hand_checked_numbers():
    m = metrics(READING)
    # Correct: a, big, dog, ran, to, my, barn = 7. Wrong: red (misread), and, sat (not reached).
    assert (m["words_total"], m["words_correct"]) == (10, 7)
    # Speech time: first word start 0.0 s to last word end 7.1 s = 7100 ms.
    # WPM = 7 words correct / (7.1 s / 60) = 59.15... -> 59.2
    assert m["speech_ms"] == 7100
    assert m["wpm"] == 59.2
    # Gaps between words are 0.2 s, except 2.8 s -> 5.8 s: one long pause of 3000 ms.
    assert (m["long_pauses"], m["long_pause_total_ms"]) == (1, 3000)
    assert m["self_correction_count"] == 1  # "bog ... dog"
    assert m["first_word_start_s"] == 0.0


def test_words_not_reached_count_as_omissions():
    m = metrics(READING[:2])  # "a big", then nothing
    assert (m["words_total"], m["words_correct"]) == (10, 2)
    events, _ = word_events_from_alignment(PASSAGE.rstrip(".").split(),
                                           [{"word": w, "start": s, "end": e}
                                            for w, s, e in READING[:2]], DEFAULT_CFG)
    assert [e["status"] for e in events[2:]] == ["omitted"] * 8


def test_a_pause_is_long_only_when_it_is_over_long_pause_ms():
    edge = LONG_PAUSE_MS / 1000
    at_mark = metrics([("a", 0.0, 0.3), ("big", 0.3 + edge, 0.6 + edge)])
    over = metrics([("a", 0.0, 0.3), ("big", 0.301 + edge, 0.6 + edge)])
    assert (at_mark["long_pauses"], at_mark["long_pause_total_ms"]) == (0, 0)
    assert (over["long_pauses"], over["long_pause_total_ms"]) == (1, LONG_PAUSE_MS + 1)


def test_a_pause_before_an_extra_word_counts_too():
    # "a ... (2 s) ... bog dog": the long pause is before the wrong attempt, not before "dog".
    m = metrics([("a", 0.0, 0.3), ("big", 0.5, 0.8), ("bog", 2.8, 3.1), ("dog", 3.3, 3.6)])
    assert (m["long_pauses"], m["long_pause_total_ms"]) == (1, 2000)


def test_wpm_counts_only_words_read_correctly():
    all_right = metrics([(w, k * 0.5, k * 0.5 + 0.4) for k, w in
                         enumerate(PASSAGE.rstrip(".").lower().split())])
    assert all_right["words_correct"] == 10
    assert all_right["speech_ms"] == 4900
    assert all_right["wpm"] == round(10 * 60000 / 4900, 1)


def test_no_word_timings_fall_back_to_the_recorded_speech_time():
    m = metrics([("a", None, None), ("big", None, None)], fallback_speech_ms=3000)
    assert (m["words_correct"], m["speech_ms"], m["wpm"]) == (2, 3000, 40.0)
    assert (m["long_pauses"], m["first_word_start_s"]) == (0, None)


NOTHING_READ = {"words_total": 0, "words_correct": 0, "speech_ms": 0, "wpm": 0.0,
                "long_pauses": 0, "long_pause_total_ms": 0, "self_correction_count": 0,
                "first_word_start_s": None}


def test_sound_with_no_words_is_no_reading_not_a_reading_of_zero():
    """A cough loud enough to start the recording, but no words: words_total 0, which the
    backend scores as no_response (ASM-2), not as a 0% reading that fails Stage 3."""
    assert metrics([], fallback_speech_ms=400) == NOTHING_READ


def test_only_filler_words_is_no_reading():
    assert metrics([("um", 0.0, 0.3), ("uh", 1.0, 1.2)]) == NOTHING_READ


def test_one_real_word_is_a_reading():
    m = metrics([("a", 0.0, 0.3), ("um", 0.5, 0.7)])
    assert (m["words_total"], m["words_correct"]) == (10, 1)
    m = metrics([("um", 0.0, 0.3), ("cow", 0.5, 0.7)])  # a wrong word is still reading
    assert (m["words_total"], m["words_correct"]) == (10, 0)


# --- acceptance: a 3 s pause mid-passage does not end the recording -------------------------------


def passage_capture(read_block):
    return worker.capture_answer(read_block, SETTINGS, SETTINGS.passage_end_silence_s,
                                 SETTINGS.max_passage_s)


def test_acceptance_a_3s_pause_does_not_end_the_passage_recording():
    one_s, pause = BLOCKS_PER_S, 3 * BLOCKS_PER_S
    read_block, read = blocks(*[LOUD] * one_s, *[QUIET] * pause, *[LOUD] * one_s)
    answer = passage_capture(read_block)
    # Both bursts are in the recording; it ends only after passage_end_silence_s of quiet.
    assert answer.speech_ms == 5000
    end_silence = SETTINGS.blocks(SETTINGS.passage_end_silence_s)
    assert read["blocks"] == one_s + pause + one_s + end_silence
    assert answer.audio.size == read["blocks"] * SETTINGS.block_frames


def test_the_same_pause_would_end_a_single_word_answer():
    read_block, _ = blocks(*[LOUD] * BLOCKS_PER_S, *[QUIET] * (3 * BLOCKS_PER_S), LOUD)
    assert worker.capture_answer(read_block, SETTINGS).speech_ms == 1000


def test_a_passage_recording_stops_at_max_passage_s():
    read_block, read = blocks(*[LOUD] * 10_000)
    answer = passage_capture(read_block)
    assert answer.speech_ms == SETTINGS.max_passage_s * 1000
    assert read["blocks"] == SETTINGS.blocks(SETTINGS.max_passage_s)


def test_the_time_before_reading_starts_is_measured_from_the_start_of_listening():
    read_block, _ = blocks(*[QUIET] * 12, *[LOUD] * 5)  # 1.2 s before the first loud block
    answer = passage_capture(read_block)
    assert (answer.onset_ms, answer.audio_start_ms) == (1200, 1100)  # one block kept before


def test_passage_settings_come_from_config():
    live = CONFIG["live_mic"]
    assert live["passage_end_silence_s"] == 5
    assert SETTINGS.passage_end_silence_s == 5 and SETTINGS.max_passage_s == live["max_passage_s"]
    assert {"live_mic.passage_end_silence_s", "live_mic.max_passage_s"} <= set(
        CONFIG["provisional"])


# --- /listen-passage, in fake mode ---------------------------------------------------------------


@pytest.fixture
def fake_worker(monkeypatch) -> Iterator:
    for name in ("sounddevice", "torch", "nemo", "transformers"):
        monkeypatch.setitem(sys.modules, name, None)
    made = []

    def make(answers: list[str] = ()):
        listening, engine = worker.fake_listening(SETTINGS, list(answers))
        server, w = worker.serve(free_port(), lambda: worker.fake_assess, listening=listening)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        w._ready.wait(5)
        made.append(server)
        return w, engine, f"http://127.0.0.1:{server.server_address[1]}"

    yield make
    for server in made:
        server.shutdown()
        server.server_close()


FAKE_PASSAGE = "The cat sat on the mat and ran to the sun."  # 11 words


def passage_body(text: str = FAKE_PASSAGE, item_id="S3_01") -> dict:
    return {"passage_text": text, "item_id": item_id}


def test_reading_the_passage_gives_stage3_and_stage4_from_one_model_run(fake_worker):
    _, engine, url = fake_worker(["c"])
    status, body = post(url, "/listen-passage", passage_body())
    assert status == 200 and body["heard"] is True
    # Acceptance: the models run once per passage, and never the separate fluency scorer.
    assert [c[0] for c in engine.calls] == ["administer_connected_text"]
    # The fake mic's 3 s pause did not end the recording: both bursts reached the models.
    assert engine.calls[0][4] >= 5 * SETTINGS.sample_rate
    r = body["passage_result"]
    # Fake reading: 11 words 0.4 s apart (0.3 s long), 3 s extra before word 6 (index 5):
    # word 5 ends 1.9 s, word 6 starts 5.0 s (a 3.1 s pause); the last word ends 7.3 s.
    assert (r["words_total"], r["words_correct"]) == (11, 11)
    assert (r["long_pauses"], r["long_pause_total_ms"]) == (1, 3100)
    assert body["speech_ms"] == 7300
    assert r["wpm"] == round(11 * 60000 / 7300, 1)
    assert (r["self_correction_count"], r["time_to_first_speech_ms"]) == (0, 0)
    assert (r["asr_model"], r["pipeline_version"]) == (worker.FakeEngine.MODELS["word"], "fake")
    assert body["models"] == worker.FakeEngine.MODELS  # ASM-8: both models are named
    assert body["candidate_errors"] == [] and len(body["word_events"]) == 11


def test_a_misread_word_is_not_counted_correct(fake_worker):
    _, _, url = fake_worker(["w"])
    r = post(url, "/listen-passage", passage_body())[1]["passage_result"]
    assert (r["words_total"], r["words_correct"]) == (11, 10)


def test_saying_nothing_is_not_heard_and_runs_no_model(fake_worker):
    _, engine, url = fake_worker(["n"])
    assert post(url, "/listen-passage", passage_body()) == (200, {"heard": False})
    assert engine.calls == []


@pytest.mark.parametrize(
    "body",
    [{"item_id": "S3_01"}, passage_body(text="  "), passage_body(item_id=True), ["x"]],
    ids=["no_text", "blank_text", "bad_item_id", "not_an_object"],
)
def test_a_bad_passage_request_is_400(fake_worker, body):
    _, engine, url = fake_worker(["c"])
    assert post(url, "/listen-passage", body)[0] == 400
    assert engine.calls == []


def test_the_microphone_is_shared_with_the_item_routes(fake_worker):
    w, _, url = fake_worker(["c"])
    w._mic.acquire()  # an item or mic check in progress
    try:
        assert post(url, "/listen-passage", passage_body())[0] == 409
    finally:
        w._mic.release()


def test_a_model_failure_is_an_error_never_not_heard(fake_worker):
    w, _, url = fake_worker(["c"])

    def broken(*args, **kwargs):
        raise RuntimeError("model crashed")

    w._engine = type("Broken", (), {"administer_connected_text": staticmethod(broken)})()
    status, body = post(url, "/listen-passage", passage_body())
    assert status == 500 and "model crashed" in body["error"]


def test_the_passage_is_not_a_listen_item_call(fake_worker):
    _, engine, url = fake_worker(["c"])
    item = {"engine_call": "administer_connected_text", "target": "x", "item_id": "S3"}
    assert post(url, "/listen-item", item)[0] == 400
    assert engine.calls == []


def test_the_real_engine_never_offers_the_fluency_scorer():
    real = worker.RealEngine.__new__(worker.RealEngine)  # no models loaded
    with pytest.raises(AttributeError):
        real.administer_fluency  # noqa: B018


def test_the_connected_text_scorer_runs_the_models_once():
    """eris_assessment loads torch, which CI does not install: read the source instead."""
    root = Path(worker.REPO_ROOT)
    scorers = (root / "eris_assessment" / "scorers.py").read_text(encoding="utf-8")
    body = scorers.split("def score_connected_text", 1)[1].split("\ndef ", 1)[0]
    assert body.count("service.assess(") == 1
    for kept in ("extra_words", "candidate_errors", "asr_model"):
        assert f'"{kept}"' in body  # what the worker needs, from that one run
    code = [line.split("#")[0] for line in
            (root / "backend" / "app" / "speech" / "worker.py").read_text("utf-8").splitlines()]
    assert not any("administer_fluency(" in line for line in code)
