"""Synthetic test recordings for the audio endpoint (D3-1). Nothing here is committed as audio.

Each function returns WAV bytes built from a speech-like signal: a 160 Hz voiced tone with
falling harmonics and a syllable-rate loudness swing, framed by short fades, between silent
lead-in and tail. That is enough for level, clipping, noise and VAD checks; the speech model
is faked in these tests.

Write every fixture to a folder (m4a/webm too, when ffmpeg is installed):
    python backend/tests/audio_fixtures.py OUT_DIR
"""
import io
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

RATE = 16000
LEAD_MS = 500
SPEECH_MS = 800
TAIL_MS = 400
_FLOOR_RMS = 0.0005  # a quiet room, far below asr.silence_rms


def _rng() -> np.random.Generator:
    return np.random.default_rng(7)


def _voiced(ms: int, rms: float, rate: int = RATE) -> np.ndarray:
    t = np.arange(int(rate * ms / 1000)) / rate
    tone = sum(np.sin(2 * np.pi * 160 * k * t) / k for k in range(1, 11))
    tone *= 0.7 + 0.3 * np.sin(2 * np.pi * 4 * t)  # syllable-rate swing
    ramp = min(len(t) // 2, int(rate * 0.01))  # 10 ms fades
    if ramp:
        fade = np.linspace(0.0, 1.0, ramp)
        tone[:ramp] *= fade
        tone[-ramp:] *= fade[::-1]
    return tone / np.sqrt(np.mean(tone**2)) * rms


def _silence(ms: int, rate: int = RATE) -> np.ndarray:
    return np.zeros(int(rate * ms / 1000))


def _with_floor(x: np.ndarray, noise_rms: float = _FLOOR_RMS) -> np.ndarray:
    return x + _rng().normal(0.0, noise_rms, len(x))


def to_wav(x: np.ndarray, rate: int = RATE, channels: int = 1) -> bytes:
    pcm = (np.clip(x, -1.0, 1.0) * 32767).astype("<i2")
    if channels > 1:
        pcm = np.repeat(pcm, channels)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def speech_samples(speech_rms: float = 0.1, speech_ms: int = SPEECH_MS, rate: int = RATE):
    return _with_floor(np.concatenate(
        [_silence(LEAD_MS, rate), _voiced(speech_ms, speech_rms, rate), _silence(TAIL_MS, rate)]
    ))


def speech_wav() -> bytes:
    """Normal clip: speech from 500 ms to 1300 ms."""
    return to_wav(speech_samples())


def speech_wav_stereo_44k() -> bytes:
    return to_wav(speech_samples(rate=44100), rate=44100, channels=2)


def silence_wav() -> bytes:
    return to_wav(_with_floor(_silence(1500)))


def quiet_wav() -> bytes:
    return to_wav(speech_samples(speech_rms=0.008))


def too_short_wav() -> bytes:
    return to_wav(speech_samples(speech_ms=150))


def clipped_wav() -> bytes:
    return to_wav(speech_samples(speech_rms=0.9))  # peaks far past full scale


def noisy_wav() -> bytes:
    x = speech_samples() + _rng().normal(0.0, 0.03, int(RATE * (LEAD_MS + SPEECH_MS + TAIL_MS)
                                                         / 1000))
    return to_wav(x)


def long_wav(seconds: float) -> bytes:
    return to_wav(_with_floor(_voiced(int(seconds * 1000), 0.1)))


def passage_wav() -> bytes:
    """Three bursts of reading, then a 1.2 s pause, then two more; 300 ms lead-in."""
    burst, gap = _voiced(400, 0.1), _silence(150)
    parts = [_silence(300), burst, gap, burst, gap, burst, _silence(1200), burst, gap, burst,
             _silence(300)]
    return to_wav(_with_floor(np.concatenate(parts)))


def not_audio() -> bytes:
    return b"%PDF-1.4 this is not a recording"


def encode(wav: bytes, fmt: str) -> bytes | None:
    """wav -> m4a or webm with ffmpeg; None when ffmpeg is not installed."""
    exe = shutil.which("ffmpeg")
    if exe is None:
        return None
    codec = {"m4a": ["-c:a", "aac"], "webm": ["-c:a", "libopus"]}[fmt]
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d) / "in.wav", Path(d) / f"out.{fmt}"
        src.write_bytes(wav)
        subprocess.run([exe, "-nostdin", "-loglevel", "error", "-y", "-i", str(src), *codec,
                        str(out)], check=True, capture_output=True)
        return out.read_bytes()


FIXTURES = {
    "speech.wav": speech_wav,
    "speech_stereo_44k.wav": speech_wav_stereo_44k,
    "silence.wav": silence_wav,
    "quiet.wav": quiet_wav,
    "too_short.wav": too_short_wav,
    "clipped.wav": clipped_wav,
    "noisy.wav": noisy_wav,
    "too_long_word.wav": lambda: long_wav(16),
    "passage.wav": passage_wav,
    "not_audio.pdf": not_audio,
}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    out = Path(argv[0])
    out.mkdir(parents=True, exist_ok=True)
    for name, make in FIXTURES.items():
        (out / name).write_bytes(make())
    for fmt in ("m4a", "webm"):
        data = encode(speech_wav(), fmt)
        if data is not None:
            (out / f"speech.{fmt}").write_bytes(data)
    print(f"wrote fixtures to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
