"""ASM-6: the speech worker's mic check and live listening for one item, in fake mode.

CI has no microphone, sounddevice, torch or NeMo: the capture loop is tested with scripted
blocks, and the server with the fake microphone and fake engine (the same dispatch to the
AssessmentEngine methods as the real one). The real run is manual, on the laptop:
    .venv/Scripts/python backend/app/speech/worker.py --port 8766
then POST /listen-item {"engine_call": "administer_blending", "target": "cat", ...}.
"""
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from app.config import load_config
from app.speech import worker
from tests.reading_helpers import free_port

SETTINGS = worker.LiveMicSettings.from_config(load_config())
FRAMES = SETTINGS.block_frames
LOUD, QUIET = 0.1, 0.0


def blocks(*levels: float):
    """A ReadBlock that serves one block per level, then silence; counts the blocks read."""
    queue = list(levels)
    read = {"blocks": 0}

    def read_block(frames: int) -> np.ndarray:
        assert frames == FRAMES
        read["blocks"] += 1
        level = queue.pop(0) if queue else QUIET
        return np.full(frames, level, np.float32)

    return read_block, read


# --- the capture loop ---------------------------------------------------------------------------


def test_nothing_said_is_not_heard_after_the_no_speech_timeout():
    read_block, read = blocks()
    assert worker.capture_answer(read_block, SETTINGS) is None
    assert read["blocks"] * SETTINGS.block_s == pytest.approx(SETTINGS.no_speech_timeout_s)  # 5 s


def test_speech_just_under_the_threshold_is_not_heard():
    read_block, _ = blocks(*[SETTINGS.rms_threshold * 0.9] * 100)
    assert worker.capture_answer(read_block, SETTINGS) is None


def test_speech_is_recorded_until_the_end_of_speech_silence():
    # 1 s quiet, 0.5 s speech, then quiet: recording stops after end_of_speech_silence_s.
    quiet_before = SETTINGS.blocks(1.0)
    read_block, read = blocks(*[QUIET] * quiet_before, *[LOUD] * 5)
    answer = worker.capture_answer(read_block, SETTINGS)
    assert answer.speech_ms == 500
    silence = SETTINGS.blocks(SETTINGS.end_of_speech_silence_s)
    assert read["blocks"] == quiet_before + 5 + silence
    # One quiet block before the speech is kept, so the start of the word is not clipped.
    assert answer.audio.size == (1 + 5 + silence) * FRAMES
    assert answer.audio.dtype == np.float32


def test_a_pause_inside_the_answer_is_part_of_it():
    read_block, _ = blocks(LOUD, LOUD, QUIET, QUIET, QUIET, LOUD)  # "c ... at"
    assert worker.capture_answer(read_block, SETTINGS).speech_ms == 600


def test_speech_that_never_stops_is_cut_at_max_item_s():
    read_block, read = blocks(*[LOUD] * 1000)
    answer = worker.capture_answer(read_block, SETTINGS)
    assert answer.speech_ms == SETTINGS.max_item_s * 1000
    assert read["blocks"] == SETTINGS.blocks(SETTINGS.max_item_s)


def test_the_timeouts_come_from_config():
    short = replace(SETTINGS, no_speech_timeout_s=1)
    read_block, read = blocks()
    assert worker.capture_answer(read_block, short) is None
    assert read["blocks"] == short.blocks(1)


def test_bad_live_mic_settings_are_refused():
    for bad in ({"rms_threshold": 0}, {"max_item_s": -1}, {"block_s": True}, {"block_s": 10}):
        config = {"live_mic": {**load_config()["live_mic"], **bad}}
        with pytest.raises(ValueError):
            worker.LiveMicSettings.from_config(config)


# --- the mic check ------------------------------------------------------------------------------


def test_the_mic_check_passes_on_one_short_word():
    # 0.2 s of speech in a 2 s window: averaged over the window it would look too quiet.
    read_block, read = blocks(LOUD, LOUD)
    assert worker.check_mic(read_block, SETTINGS)["ok"] is True
    assert read["blocks"] == SETTINGS.blocks(SETTINGS.mic_check_s)


def test_a_silent_mic_check_is_too_quiet():
    read_block, _ = blocks()
    assert worker.check_mic(read_block, SETTINGS) == {"ok": False, "reason": "too_quiet",
                                                      "peak_rms": 0.0}


# --- the server, in fake mode -------------------------------------------------------------------


@pytest.fixture
def no_models_or_mic(monkeypatch):
    """Any import of sounddevice, torch or NeMo fails: fake mode must not need them."""
    for name in ("sounddevice", "torch", "nemo", "transformers"):
        monkeypatch.setitem(sys.modules, name, None)


def start(answers: list[str], mic_ok: bool = True):
    listening, engine = worker.fake_listening(SETTINGS, answers, mic_ok)
    server, w = worker.serve(free_port(), lambda: worker.fake_assess, listening=listening)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    w._ready.wait(5)
    return server, w, engine, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def fake_worker(no_models_or_mic) -> Iterator:
    made = []

    def make(answers: list[str] = (), mic_ok: bool = True):
        made.append(start(list(answers), mic_ok))
        return made[-1]

    yield make
    for server, *_ in made:
        server.shutdown()
        server.server_close()


def post(url: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body or {}).encode()
    request = urllib.request.Request(f"{url}{path}", data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def item(engine_call="administer_blending", target="cat", item_id="1A_01", level=None) -> dict:
    return {"engine_call": engine_call, "target": target, "item_id": item_id, "level": level}


def test_saying_the_word_is_heard_and_scored(fake_worker):
    _, _, engine, url = fake_worker(["c"])
    status, body = post(url, "/listen-item", item())
    assert status == 200
    assert body["heard"] is True
    assert body["task_result"]["correct"] is True
    assert body["task_result"]["item"] == "cat"
    assert body["speech_ms"] == 300 and body["pipeline_version"] == "fake"
    assert [c[0] for c in engine.calls] == ["administer_blending"]


def test_saying_nothing_is_not_heard_and_scores_nothing(fake_worker):
    _, _, engine, url = fake_worker(["n"])
    assert post(url, "/listen-item", item()) == (200, {"heard": False})
    assert engine.calls == []


def test_a_wrong_answer_is_heard_and_scored_wrong(fake_worker):
    _, _, _, url = fake_worker(["w"])
    status, body = post(url, "/listen-item", item())
    assert (status, body["heard"], body["task_result"]["correct"]) == (200, True, False)


@pytest.mark.parametrize(
    ("engine_call", "level"),
    [("administer_blending", None), ("administer_segmenting", None),
     ("administer_letter_sound", None), ("administer_sight_word", 2),
     ("administer_nonword", None)],
)
def test_each_engine_call_runs_only_its_own_scorer(fake_worker, engine_call, level):
    _, _, engine, url = fake_worker(["c"])
    post(url, "/listen-item", item(engine_call, "blem", "x1", level))
    assert [c[0] for c in engine.calls] == [engine_call]  # 2E: administer_nonword only
    assert engine.calls[0][3] == level


def test_the_nonword_scorer_never_uses_the_word_recogniser():
    """2E goes to administer_nonword, which is Pasketti only (eris_assessment/nonword.py)."""
    root = Path(worker.REPO_ROOT)
    nonword = (root / "eris_assessment" / "nonword.py").read_text(encoding="utf-8")
    code = "\n".join(line.split("#")[0] for line in nonword.splitlines()
                     if not line.lstrip().startswith(('"', "'")))
    assert "load_nemotron" not in code and "service.assess" not in code
    assert "load_pasketti" in code
    engine = (root / "eris_assessment" / "engine.py").read_text(encoding="utf-8")
    assert "nonword.score_nonword(" in engine.split("def administer_nonword", 1)[1].split("def ")[0]


def test_sounds_are_judged_by_the_phone_model_only():
    """1B (a word's sounds one at a time) and 1C (a letter's sound) are sounds, not words: their
    scorers use Pasketti, never the word recogniser (it would turn a sound into a word)."""
    scorers = (Path(worker.REPO_ROOT) / "eris_assessment" / "scorers.py").read_text(
        encoding="utf-8")
    for name in ("score_segmenting", "score_letter_sound"):
        body = scorers.split(f"def {name}(", 1)[1].split("\ndef ", 1)[0]
        assert "load_pasketti" in body and "load_nemotron" not in body, name
        assert "service.assess" not in body, name


@pytest.mark.parametrize(("engine_call", "quiet"), [
    ("administer_segmenting", SETTINGS.sounds_end_silence_s),
    ("administer_letter_sound", SETTINGS.end_of_speech_silence_s),
    ("administer_blending", SETTINGS.end_of_speech_silence_s),
])
def test_only_a_words_sounds_wait_longer_for_the_closing_quiet(monkeypatch, engine_call, quiet):
    """A child saying k - a - t pauses between the sounds: 1B must not stop after the first."""
    seen = []

    def capture(read_block, settings, end_silence_s=None, max_s=None):
        seen.append((end_silence_s, max_s))
        return None  # nothing heard: the call ends here

    monkeypatch.setattr(worker, "capture_answer", capture)
    listening, _ = worker.fake_listening(SETTINGS, ["c"])
    w = worker.Worker(lambda: worker.fake_assess, listening)
    w.load()
    assert w.listen_item(engine_call, "cat", "x1", None) == {"heard": False}
    assert seen == [(quiet, None)]


def test_a_words_sounds_said_with_pauses_are_one_answer():
    """Sounds 0.5 s long with 1.5 s pauses (longer than an item's closing quiet, shorter than
    sounds_end_silence_s) are recorded as one answer."""
    sound, pause = [LOUD] * 5, [0.0] * 15
    read_block, _ = blocks(*sound, *pause, *sound, *pause, *sound)
    answer = worker.capture_answer(read_block, SETTINGS, SETTINGS.sounds_end_silence_s)
    assert answer is not None and answer.speech_ms >= 4500
    assert SETTINGS.end_of_speech_silence_s < 1.5 < SETTINGS.sounds_end_silence_s


@pytest.mark.parametrize(
    "body",
    [
        item("administer_connected_text"),  # not a single-word task
        item("administer_fluency"),  # the passage gives fluency; never asked for alone
        item(target=""),
        item(level="2"),
        {"target": "cat", "item_id": "x"},
    ],
)
def test_a_bad_listen_request_is_400(fake_worker, body):
    _, _, engine, url = fake_worker(["c"])
    assert post(url, "/listen-item", body)[0] == 400
    assert engine.calls == []


def test_a_second_microphone_request_while_busy_is_409(fake_worker):
    _, w, _, url = fake_worker(["c"])
    w._mic.acquire()  # a listen in progress
    try:
        assert post(url, "/listen-item", item())[0] == 409
        assert post(url, "/mic-check")[0] == 409
    finally:
        w._mic.release()
    assert post(url, "/listen-item", item())[0] == 200


def test_the_mic_check_over_http(fake_worker):
    _, _, _, url = fake_worker(mic_ok=True)
    status, body = post(url, "/mic-check")
    assert (status, body["ok"]) == (200, True)
    _, _, _, quiet_url = fake_worker(mic_ok=False)
    assert post(quiet_url, "/mic-check")[1] == {"ok": False, "reason": "too_quiet",
                                                "peak_rms": 0.0}


def test_a_scoring_failure_is_an_error_never_not_heard(fake_worker):
    _, w, engine, url = fake_worker(["c"])

    def broken(*args, **kwargs):
        raise RuntimeError("model crashed")

    w._engine = type("Broken", (), {"administer_blending": staticmethod(broken)})()
    status, body = post(url, "/listen-item", item())
    assert status == 500 and "model crashed" in body["error"]


def test_an_engine_that_fails_to_load_only_turns_off_listening(no_models_or_mic):
    def broken_engine():
        raise OSError("no models")

    listening = worker.Listening(SETTINGS, worker.FakeMic(worker.FakeScript([]), 16000),
                                 broken_engine)
    server, w = worker.serve(free_port(), lambda: worker.fake_assess, listening=listening)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        w._ready.wait(5)
        assert (w.status, w.live) == ("ready", "error")
        url = f"http://127.0.0.1:{server.server_address[1]}"
        assert post(url, "/listen-item", item())[0] == 500
    finally:
        server.shutdown()
        server.server_close()


def test_without_live_listening_the_routes_do_not_exist(no_models_or_mic):
    server, w = worker.serve(free_port(), lambda: worker.fake_assess)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        assert post(url, "/listen-item", item())[0] == 404
        assert post(url, "/mic-check")[0] == 404
    finally:
        server.shutdown()
        server.server_close()


def test_no_audio_files_are_written(fake_worker, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    _, _, _, url = fake_worker(["c", "n"])
    post(url, "/mic-check")
    post(url, "/listen-item", item())
    post(url, "/listen-item", item())
    post(url, "/listen-passage", {"passage_text": "The cat sat.", "item_id": "S3_01"})  # ASM-7
    assert list(tmp_path.rglob("*")) == []


# --- fake mode from the command line ------------------------------------------------------------


def test_fake_mode_builds_without_a_microphone_or_models(no_models_or_mic):
    loader, listening = worker.build(fake=True, answers=["c", "n"])
    assert isinstance(listening.mic, worker.FakeMic)
    engine, version = listening.engine_loader()
    assert version == "fake" and loader() is worker.fake_assess


def test_fake_answers_must_be_c_w_or_n():
    with pytest.raises(ValueError):
        worker.FakeScript(["c", "yes"])


def test_the_real_mode_only_imports_sounddevice_when_listening(no_models_or_mic):
    """The reading-session demo starts the worker for /assess: building the real worker must
    not need sounddevice (it is imported on the first microphone request)."""
    _, listening = worker.build(fake=False)
    assert isinstance(listening.mic, worker.SoundDeviceMic)
    with pytest.raises(ImportError):
        with listening.mic.open("check"):
            pass
