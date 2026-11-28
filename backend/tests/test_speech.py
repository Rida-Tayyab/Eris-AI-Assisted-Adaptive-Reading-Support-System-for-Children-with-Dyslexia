"""SCRUM-150: the speech side of recorded segments, without models or a database.

- The temporary WAV the pipeline writes for NeMo is removed when transcription ends, also
  when it fails mid-call (CLAUDE.md: raw audio is never kept).
- The API's recording check and the worker's decode_wav accept exactly the same recordings.
- The API reaches the worker at ERIS_ASR_URL, with the timeout from assessment_config.json.
"""
import base64
import io
import sys
import tempfile
import types
import wave
from pathlib import Path

import numpy as np
import pytest
from eris.pipeline import NemotronWordASR
from fastapi import HTTPException

from app.api.reading_sessions import _read_recording
from app.config import get_config
from app.speech import client as speech_client
from app.speech import worker
from app.speech.client import ASR_URL_ENV, AsrClient, get_speech_client


def wav_bytes(seconds: float = 0.1, rate: int = 16000, channels: int = 1, width: int = 2) -> bytes:
    frames = int(seconds * rate)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(b"\x00" * frames * channels * width)
    return buffer.getvalue()


# --- the pipeline's temporary audio file -------------------------------------------------------


def _nemotron(model) -> NemotronWordASR:
    """NemotronWordASR around a stand-in model: __init__ would load NeMo, which CI lacks."""
    asr = object.__new__(NemotronWordASR)
    asr.model, asr.model_name, asr.time_stride = model, "stand-in", 0.08
    return asr


@pytest.fixture
def temp_root(monkeypatch, tmp_path) -> tuple[Path, list[Path]]:
    """Temporary files go under tmp_path; soundfile (not in the backend env) is a stand-in
    that really writes the file and records where."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    written: list[Path] = []

    def write(path, audio, sr):
        Path(path).write_bytes(b"RIFF" + bytes(len(audio)))
        written.append(Path(path))

    monkeypatch.setitem(sys.modules, "soundfile", types.SimpleNamespace(write=write))
    return tmp_path, written


def test_a_crash_mid_transcription_leaves_no_temporary_audio_behind(temp_root):
    root, written = temp_root

    class CrashingModel:
        def transcribe(self, paths, **kwargs):
            assert Path(paths[0]).is_file()  # the recording is on disk during the call...
            raise RuntimeError("model crashed mid-transcription")

    with pytest.raises(RuntimeError, match="mid-transcription"):
        _nemotron(CrashingModel()).transcribe_words(np.zeros(1600, dtype=np.float32))
    assert len(written) == 1
    assert not written[0].exists() and not written[0].parent.exists()  # ...and gone after it
    assert list(root.iterdir()) == []


def test_a_finished_transcription_leaves_no_temporary_audio_behind(temp_root):
    root, written = temp_root

    class Model:
        def transcribe(self, paths, **kwargs):
            return [types.SimpleNamespace(text="the cat", timestamp={})]

    assert _nemotron(Model()).transcribe_words(np.zeros(1600, dtype=np.float32))["text"] == \
        "the cat"
    assert len(written) == 1 and not written[0].exists()
    assert list(root.iterdir()) == []


# --- one audio contract: the API's check and the worker's ---------------------------------------


@pytest.mark.parametrize("recording", [
    wav_bytes(),
    wav_bytes(rate=8000),
    wav_bytes(rate=44100),
    wav_bytes(channels=2),
    wav_bytes(width=1),
    wav_bytes(seconds=0),
    b"RIFF\0\0\0\0WAVEjunk",
    b"not audio at all",
], ids=["16k-mono-16bit", "8k", "44k1", "stereo", "8bit", "empty", "broken-header", "junk"])
def test_the_api_and_the_worker_accept_the_same_recordings(recording):
    try:
        worker.decode_wav(recording)
        worker_accepts = True
    except worker.BadAudio:
        worker_accepts = False
    try:
        _read_recording(base64.b64encode(recording).decode(), max_seconds=60)
        api_accepts = True
    except HTTPException as refused:
        assert refused.status_code == 415
        api_accepts = False
    assert api_accepts == worker_accepts


# --- the worker finds the pipeline -------------------------------------------------------------


def test_the_worker_looks_for_eris_in_the_repo_root():
    # load_eris_assess() puts REPO_ROOT on sys.path to import eris; CI never runs the real
    # loader, so this is what catches a wrong REPO_ROOT (as when the worker moved, SCRUM-150).
    assert (worker.REPO_ROOT / "eris" / "service.py").is_file()
    assert (worker.REPO_ROOT / "backend" / "app" / "speech" / "worker.py").is_file()


# --- reaching the worker -----------------------------------------------------------------------


def test_no_worker_address_means_no_speech_client(monkeypatch):
    monkeypatch.delenv(ASR_URL_ENV, raising=False)
    assert get_speech_client() is None
    monkeypatch.setenv(ASR_URL_ENV, "  ")
    assert get_speech_client() is None


def test_the_worker_address_is_the_environments_and_the_timeout_is_the_configs(monkeypatch):
    config = {**get_config(), "reading_speech": {**get_config()["reading_speech"],
                                                 "worker_timeout_s": 7}}
    monkeypatch.setattr(speech_client, "get_config", lambda: config)
    monkeypatch.setenv(ASR_URL_ENV, "http://127.0.0.1:8766/")
    client = get_speech_client()
    assert isinstance(client, AsrClient)
    assert (client.base_url, client.timeout) == ("http://127.0.0.1:8766", 7.0)


def test_the_reading_speech_limits_are_in_the_config():
    limits = get_config()["reading_speech"]
    assert limits["max_recording_s"] > 0 and limits["worker_timeout_s"] > 0
