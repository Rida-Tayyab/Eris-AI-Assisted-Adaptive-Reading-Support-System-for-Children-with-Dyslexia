"""D3-1: audio preparation (no database) and the audio endpoints (test database).

Recordings are generated in memory by tests/audio_fixtures.py. The speech model is the fake
pipeline (or a scripted one); VAD uses the energy fallback so results do not depend on the
webrtcvad build, except in the one test that checks the webrtc backend itself.
"""
import copy
import importlib.util
import itertools
import shutil
import wave
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api import audio as audio_api
from app.assessment.scoring import SpeechWord
from app.config import get_config
from app.db.session import get_db
from app.main import create_app
from app.seed.loader import load_seed
from app.seed.validate import load_seed_data
from app.speech.audio import (
    AudioCheck,
    AudioDecodeError,
    AudioTooLong,
    MicCheckStatus,
    mic_check_status,
    prepare_audio,
    to_speech_input,
)
from app.speech.pipeline import FakeSpeechPipeline, WordHeard, get_speech_pipeline
from tests import audio_fixtures as af

HAS_FFMPEG = shutil.which("ffmpeg") is not None
FRAME_MS = 30


@pytest.fixture
def cfg() -> dict:
    c = copy.deepcopy(get_config())
    c["audio"]["vad"]["backend"] = "energy"
    return c


def _prepare(tmp_path: Path, data: bytes, cfg: dict, fmt: str = "wav", kind: str = "word"):
    src = tmp_path / f"in.{fmt}"
    src.write_bytes(data)
    return prepare_audio(src, fmt, kind, tmp_path, cfg)


# --- prepare_audio -----------------------------------------------------------------------------


def test_normal_clip_is_trimmed_with_speech_timing(tmp_path, cfg):
    p = _prepare(tmp_path, af.speech_wav(), cfg)
    assert p.check == AudioCheck.OK and p.usable and p.unscorable_reason is None
    assert abs(p.time_to_first_speech_ms - af.LEAD_MS) <= FRAME_MS
    assert abs(p.speech_duration_ms - af.SPEECH_MS) <= 2 * FRAME_MS
    assert p.measures.duration_ms == af.LEAD_MS + af.SPEECH_MS + af.TAIL_MS
    # The trimmed clip keeps the speech plus a short pad on each side.
    with wave.open(str(p.path)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        trimmed_ms = w.getnframes() * 1000 / w.getframerate()
    pad = cfg["audio"]["trim_pad_ms"]
    assert abs(trimmed_ms - (p.speech_duration_ms + 2 * pad)) <= FRAME_MS
    assert trimmed_ms < p.measures.duration_ms


def test_stereo_44k_wav_is_converted_to_16k_mono(tmp_path, cfg):
    p = _prepare(tmp_path, af.speech_wav_stereo_44k(), cfg)
    assert p.check == AudioCheck.OK
    assert abs(p.time_to_first_speech_ms - af.LEAD_MS) <= FRAME_MS


@pytest.mark.parametrize(
    ("make", "check", "reason"),
    [
        (af.silence_wav, AudioCheck.SILENT, "no_speech"),
        (af.too_short_wav, AudioCheck.TOO_SHORT, "too_short"),
        (af.quiet_wav, AudioCheck.TOO_QUIET, "no_speech"),
        (af.clipped_wav, AudioCheck.CLIPPED, "noisy_audio"),
        (af.noisy_wav, AudioCheck.NOISY, "noisy_audio"),
    ],
)
def test_unusable_clips_get_a_reason(tmp_path, cfg, make, check, reason):
    p = _prepare(tmp_path, make(), cfg)
    assert p.check == check
    assert not p.usable
    assert p.unscorable_reason == reason


def test_noisy_clip_sets_noise_flag(tmp_path, cfg):
    assert _prepare(tmp_path, af.noisy_wav(), cfg).noise_flag is True
    assert _prepare(tmp_path, af.speech_wav(), cfg).noise_flag is False


def test_too_long_clip_is_refused(tmp_path, cfg):
    with pytest.raises(AudioTooLong):
        _prepare(tmp_path, af.long_wav(cfg["audio"]["max_seconds"]["word"] + 1), cfg)


def test_passage_pauses_are_found(tmp_path, cfg):
    p = _prepare(tmp_path, af.passage_wav(), cfg, kind="passage")
    assert p.check == AudioCheck.OK
    assert abs(p.time_to_first_speech_ms - 300) <= FRAME_MS
    long = [x for x in p.speech.pauses_ms if x >= cfg["stage4"]["long_pause_ms"]]
    assert len(long) == 1


def test_limits_come_from_config(tmp_path, cfg):
    cfg["asr"]["min_audio_ms"] = 100  # the 150 ms clip is now long enough
    assert _prepare(tmp_path, af.too_short_wav(), cfg).check == AudioCheck.OK
    cfg["audio"]["max_seconds"]["word"] = 1
    with pytest.raises(AudioTooLong):
        _prepare(tmp_path, af.speech_wav(), cfg)


def test_a_file_that_is_not_audio_is_refused(tmp_path, cfg):
    with pytest.raises(AudioDecodeError):
        _prepare(tmp_path, af.not_audio(), cfg)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is not installed")
@pytest.mark.parametrize("fmt", ["m4a", "webm"])
def test_compressed_formats_are_converted(tmp_path, cfg, fmt):
    p = _prepare(tmp_path, af.encode(af.speech_wav(), fmt), cfg, fmt=fmt)
    assert p.check == AudioCheck.OK
    assert abs(p.time_to_first_speech_ms - af.LEAD_MS) <= 2 * FRAME_MS


def test_webrtc_vad_backend_runs(tmp_path, cfg):
    pytest.importorskip("webrtcvad")
    cfg["audio"]["vad"]["backend"] = "webrtc"
    p = _prepare(tmp_path, af.speech_wav(), cfg)
    assert p.speech.vad_backend == "webrtc"
    assert p.speech.segments


def test_energy_fallback_when_asked(tmp_path, cfg):
    assert _prepare(tmp_path, af.speech_wav(), cfg).speech.vad_backend == "energy"


def test_maps_onto_speech_input(tmp_path, cfg):
    p = _prepare(tmp_path, af.speech_wav(), cfg)
    heard = FakeSpeechPipeline().hear_word(p, "hello")
    s = to_speech_input(p, heard.words)
    assert s.speech_duration_ms == p.speech_duration_ms
    assert s.noise_flag is False and [w.word for w in s.words] == ["hello"]


@pytest.mark.parametrize(
    ("check", "status"),
    [
        (AudioCheck.OK, MicCheckStatus.OK),
        (AudioCheck.TOO_QUIET, MicCheckStatus.TOO_QUIET),
        (AudioCheck.NOISY, MicCheckStatus.TOO_NOISY),
        (AudioCheck.CLIPPED, MicCheckStatus.TOO_NOISY),
        (AudioCheck.SILENT, MicCheckStatus.NO_SPEECH),
        (AudioCheck.NO_SPEECH, MicCheckStatus.NO_SPEECH),
        (AudioCheck.TOO_SHORT, MicCheckStatus.NO_SPEECH),
    ],
)
def test_mic_check_status_mapping(check, status):
    assert mic_check_status(check) == status


# --- Endpoints ---------------------------------------------------------------------------------

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "simulate_session.py"
_spec = importlib.util.spec_from_file_location("simulate_session_audio", _SCRIPT)
sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sim)

_PARENTS = itertools.count(1)


@pytest.fixture
def seeded(db_engine: Engine) -> Engine:
    items, passages = load_seed_data()
    load_seed(db_engine, items, passages)
    return db_engine


@pytest.fixture
def temp_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "audio_tmp"
    root.mkdir()
    monkeypatch.setattr(audio_api, "TEMP_ROOT", root)
    return root


@pytest.fixture
def debug_dir(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "debug_audio"
    monkeypatch.setenv("DEBUG_AUDIO_DIR", str(d))
    monkeypatch.delenv("DEBUG_STORE_AUDIO", raising=False)
    return d


@pytest.fixture
def app_cfg(cfg, monkeypatch) -> dict:
    monkeypatch.setattr(audio_api, "get_config", lambda: cfg)
    return cfg


@pytest.fixture
def api(seeded, app_cfg, temp_root, debug_dir) -> Iterator[TestClient]:
    def test_db() -> Iterator[Session]:
        with Session(seeded, expire_on_commit=False) as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as client:
        yield client


def _new_child(engine: Engine, consent_audio: bool = False) -> int:
    with engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES (:e, 'email') RETURNING id"
        ), {"e": f"audio{next(_PARENTS)}@example.com"}).scalar_one()
        return conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade, consent_audio) "
            "VALUES (:p, 'Child', '2019-01-15', 2, :c) RETURNING id"
        ), {"p": parent, "c": consent_audio}).scalar_one()


def _start(api, engine, consent_audio: bool = False) -> tuple[int, dict]:
    started = api.post("/sessions", json={"child_id": _new_child(engine, consent_audio)})
    assert started.status_code == 201, started.text
    body = started.json()
    return body["session_id"], body["step"]["item"]


def _upload(api, session_id, item, data, *, kind="word", name="clip.wav",
            ctype="audio/wav", attempt=None):
    return api.post(
        f"/sessions/{session_id}/audio",
        data={"item_id": item["item_id"], "kind": kind,
              "attempt_no": attempt or item["attempt_no"]},
        files={"file": (name, data, ctype)},
    )


def _rows(engine, sql, **params):
    with engine.connect() as conn:
        return list(conn.execute(text(sql), params).mappings())


def test_normal_clip_is_scored_like_a_json_response(api, seeded):
    sid, item = _start(api, seeded)
    assert item["task_code"] == "MIC"
    got = _upload(api, sid, item, af.speech_wav())
    assert got.status_code == 200, got.text
    body = got.json()
    assert body == {"response_id": body["response_id"], "status": "scored",
                    "retry_needed": False, "duplicate": False, "unscorable_reason": None}
    [row] = _rows(seeded, "SELECT * FROM item_responses WHERE id = :i", i=body["response_id"])
    assert row["correct"] is True
    assert abs(row["response_time_ms"] - af.LEAD_MS) <= FRAME_MS  # time to first speech
    audio = row["events_json"]["audio"]
    assert audio["check"] == "ok" and abs(audio["speech_duration_ms"] - af.SPEECH_MS) <= 60
    assert row["asr_json"]["asr_model"] == "fake"
    # The session moves on, exactly as after POST /responses.
    assert api.get(f"/sessions/{sid}/next-item").json()["kind"] == "practice"


@pytest.mark.parametrize(
    ("make", "reason", "check"),
    [
        (af.silence_wav, "no_speech", "silent"),
        (af.too_short_wav, "too_short", "too_short"),
        (af.quiet_wav, "no_speech", "too_quiet"),
        (af.clipped_wav, "noisy_audio", "clipped"),
        (af.noisy_wav, "noisy_audio", "noisy"),
    ],
)
def test_unusable_clip_is_unscorable_not_an_error(api, seeded, make, reason, check):
    sid, item = _start(api, seeded)
    got = _upload(api, sid, item, make())
    assert got.status_code == 200, got.text
    body = got.json()
    assert (body["status"], body["unscorable_reason"]) == ("unscorable", reason)
    assert body["retry_needed"] is True  # the D2-1 retry rule
    [row] = _rows(seeded, "SELECT * FROM item_responses WHERE id = :i", i=body["response_id"])
    assert row["correct"] is None
    assert row["events_json"]["unscorable_reason"] == reason
    assert row["events_json"]["audio"]["check"] == check
    assert row["asr_json"]["asr_model"] == audio_api.NOT_RUN
    retry = api.get(f"/sessions/{sid}/next-item").json()
    assert retry["item"]["item_id"] == item["item_id"] and retry["item"]["attempt_no"] == 2
    again = _upload(api, sid, retry["item"], af.speech_wav())
    assert again.json()["status"] == "scored"


def test_audio_check_runs_before_the_model(api, seeded):
    class Boom(FakeSpeechPipeline):
        def hear_word(self, audio, expected):
            raise AssertionError("the model must not run on an unusable clip")

    api.app.dependency_overrides[get_speech_pipeline] = Boom
    sid, item = _start(api, seeded)
    assert _upload(api, sid, item, af.silence_wav()).json()["status"] == "unscorable"


def test_scripted_model_output_is_scored_with_d2_1(api, seeded):
    class Wrong(FakeSpeechPipeline):
        def hear_word(self, audio, expected):
            start = audio.time_to_first_speech_ms / 1000
            return WordHeard([SpeechWord("zzz", start, start + 0.5, 0.9)])

    api.app.dependency_overrides[get_speech_pipeline] = Wrong
    sid, item = _start(api, seeded)
    body = _upload(api, sid, item, af.speech_wav()).json()
    assert body["status"] == "scored"
    [row] = _rows(seeded, "SELECT correct FROM item_responses WHERE id = :i",
                  i=body["response_id"])
    assert row["correct"] is False


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is not installed")
def test_m4a_upload_is_accepted(api, seeded):
    sid, item = _start(api, seeded)
    got = _upload(api, sid, item, af.encode(af.speech_wav(), "m4a"), name="clip.m4a",
                  ctype="audio/mp4")
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "scored"


def test_passage_recording_gives_passage_metrics(api, seeded):
    child = _new_child(seeded)
    out = sim.run_session(api, child, {**sim.S1_PASS, **sim.S2_PASS}, finish=False,
                          stop_after=2 + 12 + 16)
    step = out["steps"][-1]
    assert step["item"]["response_type"] == "passage", step
    sid, item = out["session_id"], step["item"]
    assert _upload(api, sid, item, af.speech_wav(), kind="word").status_code == 422
    got = _upload(api, sid, item, af.passage_wav(), kind="passage")
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "scored"
    [row] = _rows(seeded, "SELECT * FROM item_responses WHERE id = :i",
                  i=got.json()["response_id"])
    m = row["asr_json"]
    assert m["words_correct"] == m["words_total"] > 0
    assert m["long_pauses"] == 1 and m["long_pause_total_ms"] >= 1000
    assert abs(m["time_to_first_speech_ms"] - 300) <= FRAME_MS
    assert m["wpm"] > 0


def test_silent_passage_is_unscorable(api, seeded):
    child = _new_child(seeded)
    out = sim.run_session(api, child, {**sim.S1_PASS, **sim.S2_PASS}, finish=False,
                          stop_after=2 + 12 + 16)
    sid, item = out["session_id"], out["steps"][-1]["item"]
    body = _upload(api, sid, item, af.silence_wav(), kind="passage").json()
    assert (body["status"], body["unscorable_reason"]) == ("unscorable", "no_speech")


def test_same_upload_twice_is_a_duplicate(api, seeded):
    sid, item = _start(api, seeded)
    first = _upload(api, sid, item, af.speech_wav()).json()
    second = _upload(api, sid, item, af.speech_wav()).json()
    assert second["duplicate"] is True and second["response_id"] == first["response_id"]


# --- HTTP errors -------------------------------------------------------------------------------


def test_wrong_file_type_is_415(api, seeded):
    sid, item = _start(api, seeded)
    got = _upload(api, sid, item, af.not_audio(), name="clip.pdf", ctype="application/pdf")
    assert got.status_code == 415
    assert got.json()["detail"]["code"] == "unsupported_audio_type"


def test_unreadable_wav_is_415(api, seeded):
    sid, item = _start(api, seeded)
    got = _upload(api, sid, item, af.not_audio())
    assert got.status_code == 415
    assert got.json()["detail"]["code"] == "unreadable_audio"


def test_oversize_file_is_413(api, seeded, app_cfg):
    app_cfg["audio"]["max_upload_bytes"]["word"] = 1000
    sid, item = _start(api, seeded)
    got = _upload(api, sid, item, af.speech_wav())
    assert got.status_code == 413
    assert got.json()["detail"]["code"] == "file_too_large"


def test_too_long_recording_is_413(api, seeded, app_cfg):
    sid, item = _start(api, seeded)
    got = _upload(api, sid, item, af.long_wav(app_cfg["audio"]["max_seconds"]["word"] + 1))
    assert got.status_code == 413
    assert got.json()["detail"]["code"] == "recording_too_long"


def test_unknown_session_is_404(api, seeded):
    got = _upload(api, 999999, {"item_id": 1, "attempt_no": 1}, af.speech_wav())
    assert got.status_code == 404


def test_unknown_item_is_404(api, seeded):
    sid, _ = _start(api, seeded)
    got = _upload(api, sid, {"item_id": 999999, "attempt_no": 1}, af.speech_wav())
    assert got.status_code == 404
    assert got.json()["detail"]["code"] == "item_not_found"


def test_finished_session_is_409(api, seeded):
    sid, item = _start(api, seeded)
    assert api.post(f"/sessions/{sid}/finish").status_code == 200
    got = _upload(api, sid, item, af.speech_wav())
    assert got.status_code == 409
    assert got.json()["detail"]["code"] == "session_finished"


def test_tap_item_does_not_take_audio(api, seeded):
    child = _new_child(seeded)
    out = sim.run_session(api, child, {"1A": "cc"}, finish=False, stop_after=4)
    step = out["steps"][-1]
    assert step["item"]["response_type"] in ("tap", "choice"), step
    got = _upload(api, out["session_id"], step["item"], af.speech_wav())
    assert got.status_code == 422


# --- Mic check ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("make", "status"),
    [
        (af.speech_wav, "ok"),
        (af.quiet_wav, "too_quiet"),
        (af.noisy_wav, "too_noisy"),
        (af.silence_wav, "no_speech"),
    ],
)
def test_mic_check(api, seeded, make, status):
    sid, _ = _start(api, seeded)
    got = api.post(f"/sessions/{sid}/mic-check", files={"file": ("m.wav", make(), "audio/wav")})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["status"] == status and body["message"]
    assert _rows(seeded, "SELECT id FROM item_responses") == []  # nothing stored


def test_mic_check_errors(api, seeded):
    files = {"file": ("m.wav", af.speech_wav(), "audio/wav")}
    assert api.post("/sessions/999999/mic-check", files=files).status_code == 404
    sid, _ = _start(api, seeded)
    bad = {"file": ("m.pdf", af.not_audio(), "application/pdf")}
    assert api.post(f"/sessions/{sid}/mic-check", files=bad).status_code == 415
    api.post(f"/sessions/{sid}/finish")
    assert api.post(f"/sessions/{sid}/mic-check", files=files).status_code == 409


def test_mic_check_wording_is_not_diagnostic():
    words = " ".join(audio_api._MIC_MESSAGES.values()).lower()
    for banned in ("dyslex", "disorder", "diagnos", "impair", "deficit", "disab"):
        assert banned not in words


# --- Privacy: temporary files and stored audio -------------------------------------------------


def test_temp_files_are_removed_after_success(api, seeded, temp_root):
    sid, item = _start(api, seeded)
    assert _upload(api, sid, item, af.speech_wav()).status_code == 200
    api.post(f"/sessions/{sid}/mic-check", files={"file": ("m.wav", af.speech_wav(), "audio/wav")})
    assert list(temp_root.iterdir()) == []


def test_temp_files_are_removed_after_a_failure(api, seeded, temp_root, app_cfg):
    class Crash(FakeSpeechPipeline):
        def hear_word(self, audio, expected):
            assert audio.path.exists()  # the temp files exist while processing
            raise RuntimeError("model crashed")

    api.app.dependency_overrides[get_speech_pipeline] = Crash
    sid, item = _start(api, seeded)
    with pytest.raises(RuntimeError):
        _upload(api, sid, item, af.speech_wav())
    assert list(temp_root.iterdir()) == []
    # And after refused uploads.
    app_cfg["audio"]["max_upload_bytes"]["word"] = 1000
    assert _upload(api, sid, item, af.speech_wav()).status_code == 413
    assert _upload(api, sid, item, af.not_audio()).status_code == 415
    assert list(temp_root.iterdir()) == []


def test_nothing_is_stored_when_the_debug_flag_is_off(api, seeded, debug_dir):
    sid, item = _start(api, seeded, consent_audio=True)
    assert _upload(api, sid, item, af.speech_wav()).status_code == 200
    assert not debug_dir.exists()


def test_nothing_is_stored_without_consent(api, seeded, debug_dir, monkeypatch):
    monkeypatch.setenv("DEBUG_STORE_AUDIO", "1")
    sid, item = _start(api, seeded, consent_audio=False)
    assert _upload(api, sid, item, af.speech_wav()).status_code == 200
    assert not debug_dir.exists()


def test_debug_copy_with_flag_and_consent(api, seeded, debug_dir, monkeypatch):
    monkeypatch.setenv("DEBUG_STORE_AUDIO", "1")
    sid, item = _start(api, seeded, consent_audio=True)
    assert _upload(api, sid, item, af.speech_wav()).status_code == 200
    assert [p.name for p in debug_dir.iterdir()] == [
        f"session{sid}_item{item['item_id']}_attempt1.wav"
    ]


# --- The ASR backend behind the upload (D3-2) --------------------------------------------------


def test_upload_is_scored_from_the_asr_backend(api, seeded):
    from app.speech.asr import ASRResult, ASRWord, FakeASR

    heard = ASRResult((ASRWord("yellow", 100, 500, 0.9),), "yellow", "fake", "1", 3,
                      expected_fit=0.03)
    backend = FakeASR({"word:hello": heard})
    api.app.state.asr_backend = backend
    sid, item = _start(api, seeded)
    body = _upload(api, sid, item, af.speech_wav()).json()
    assert body["status"] == "scored"
    [row] = _rows(seeded, "SELECT * FROM item_responses WHERE id = :i", i=body["response_id"])
    assert row["correct"] is False
    a = row["asr_json"]
    assert (a["said_word"], a["transcript"], a["expected_fit"]) == ("yellow", "yellow", 0.03)
    assert (a["asr_model"], a["pipeline_version"]) == ("fake", backend.pipeline_version())
    assert backend.calls == ["word:hello"]


def test_the_model_is_not_called_for_an_unusable_clip(api, seeded):
    from app.speech.asr import FakeASR

    backend = FakeASR({})  # any call would raise: no scripted results
    api.app.state.asr_backend = backend
    sid, item = _start(api, seeded)
    assert _upload(api, sid, item, af.silence_wav()).json()["status"] == "unscorable"
    assert backend.calls == []


@pytest.mark.slow
def test_real_asr_through_the_upload(api, seeded, cfg):
    pytest.importorskip("transformers")
    from app.speech.asr import RealASR, model_spec

    backend = RealASR(model_spec(cfg["asr_backend"], None), cfg["asr_backend"],
                      local_files_only=True)
    try:
        backend.load()
    except OSError as exc:
        pytest.skip(f"real ASR model not installed: {exc}")
    api.app.state.asr_backend = backend
    sid, item = _start(api, seeded)
    got = _upload(api, sid, item, af.speech_wav())  # a tone, not a word: any result is fine
    assert got.status_code == 200, got.text
    assert got.json()["status"] in ("scored", "unscorable")
    [row] = _rows(seeded, "SELECT asr_json FROM item_responses")
    assert row["asr_json"]["pipeline_version"] == backend.pipeline_version()
