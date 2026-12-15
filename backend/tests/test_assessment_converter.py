"""ASM-8: the speech client and the converter (worker answer -> stored answer).

The worker answers in tests/fixtures/worker_answers/ are saved in the exact shape the worker
returns (/listen-item: TaskResult as JSON; /listen-passage: passage_result). They are written by
hand from the scorers' code, because CI has no speech models (no torch) to record real ones.
"""
import json
import threading
from pathlib import Path

import pytest

from app.api.sessions import ErrorEventIn
from app.assessment.scoring import SpeechInput, SpeechWord, score_speech_response
from app.config import load_config
from app.speech import assessment_converter as conv
from app.speech import worker
from app.speech.client import (
    AsrClient,
    AsrMicBusy,
    AsrRejectedAudio,
    AsrUnavailable,
    listen_timeout_s,
)
from tests.reading_helpers import free_port
from tests.test_api_sessions import _client, _item_rows, _new_child, _rows, sim

CONFIG = load_config()
ANSWERS = Path(__file__).parent / "fixtures" / "worker_answers"
NEMOTRON = "nvidia/nemotron-speech-streaming-en-0.6b"
PASKETTI = "drivendata/pasketti-phonetic"
SIX = {"phonological_substitution", "visual_reversal", "whole_word_guessing", "hesitation",
       "repetition", "omission"}
CONF = CONFIG["error_signals"]["reliability_confidence"]


def answer(name: str) -> dict:
    return json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8"))


def judged(result, target: str, accepted=()) -> tuple[bool, str | None]:
    """What the backend's own scorer makes of the converted words."""
    words = [SpeechWord(w.word, w.start, w.end, w.confidence) for w in result.words]
    verdict = score_speech_response(target, accepted,
                                    SpeechInput(words, result.speech_duration_ms), CONFIG)
    return verdict.correct, verdict.said_word


# --- acceptance: one row per task code ------------------------------------------------------------

ITEM_CASES = [
    # fixture, task, target, words heard (in order), backend verdict, self_corrected, model,
    # error events (type, confidence), detail types (not counted)
    ("1A_sounded_out", "1A", "cat", ["c", "a", "t", "cat"], True, False, NEMOTRON, [], []),
    ("1A_no_timings", "1A", "sun", ["fun"], False, False, NEMOTRON, [], []),
    # 1B and 1C are sounds: judged by Pasketti, stored as the answer or not decoded (as 2E).
    ("1B_correct", "1B", "cat", ["cat"], True, False, PASKETTI, [], []),
    ("1B_wrong", "1B", "frog", [conv.NONWORD_NOT_DECODED], False, False, PASKETTI, [], []),
    ("1C_correct", "1C", "sh", ["sh"], True, False, PASKETTI, [], []),
    ("1C_wrong", "1C", "m", [conv.NONWORD_NOT_DECODED], False, False, PASKETTI, [], []),
    ("1D_self_corrected", "1D", "dog", ["bog", "dog"], True, True, NEMOTRON, [], ["insertion"]),
    ("2A_repetition", "2A", "the", ["the", "the"], True, False, NEMOTRON,
     [("repetition", CONF["medium"])], []),
    ("2B_substitution", "2B", "ship", ["chip"], False, False, NEMOTRON,
     [("phonological_substitution", CONF["medium"]), ("phonological_substitution", CONF["low"])],
     ["word_substitution"]),
    ("2C_reversal", "2C", "bad", ["dad"], False, False, NEMOTRON,
     [("visual_reversal", CONF["candidate"])], []),
    ("2D_correct_unknown_label", "2D", "because", ["because"], True, False, NEMOTRON, [],
     ["mumbling"]),
    ("2E_correct", "2E", "zib", ["zib"], True, False, PASKETTI, [], []),
    ("2E_wrong", "2E", "zib", [conv.NONWORD_NOT_DECODED], False, False, PASKETTI, [], []),
]


@pytest.mark.parametrize(
    ("name", "task", "target", "words", "correct", "self_corrected", "model", "events", "detail"),
    ITEM_CASES, ids=[c[0] for c in ITEM_CASES],
)
def test_each_spoken_task_converts_to_a_speech_result(name, task, target, words, correct,
                                                      self_corrected, model, events, detail):
    got = conv.speech_result(task, answer(name), target, CONFIG)
    assert [w.word for w in got.words] == words
    # The backend judges the words itself, and agrees with the worker's verdict.
    assert judged(got, target)[0] is correct is answer(name)["task_result"]["correct"]
    assert got.self_corrected is self_corrected
    assert got.asr_model == model
    assert got.speech_duration_ms == answer(name)["speech_ms"]
    assert [(e.error_type, e.confidence) for e in got.error_events] == events
    assert [d["type"] for d in got.error_detail] == detail
    # Nemotron gives no per-word confidence: never invented.
    assert all(w.confidence is None for w in got.words)


def test_words_keep_their_timings():
    got = conv.speech_result("1D", answer("1D_self_corrected"), "dog", CONFIG)
    assert [(w.start, w.end) for w in got.words] == [(0.4, 0.72), (1.12, 1.44)]
    untimed = conv.speech_result("1A", answer("1A_no_timings"), "sun", CONFIG)
    assert [(w.start, w.end) for w in untimed.words] == [(None, None)]


def test_a_nonword_is_never_given_a_word_transcript():
    """2E: Pasketti judges the phones. The stored word is the nonword (right) or a marker no
    item accepts (wrong), with the phones' time span."""
    right = conv.speech_result("2E", answer("2E_correct"), "zib", CONFIG)
    assert (right.words[0].start, right.words[0].end) == (0.36, 0.72)
    wrong = conv.speech_result("2E", answer("2E_wrong"), "zib", CONFIG)
    assert [w.word for w in wrong.words] == [conv.NONWORD_NOT_DECODED]
    # The marker never matches a nonword (letters only, no spaces) in the backend's scorer.
    for nonword in ("zib", "notdecoded", "not", "decoded"):
        assert judged(wrong, nonword)[0] is False


PASSAGE_CASES = [
    # fixture, words_total, words_correct, wpm, long pauses, events, detail types
    ("S3_passage", 10, 7, 59.2, 1,
     [("hesitation", CONF["medium"]), ("phonological_substitution", CONF["medium"]),
      ("omission", CONF["medium"]), ("omission", CONF["medium"])],
     ["insertion", "word_substitution"]),
    # Sound but no words: kept as words_total 0 (the backend's no_response); silence is not an
    # error type, so the omissions the pipeline listed are dropped.
    ("S3_nothing_read", 0, 0, 0.0, 0, [], []),
]


@pytest.mark.parametrize(
    ("name", "total", "correct", "wpm", "pauses", "events", "detail"),
    PASSAGE_CASES, ids=[c[0] for c in PASSAGE_CASES],
)
def test_the_passage_converts_to_a_passage_result(name, total, correct, wpm, pauses, events,
                                                  detail):
    got = conv.passage_result(answer(name), CONFIG)
    assert (got.words_total, got.words_correct, got.wpm, got.long_pauses) == (
        total, correct, wpm, pauses)
    assert [(e.error_type, e.confidence) for e in got.error_events] == events
    assert [d["type"] for d in got.error_detail] == detail
    assert got.asr_model == NEMOTRON


def test_the_passage_keeps_every_stage4_measure():
    got = conv.passage_result(answer("S3_passage"), CONFIG)
    assert (got.long_pause_total_ms, got.self_correction_count,
            got.time_to_first_speech_ms) == (3000, 1, 1300)


# --- acceptance: no error event outside the six types ---------------------------------------------


def test_no_converted_event_is_outside_the_six_types():
    everything = []
    for path in sorted(ANSWERS.glob("*.json")):
        a = json.loads(path.read_text(encoding="utf-8"))
        if not a.get("heard"):
            continue
        if "passage_result" in a:
            got = conv.passage_result(a, CONFIG)
            sent = a["candidate_errors"] if got.words_total else []
        else:
            task = a["task_result"]["task_id"]
            got = conv.speech_result(task, a, a["task_result"]["item"], CONFIG)
            sent = [] if task == "2E" else a["task_result"]["evidence"].get(
                "candidate_errors", [])
        everything += got.error_events
        assert len(got.error_events) + len(got.error_detail) == len(sent)  # nothing lost
    assert everything and {e.error_type for e in everything} <= SIX


def test_word_substitution_and_insertion_are_detail_only():
    candidates = [{"type": "word_substitution", "reliability": "high"},
                  {"type": "insertion", "reliability": "high"},
                  {"type": "phonological_omission", "expected": "p", "reliability": "high"},
                  {"type": "omission", "word": "cat", "reliability": "weird-label"}]
    events, detail = conv.error_events(candidates, CONFIG)
    assert [(e.error_type, e.expected) for e in events] == [("phonological_substitution", "p")]
    assert [d["type"] for d in detail] == ["word_substitution", "insertion", "omission"]


def test_reliability_labels_follow_the_error_profile_threshold():
    """high, medium and candidate count (at or above min_event_confidence); low does not."""
    floor = CONFIG["profile_builder"]["error_profile"]["min_event_confidence"]
    assert {k for k, v in CONF.items() if v >= floor} == {"high", "medium", "candidate"}


# --- pipeline_version and bad answers ----------------------------------------------------------


def test_pipeline_version_names_both_models_and_the_analysis():
    version = conv.pipeline_version(answer("2A_repetition"))
    assert NEMOTRON in version and PASKETTI in version
    assert conv.ANALYSIS_VERSION in version and "eris 0.1.0" in version
    assert conv.speech_result("2A", answer("2A_repetition"), "the", CONFIG).pipeline_version \
        == version


@pytest.mark.parametrize("name", ["not_heard"])
def test_nothing_heard_is_not_converted(name):
    with pytest.raises(conv.ConversionError):
        conv.speech_result("1A", answer(name), "cat", CONFIG)
    with pytest.raises(conv.ConversionError):
        conv.passage_result(answer(name), CONFIG)


def test_an_answer_without_its_models_is_refused():
    bad = {**answer("2A_repetition"), "models": {"word": NEMOTRON}}
    with pytest.raises(conv.ConversionError):
        conv.speech_result("2A", bad, "the", CONFIG)


def test_a_task_that_is_not_spoken_is_refused():
    with pytest.raises(conv.ConversionError):
        conv.speech_result("S5", answer("2A_repetition"), "the", CONFIG)


def test_sounds_keep_the_time_span_of_the_phones_heard():
    """1B: the sounds said with pauses between them span from the first to the last phone."""
    got = conv.speech_result("1B", answer("1B_correct"), "cat", CONFIG)
    assert (got.words[0].start, got.words[0].end) == (0.4, 3.3)
    # A wrong letter sound is never stored as the letters, whatever the phone model heard.
    wrong = conv.speech_result("1C", answer("1C_wrong"), "m", CONFIG)
    assert judged(wrong, "m", ("m", "mm", "mmm"))[0] is False


def test_every_spoken_task_has_an_engine_call():
    spoken = {t for t, kind in CONFIG["stage1"]["task_response_type"].items()
              if kind == "speech" and t != "MIC"}
    assert spoken | {"2A", "2B", "2C", "2D", "2E"} == set(conv.ENGINE_CALL_FOR_TASK)
    assert set(conv.ENGINE_CALL_FOR_TASK.values()) == set(worker.LIVE_ENGINE_CALLS)


def test_error_events_are_the_api_model():
    events, _ = conv.error_events([{"type": "hesitation", "word": "my", "reliability": "high"}],
                                  CONFIG)
    assert isinstance(events[0], ErrorEventIn) and events[0].expected == "my"


# --- the client, against the fake worker ---------------------------------------------------------


@pytest.fixture
def fake_worker():
    servers = []

    def make(answers=()):
        settings = worker.LiveMicSettings.from_config(CONFIG)
        listening, engine = worker.fake_listening(settings, list(answers))
        server, w = worker.serve(free_port(), lambda: worker.fake_assess, listening=listening)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        w._ready.wait(5)
        servers.append(server)
        return w, AsrClient(f"http://127.0.0.1:{server.server_address[1]}", timeout=10,
                            listen_timeout=30)

    yield make
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_client_reaches_each_worker_route(fake_worker):
    _, client = fake_worker(["c", "c", "n"])
    assert client.mic_check()["ok"] is True
    item = client.listen_item("administer_sight_word", "the", 7, level=1)
    assert item["heard"] is True and item["models"] == worker.FakeEngine.MODELS
    passage = client.listen_passage("The cat sat on the mat.", 12)
    assert passage["heard"] is True and passage["passage_result"]["words_total"] == 6
    assert client.listen_item("administer_blending", "cat", 8) == {"heard": False}


@pytest.mark.parametrize(
    ("task", "call", "level"),
    [("1A", "administer_blending", None), ("1B", "administer_segmenting", None),
     ("1C", "administer_letter_sound", None), ("1D", "administer_sight_word", None),
     ("2C", "administer_sight_word", 3), ("2E", "administer_nonword", None)],
)
def test_fake_worker_answers_convert(fake_worker, task, call, level):
    _, client = fake_worker(["c", "w"])
    right = conv.speech_result(task, client.listen_item(call, "cat", 1, level), "cat", CONFIG)
    wrong = conv.speech_result(task, client.listen_item(call, "cat", 1, level), "cat", CONFIG)
    assert judged(right, "cat")[0] is True and judged(wrong, "cat")[0] is False
    passage = conv.passage_result(client.listen_passage("The cat sat.", 2), CONFIG)
    assert passage.words_total == 3


def test_the_listen_timeout_covers_a_whole_passage_and_the_models():
    live = CONFIG["live_mic"]
    model_time = CONFIG["reading_speech"]["worker_timeout_s"]
    assert listen_timeout_s(CONFIG) > live["max_passage_s"] + model_time
    assert listen_timeout_s(CONFIG) == (live["no_speech_timeout_s"] + live["max_passage_s"]
                                        + live["passage_end_silence_s"] + model_time)


def test_the_models_have_time_for_the_longest_passage():
    # Measured on the laptop CPU (SCRUM-149): about 0.1 s plus 0.8 s per second of audio. With
    # 30 s, a slowly read passage timed out in the ASM-12 laptop run.
    longest = CONFIG["live_mic"]["max_passage_s"]
    assert CONFIG["reading_speech"]["worker_timeout_s"] >= 0.1 + 0.8 * longest


def test_the_speech_client_uses_the_listen_timeout(monkeypatch):
    from app.speech.client import get_speech_client

    monkeypatch.setenv("ERIS_ASR_URL", "http://127.0.0.1:1")
    client = get_speech_client()
    assert client.timeout == CONFIG["reading_speech"]["worker_timeout_s"]
    assert client.listen_timeout == listen_timeout_s(CONFIG)


def test_a_worker_that_is_not_running_is_unavailable():
    client = AsrClient(f"http://127.0.0.1:{free_port()}", timeout=2, listen_timeout=2)
    for call in (client.mic_check, lambda: client.listen_item("administer_blending", "cat", 1),
                 lambda: client.listen_passage("The cat.", 1)):
        with pytest.raises(AsrUnavailable):
            call()


def test_a_busy_microphone_and_a_bad_request_are_told_apart(fake_worker):
    w, client = fake_worker(["c"])
    w._mic.acquire()
    try:
        with pytest.raises(AsrMicBusy):
            client.listen_item("administer_blending", "cat", 1)
    finally:
        w._mic.release()
    with pytest.raises(AsrRejectedAudio):
        client.listen_item("administer_fluency", "cat", 1)


def test_a_model_failure_is_unavailable_never_not_heard(fake_worker):
    w, client = fake_worker(["c"])

    def broken(*args, **kwargs):
        raise RuntimeError("model crashed")

    w._engine = type("Broken", (), {"administer_blending": staticmethod(broken)})()
    with pytest.raises(AsrUnavailable):
        client.listen_item("administer_blending", "cat", 1)


# --- stored: detail kept, never counted -----------------------------------------------------------


@pytest.fixture
def seeded(db_engine):
    from app.seed.loader import load_seed
    from app.seed.validate import load_seed_data

    items, passages = load_seed_data()
    load_seed(db_engine, items, passages)
    return db_engine


@pytest.fixture
def api(seeded):
    with _client(seeded) as client:
        yield client


@pytest.fixture
def child(seeded):
    return _new_child(seeded)


def test_a_converted_answer_is_stored_and_only_the_six_types_are_counted(seeded, api, child):
    """A saved worker answer heard for a 1D item (through /listen, ASM-9): the phonological
    events are stored as error events (the low one is below min_event_confidence), the word
    substitution only as detail. The finished error profile counts the six types only."""
    script = {**sim.SCENARIOS["independent_good"]}
    first = sim.run_session(api, child, script, stop_after=9)  # MIC, PRACTICE, 1A-1C
    session_id = first["session_id"]
    step = api.get(f"/sessions/{session_id}/next-item").json()
    assert step["item"]["task_code"] == "1D"
    api.speech.queue.append({"raw": answer("2B_substitution")})
    body = {"item_id": step["item"]["item_id"], "target": "item"}
    got = api.post(f"/sessions/{session_id}/listen", json=body)
    assert got.status_code == 200 and got.json()["status"] == "stored", got.text
    remaining = first["remaining"]
    remaining["1D"] = remaining["1D"][1:]
    out = sim.run_session(api, child, remaining, session_id=session_id)

    row = next(r for r in _item_rows(seeded, session_id) if r["item_id"] == step["item"]["item_id"])
    assert row["correct"] is False
    assert [e["error_type"] for e in row["events_json"]["error_events"]] == [
        "phonological_substitution", "phonological_substitution"]
    assert [d["type"] for d in row["events_json"]["error_detail"]] == ["word_substitution"]
    assert row["asr_json"]["pipeline_version"] == conv.pipeline_version(answer("2B_substitution"))

    counts = out["result"]["error_profile"]["counts_json"]
    assert set(counts) == SIX
    assert counts["phonological_substitution"]["count"] == 1  # the low-confidence one is not
    stored = _rows(seeded, "SELECT counts_json FROM error_profile_snapshots "
                           "WHERE session_id = :s", s=session_id)
    assert set(stored[0]["counts_json"]) == SIX


def test_guessing_without_recogniser_confidence_takes_the_candidate_confidence(seeded, api,
                                                                              child):
    # 1A comes after the mic check and 1C (3 items); the practice word comes before 1D.
    first = sim.run_session(api, child, {**sim.SCENARIOS["independent_good"]}, stop_after=4)
    session_id = first["session_id"]
    step = api.get(f"/sessions/{session_id}/next-item").json()
    assert step["item"]["task_code"] == "1A"
    words = [{"word": w} for w in ("bat", "mat", "hat")]  # no confidence, as Nemotron
    heard = {"heard": True, "speech_ms": 900, "pipeline_version": "x",
             "models": {"word": NEMOTRON, "phone": PASKETTI},
             "task_result": {"correct": False, "evidence": {"heard": "bat mat hat",
                                                              "words": words}}}
    api.speech.queue.append({"raw": heard})
    body = {"item_id": step["item"]["item_id"], "target": "item"}
    assert api.post(f"/sessions/{session_id}/listen", json=body).status_code == 200
    row = next(r for r in _item_rows(seeded, session_id) if r["item_id"] == step["item"]["item_id"])
    (event,) = row["events_json"]["error_events"]
    assert event["error_type"] == "whole_word_guessing"
    assert event["confidence"] == CONF["candidate"]
