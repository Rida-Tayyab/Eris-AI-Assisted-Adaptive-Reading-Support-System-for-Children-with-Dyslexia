"""Compare candidate ASR models on a small set of clips (D3-2, docs/asr-decision.md).

Clips are synthetic adult speech from Windows text-to-speech (SAPI voices), built one word at a
time so every word's true start and end are known: each word is spoken alone, trimmed to its
voiced part, and joined with fixed gaps. This is a first check only; child speech and accented
speech are expected to be harder.

Run on the model environment, from the repo root (Windows, needs the models in the HF cache):
    .venv/Scripts/python scripts/asr_eval.py OUT_DIR
        [--models wav2vec2-base-960h,faster-whisper-medium]

OUT_DIR receives the clips and results.json; keep it outside the repository (audio is never
committed).
"""
import argparse
import gc
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.assessment.scoring import SpeechInput, score_speech_response  # noqa: E402
from app.config import get_config  # noqa: E402
from app.speech.asr import (  # noqa: E402
    RealASR,
    judged_for_scoring,
    model_spec,
    normalise,
    to_speech_words,
)

RATE = 16000
POWERSHELL = str(Path(os.environ.get("SystemRoot", r"C:\Windows"))
                 / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
GAP_MS = 120
LONG_PAUSE_MS = 1200
LEAD_MS = 300

# (clip id, voice, what is spoken, expected text, kind of check)
WORD_CLIPS = [
    ("w_sun", "David", "sun", "sun", "real word"),
    ("w_ship", "Zira", "ship", "ship", "real word"),
    ("w_frog", "Hazel", "frog", "frog", "real word"),
    ("w_dap", "David", "dap", "dap", "nonword"),
    ("w_blim", "Zira", "blim", "blim", "nonword"),
    ("w_vog", "Hazel", "vog", "vog", "nonword"),
    ("w_sin_for_sun", "Zira", "sin", "sun", "misread (should not fit)"),
    ("w_dop_for_dap", "David", "dop", "dap", "misread nonword (should not fit)"),
]
PASSAGE_CLIPS = [
    ("p_cat", "Zira", "The cat sat on the mat. | It was a sunny day and the cat was happy."),
    ("p_frog", "David", "A big green frog jumped into the pond. | Then it swam to the other side."),
]


def _tts(text: str, voice: str, out: Path) -> None:
    ps = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        f"$s.SelectVoice('Microsoft {voice} Desktop');"
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
        "16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,"
        " [System.Speech.AudioFormat.AudioChannel]::Mono);"
        f"$s.SetOutputToWaveFile('{out}', $f); $s.Speak('{text}'); $s.Dispose()"
    )
    subprocess.run([POWERSHELL, "-NoProfile", "-Command", ps], check=True,
                   capture_output=True)


def _read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768


def _write(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def _voiced(x: np.ndarray) -> np.ndarray:
    """Cut a single spoken word to its voiced part (10 ms frames above -40 dBFS)."""
    n = RATE // 100
    rms = np.sqrt(np.mean(x[: len(x) // n * n].reshape(-1, n) ** 2, axis=1))
    on = np.nonzero(rms > 0.01)[0]
    return x[on[0] * n:(on[-1] + 1) * n] if len(on) else x


def _silence(ms: int) -> np.ndarray:
    return np.zeros(RATE * ms // 1000, dtype=np.float32)


def build_clips(out: Path) -> list[dict]:
    tmp = out / "tts"
    tmp.mkdir(parents=True, exist_ok=True)
    clips = []
    for cid, voice, spoken, expected, check in WORD_CLIPS:
        _tts(spoken, voice, tmp / f"{cid}.wav")
        x = np.concatenate([_silence(60), _voiced(_read(tmp / f"{cid}.wav")), _silence(60)])
        _write(out / f"{cid}.wav", x)
        clips.append({"id": cid, "mode": "word", "voice": voice, "spoken": spoken,
                      "expected": expected, "check": check})
    for cid, voice, text in PASSAGE_CLIPS:
        parts, truth, t = [_silence(LEAD_MS)], [], LEAD_MS
        for i, word in enumerate(text.split()):
            if word == "|":
                parts.append(_silence(LONG_PAUSE_MS - GAP_MS))
                t += LONG_PAUSE_MS - GAP_MS
                continue
            f = tmp / f"{cid}_{i}.wav"
            _tts(word, voice, f)
            x = _voiced(_read(f))
            ms = len(x) * 1000 // RATE
            truth.append({"word": normalise(word), "start_ms": t, "end_ms": t + ms})
            parts += [x, _silence(GAP_MS)]
            t += ms + GAP_MS
        _write(out / f"{cid}.wav", np.concatenate(parts))
        clips.append({"id": cid, "mode": "passage", "voice": voice,
                      "expected": " ".join(w for w in text.split() if w != "|"),
                      "truth": truth})
    return clips


def _wer(ref: list[str], hyp: list[str]) -> float:
    d = np.arange(len(hyp) + 1)
    for i, r in enumerate(ref, 1):
        prev, d[0] = d.copy(), i
        for j, h in enumerate(hyp, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (r != h))
    return float(d[len(hyp)]) / max(1, len(ref))


def _timing_error(truth: list[dict], words) -> tuple[float | None, int]:
    """Mean |start error| + |end error| / 2 over truth words matched in order by text."""
    errs, j = [], 0
    for t in truth:
        for k in range(j, len(words)):
            if normalise(words[k].word) == t["word"]:
                errs.append((abs(words[k].start_ms - t["start_ms"])
                             + abs(words[k].end_ms - t["end_ms"])) / 2)
                j = k + 1
                break
    return (float(np.mean(errs)) if errs else None), len(errs)


def _rss_mb() -> float:
    import psutil

    return psutil.Process().memory_info().rss / 1e6


def evaluate(name: str, clips: list[dict], out: Path, cfg) -> dict:
    asr_cfg = cfg["asr_backend"]
    backend = RealASR(model_spec(asr_cfg, name), asr_cfg, local_files_only=True)
    gc.collect()
    before = _rss_mb()
    t0 = time.perf_counter()
    backend.load()
    load_s = time.perf_counter() - t0
    rows = []
    for c in clips:
        x = _read(out / f"{c['id']}.wav")
        r = backend.transcribe(x, c["mode"], c["expected"])
        row = {"id": c["id"], "transcript": r.transcript, "processing_ms": r.processing_ms,
               "audio_ms": len(x) * 1000 // RATE}
        if c["mode"] == "word":
            judged = judged_for_scoring(r, asr_cfg["word_fit"])
            verdict = score_speech_response(
                c["expected"], [], SpeechInput(to_speech_words(judged), row["audio_ms"]), cfg
            )
            outcome = ("unscorable" if verdict.status == "unscorable"
                       else "correct" if verdict.correct else "wrong")
            wanted = "correct" if c["spoken"] == c["expected"] else "wrong"
            row.update(expected_fit=r.expected_fit, check=c["check"], outcome=outcome,
                       wanted=wanted, unscorable_reason=verdict.unscorable_reason,
                       free_ok=(normalise(r.transcript) == c["spoken"]))
        else:
            ref = c["expected"]
            row["wer"] = round(_wer(normalise(ref).split(), normalise(r.transcript).split()), 3)
            row["free_timing_err_ms"], row["free_matched"] = _timing_error(c["truth"], r.words)
            if r.alignment:
                row["aligned_timing_err_ms"], _ = _timing_error(c["truth"], r.alignment)
        rows.append(row)
    return {"model": name, "pipeline_version": backend.pipeline_version(),
            "load_s": round(load_s, 1), "rss_increase_mb": round(_rss_mb() - before),
            "clips": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--models", default="wav2vec2-base-960h,faster-whisper-medium")
    args = ap.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    cfg = get_config()
    clips = build_clips(args.out_dir)
    results = [evaluate(m, clips, args.out_dir, cfg) for m in args.models.split(",")]
    (args.out_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
