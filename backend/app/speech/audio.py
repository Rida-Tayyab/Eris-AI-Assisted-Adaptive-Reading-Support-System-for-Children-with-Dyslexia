"""Audio preparation for spoken assessment answers (D3-1).

A child's recording is converted to 16 kHz mono 16-bit WAV, measured (length, level, clipping,
background noise), searched for speech (voice activity detection, VAD) and trimmed of leading
and trailing silence. The result is a `PreparedAudio` that says whether the clip is usable
*before* any speech model runs. A clip that is silent, too quiet, clipped or noisy becomes an
unscorable response with a D2-1 `UnscorableReason`; it is never counted as a wrong answer.

The measuring, VAD and decision functions are pure (numpy arrays in, dataclasses out). Only
`decode_to_samples` / `prepare_audio` touch files, and only inside the work directory the caller
owns and deletes. Every limit and threshold comes from the `audio` and `asr` sections of
assessment_config.json.

Mapping of audio checks to D2-1 reasons:
    silent, no speech found  -> no_speech
    too quiet                -> no_speech  (nothing clear enough was heard)
    speech shorter than asr.min_audio_ms -> too_short
    clipped, noisy           -> noisy_audio
The finer `check` value (e.g. "too_quiet", "clipped") is kept next to the reason.
"""
import io
import shutil
import subprocess
import wave
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import numpy as np

from app.assessment.scoring import SpeechInput, SpeechWord, UnscorableReason

__all__ = [
    "AudioCheck",
    "AudioDecodeError",
    "AudioTooLong",
    "ConverterUnavailable",
    "MicCheckStatus",
    "PreparedAudio",
    "decide",
    "decode_to_samples",
    "detect_speech",
    "measure",
    "mic_check_status",
    "prepare_audio",
    "read_wav_samples",
    "to_speech_input",
]


class AudioDecodeError(Exception):
    """The file is not a readable recording in an accepted format."""


class AudioTooLong(Exception):
    def __init__(self, duration_s: float, max_s: float) -> None:
        super().__init__(f"recording is {duration_s:.1f} s; the limit is {max_s:g} s")
        self.duration_s = duration_s
        self.max_s = max_s


class ConverterUnavailable(Exception):
    """m4a/webm need ffmpeg, and it is not installed on the server."""


class AudioCheck(StrEnum):
    OK = "ok"
    SILENT = "silent"
    TOO_QUIET = "too_quiet"
    CLIPPED = "clipped"
    NOISY = "noisy"
    NO_SPEECH = "no_speech"
    TOO_SHORT = "too_short"


_CHECK_REASON: Mapping[AudioCheck, UnscorableReason] = {
    AudioCheck.SILENT: UnscorableReason.NO_SPEECH,
    AudioCheck.TOO_QUIET: UnscorableReason.NO_SPEECH,
    AudioCheck.CLIPPED: UnscorableReason.NOISY_AUDIO,
    AudioCheck.NOISY: UnscorableReason.NOISY_AUDIO,
    AudioCheck.NO_SPEECH: UnscorableReason.NO_SPEECH,
    AudioCheck.TOO_SHORT: UnscorableReason.TOO_SHORT,
}


class MicCheckStatus(StrEnum):
    OK = "ok"
    TOO_QUIET = "too_quiet"
    TOO_NOISY = "too_noisy"
    NO_SPEECH = "no_speech"


_CHECK_MIC: Mapping[AudioCheck, MicCheckStatus] = {
    AudioCheck.OK: MicCheckStatus.OK,
    AudioCheck.SILENT: MicCheckStatus.NO_SPEECH,
    AudioCheck.TOO_QUIET: MicCheckStatus.TOO_QUIET,
    AudioCheck.CLIPPED: MicCheckStatus.TOO_NOISY,
    AudioCheck.NOISY: MicCheckStatus.TOO_NOISY,
    AudioCheck.NO_SPEECH: MicCheckStatus.NO_SPEECH,
    AudioCheck.TOO_SHORT: MicCheckStatus.NO_SPEECH,
}

# --- Types -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AudioMeasures:
    duration_ms: int
    level_dbfs: float  # loud part of the clip (95th percentile frame RMS)
    noise_floor_dbfs: float  # quiet part of the clip (10th percentile frame RMS)
    snr_db: float
    clipping_ratio: float
    silent: bool
    too_quiet: bool
    clipped: bool
    noise_flag: bool


@dataclass(frozen=True)
class SpeechSegments:
    segments: tuple[tuple[int, int], ...]  # (start_ms, end_ms), in the untrimmed clip
    vad_backend: str

    @property
    def time_to_first_speech_ms(self) -> int | None:
        return self.segments[0][0] if self.segments else None

    @property
    def speech_duration_ms(self) -> int:
        """From the start of the first speech to the end of the last (the trimmed span)."""
        return self.segments[-1][1] - self.segments[0][0] if self.segments else 0

    @property
    def pauses_ms(self) -> tuple[int, ...]:
        return tuple(b[0] - a[1] for a, b in zip(self.segments, self.segments[1:], strict=False))


@dataclass(frozen=True)
class PreparedAudio:
    """A clip ready for the speech model, plus the facts the scoring path needs."""

    path: Path | None  # trimmed 16 kHz mono 16-bit WAV inside the caller's work dir
    sample_rate_hz: int
    measures: AudioMeasures
    speech: SpeechSegments
    check: AudioCheck
    converted_path: Path | None = None  # untrimmed 16 kHz WAV (only for the debug copy)
    # Where the trimmed clip starts in the original recording. Model timestamps are relative to
    # the trimmed clip; add this to get back to recording time (as time_to_first_speech_ms is).
    trim_offset_ms: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        return self.check == AudioCheck.OK

    @property
    def unscorable_reason(self) -> UnscorableReason | None:
        return _CHECK_REASON.get(self.check)

    @property
    def noise_flag(self) -> bool:
        return self.measures.noise_flag

    @property
    def time_to_first_speech_ms(self) -> int | None:
        return self.speech.time_to_first_speech_ms

    @property
    def speech_duration_ms(self) -> int:
        return self.speech.speech_duration_ms

    def facts(self) -> dict[str, Any]:
        """Derived values that may be stored with the response (never the audio itself)."""
        m = asdict(self.measures)
        return {
            "check": str(self.check),
            "duration_ms": m["duration_ms"],
            "level_dbfs": round(m["level_dbfs"], 1),
            "noise_floor_dbfs": round(m["noise_floor_dbfs"], 1),
            "snr_db": round(m["snr_db"], 1),
            "clipping_ratio": round(m["clipping_ratio"], 4),
            "noise_flag": m["noise_flag"],
            "time_to_first_speech_ms": self.time_to_first_speech_ms,
            "speech_duration_ms": self.speech_duration_ms,
            "speech_segments": len(self.speech.segments),
            "vad_backend": self.speech.vad_backend,
        }


# --- Decoding ----------------------------------------------------------------------------------


def _ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def _read_wav(data: bytes) -> tuple[np.ndarray, int]:
    """PCM WAV (8/16/24/32-bit, any rate, any channels) -> float mono samples and its rate."""
    with wave.open(io.BytesIO(data), "rb") as reader:
        channels, width, rate = reader.getnchannels(), reader.getsampwidth(), reader.getframerate()
        raw = reader.readframes(reader.getnframes())
    if width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = (np.where(v >= 1 << 23, v - (1 << 24), v)).astype(np.float32) / float(1 << 23)
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / float(1 << 31)
    else:
        raise AudioDecodeError(f"unsupported WAV sample width {width}")
    if channels > 1:
        x = x[: len(x) // channels * channels].reshape(-1, channels).mean(axis=1)
    return x, rate


def _resample(x: np.ndarray, rate: int, target: int) -> np.ndarray:
    """Fallback resampling (linear) for WAV when ffmpeg is not installed."""
    if rate == target or len(x) == 0:
        return x
    n = int(round(len(x) * target / rate))
    return np.interp(np.arange(n) * (rate / target), np.arange(len(x)), x).astype(np.float32)


def _convert_with_ffmpeg(src: Path, out: Path, rate: int, max_s: float, timeout_s: float) -> None:
    exe = _ffmpeg()
    if exe is None:
        raise ConverterUnavailable("ffmpeg is not installed")
    # -t stops the work a little past the limit, so a long file is reported, not fully decoded.
    cmd = [exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
           "-t", f"{max_s + 1:g}", "-vn", "-ac", "1", "-ar", str(rate), "-c:a", "pcm_s16le",
           "-f", "wav", str(out)]
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        raise AudioDecodeError("the recording could not be converted in time") from None
    if done.returncode != 0 or not out.exists():
        raise AudioDecodeError("the recording could not be read")


def decode_to_samples(
    src: Path, fmt: str, workdir: Path, max_s: float, audio_cfg: Mapping[str, Any]
) -> tuple[np.ndarray, Path]:
    """Any accepted file -> float32 mono samples at audio.sample_rate_hz, plus that WAV's path.

    WAV is read in Python (ffmpeg is used, when present, only to resample); m4a and webm need
    ffmpeg. The converted WAV is written inside `workdir`.
    """
    rate = int(audio_cfg["sample_rate_hz"])
    converted = workdir / "converted.wav"
    timeout = float(audio_cfg["convert_timeout_s"])
    samples: np.ndarray | None = None
    if fmt == "wav":
        try:
            x, src_rate = _read_wav(src.read_bytes())
        except (wave.Error, EOFError, AudioDecodeError, ValueError):
            x, src_rate = None, 0  # e.g. float WAV: let ffmpeg try
        if x is not None:
            if len(x) / max(src_rate, 1) > max_s:
                raise AudioTooLong(len(x) / src_rate, max_s)
            if src_rate == rate or _ffmpeg() is None:
                samples = _resample(x, src_rate, rate)
    if samples is None:
        try:
            _convert_with_ffmpeg(src, converted, rate, max_s, timeout)
        except ConverterUnavailable:
            if fmt == "wav":
                raise AudioDecodeError("the recording could not be read") from None
            raise
        try:
            samples, _ = _read_wav(converted.read_bytes())
        except (wave.Error, EOFError, ValueError):
            raise AudioDecodeError("the recording could not be read") from None
    if len(samples) / rate > max_s:
        raise AudioTooLong(len(samples) / rate, max_s)
    _write_wav(converted, samples, rate)
    return samples, converted


def _write_wav(path: Path, samples: np.ndarray, rate: int) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(pcm.tobytes())


# --- Measuring ---------------------------------------------------------------------------------


def _dbfs(rms: float) -> float:
    return float(20.0 * np.log10(max(rms, 1e-10)))


def _frame_rms(x: np.ndarray, rate: int, frame_ms: int) -> np.ndarray:
    n = max(1, int(rate * frame_ms / 1000))
    count = len(x) // n
    if count == 0:
        return np.array([float(np.sqrt(np.mean(x**2)))]) if len(x) else np.zeros(1)
    frames = x[: count * n].reshape(count, n)
    return np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))


def measure(
    samples: np.ndarray, rate: int, audio_cfg: Mapping[str, Any], asr_cfg: Mapping[str, Any]
) -> AudioMeasures:
    rms = _frame_rms(samples, rate, int(audio_cfg["frame_ms"]))
    level = float(np.percentile(rms, 95))
    floor = float(np.percentile(rms, 10))
    clipping = (
        float(np.mean(np.abs(samples) >= float(audio_cfg["clip_level"]))) if len(samples) else 0.0
    )
    level_db, floor_db = _dbfs(level), _dbfs(floor)
    snr = level_db - floor_db
    silent = level < float(asr_cfg["silence_rms"])
    noise_flag = not silent and (
        floor_db > float(audio_cfg["noise_floor_max_dbfs"]) or snr < float(audio_cfg["min_snr_db"])
    )
    return AudioMeasures(
        duration_ms=int(round(len(samples) * 1000 / rate)),
        level_dbfs=level_db,
        noise_floor_dbfs=floor_db,
        snr_db=snr,
        clipping_ratio=clipping,
        silent=silent,
        too_quiet=not silent and level_db < float(audio_cfg["too_quiet_dbfs"]),
        clipped=clipping > float(audio_cfg["max_clipping_ratio"]),
        noise_flag=noise_flag,
    )


# --- Voice activity detection ------------------------------------------------------------------


def _energy_flags(rms: np.ndarray, asr_cfg: Mapping[str, Any], vad_cfg: Mapping[str, Any]):
    """Simple fallback: a frame is speech when it is clearly above the clip's noise floor."""
    floor = float(np.percentile(rms, 10))
    above = 10 ** (float(vad_cfg["energy_threshold_db_above_noise"]) / 20.0)
    threshold = max(float(asr_cfg["silence_rms"]), floor * above)
    return rms >= threshold


def _webrtc_flags(samples: np.ndarray, rate: int, frame_ms: int, rms: np.ndarray,
                  asr_cfg: Mapping[str, Any], vad_cfg: Mapping[str, Any]):
    import webrtcvad  # optional dependency (webrtcvad-wheels)

    vad = webrtcvad.Vad(int(vad_cfg["webrtc_aggressiveness"]))
    n = int(rate * frame_ms / 1000)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    flags = np.array(
        [vad.is_speech(pcm[i * n:(i + 1) * n].tobytes(), rate) for i in range(len(pcm) // n)],
        dtype=bool,
    )
    # Never call a frame below the silence level speech.
    return flags & (rms[: len(flags)] >= float(asr_cfg["silence_rms"]))


def _vad_backend(vad_cfg: Mapping[str, Any], rate: int, frame_ms: int) -> str:
    if vad_cfg.get("backend") != "webrtc" or rate not in (8000, 16000, 32000, 48000):
        return "energy"
    if frame_ms not in (10, 20, 30):
        return "energy"
    try:
        import webrtcvad  # noqa: F401
    except ImportError:
        return "energy"
    return "webrtc"


def detect_speech(
    samples: np.ndarray, rate: int, audio_cfg: Mapping[str, Any], asr_cfg: Mapping[str, Any]
) -> SpeechSegments:
    vad_cfg = audio_cfg["vad"]
    frame_ms = int(audio_cfg["frame_ms"])
    rms = _frame_rms(samples, rate, frame_ms)
    backend = _vad_backend(vad_cfg, rate, frame_ms)
    if backend == "webrtc":
        flags = _webrtc_flags(samples, rate, frame_ms, rms, asr_cfg, vad_cfg)
    else:
        flags = _energy_flags(rms, asr_cfg, vad_cfg)
    return SpeechSegments(_segments(flags, frame_ms, vad_cfg), backend)


def _segments(flags: Sequence[bool], frame_ms: int, vad_cfg: Mapping[str, Any]):
    runs: list[list[int]] = []
    for i, speech in enumerate(flags):
        if not speech:
            continue
        start, end = i * frame_ms, (i + 1) * frame_ms
        if runs and start - runs[-1][1] < int(vad_cfg["merge_gap_ms"]):
            runs[-1][1] = end
        else:
            runs.append([start, end])
    keep = int(vad_cfg["min_segment_ms"])
    return tuple((s, e) for s, e in runs if e - s >= keep)


# --- Decision ----------------------------------------------------------------------------------


def decide(
    measures: AudioMeasures, speech: SpeechSegments, asr_cfg: Mapping[str, Any]
) -> AudioCheck:
    """Whether the clip can go to the speech model. Checks run in this order."""
    if measures.silent:
        return AudioCheck.SILENT
    if measures.too_quiet:
        return AudioCheck.TOO_QUIET
    if measures.clipped:
        return AudioCheck.CLIPPED
    if measures.noise_flag:
        return AudioCheck.NOISY
    if not speech.segments:
        return AudioCheck.NO_SPEECH
    if speech.speech_duration_ms < int(asr_cfg["min_audio_ms"]):
        return AudioCheck.TOO_SHORT
    return AudioCheck.OK


def mic_check_status(check: AudioCheck) -> MicCheckStatus:
    return _CHECK_MIC[check]


# --- Whole preparation -------------------------------------------------------------------------


def prepare_audio(
    src: Path, fmt: str, kind: str, workdir: Path, config: Mapping[str, Any]
) -> PreparedAudio:
    """Convert, measure, find speech, trim and decide. Files are written only inside workdir."""
    audio_cfg, asr_cfg = config["audio"], config["asr"]
    rate = int(audio_cfg["sample_rate_hz"])
    samples, converted = decode_to_samples(
        src, fmt, workdir, float(audio_cfg["max_seconds"][kind]), audio_cfg
    )
    measures = measure(samples, rate, audio_cfg, asr_cfg)
    speech = detect_speech(samples, rate, audio_cfg, asr_cfg)
    check = decide(measures, speech, asr_cfg)
    trimmed_path, offset_ms = None, 0
    if speech.segments:
        pad = int(audio_cfg["trim_pad_ms"])
        offset_ms = max(0, speech.segments[0][0] - pad)
        start = offset_ms * rate // 1000
        end = min(len(samples), (speech.segments[-1][1] + pad) * rate // 1000)
        trimmed_path = workdir / "trimmed.wav"
        _write_wav(trimmed_path, samples[start:end], rate)
    return PreparedAudio(trimmed_path, rate, measures, speech, check, converted_path=converted,
                         trim_offset_ms=offset_ms)


def read_wav_samples(path: Path) -> np.ndarray:
    """A 16-bit PCM WAV written by prepare_audio -> float32 mono samples."""
    samples, _ = _read_wav(Path(path).read_bytes())
    return samples


def to_speech_input(prepared: PreparedAudio, words: Sequence[SpeechWord]) -> SpeechInput:
    """Map a prepared clip and the recognised words onto the D2-1 SpeechInput."""
    return SpeechInput(
        words=list(words),
        speech_duration_ms=float(prepared.speech_duration_ms),
        noise_flag=prepared.noise_flag,
    )
