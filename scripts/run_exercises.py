"""Record-and-run helper for docs/assessment-exercises.json.

    python scripts/run_exercises.py --list [--stage 1] [--task 1A] [--ids 1A_01 P3A]
    python scripts/run_exercises.py --run --audio-dir recordings/ [same filters]

--list prints what to record (one file per speech attempt) and what to tap. It needs no models.
--run sends each recording in --audio-dir to the matching eris_assessment engine call and prints
the result next to the expected one. It needs the `eris` dependencies (torch, NeMo) installed.
"""
import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BANK_PATH = REPO / "docs" / "assessment-exercises.json"
SAMPLE_RATE = 16000


def load_bank(path: Path = BANK_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def select_items(bank: dict, stages=None, tasks=None, ids=None) -> list[dict]:
    return [
        i for i in bank["items"]
        if (not stages or i["stage"] in stages)
        and (not tasks or i["task"] in tasks)
        and (not ids or i["id"] in ids)
    ]


def describe(item: dict, attempt: dict) -> str:
    if attempt["mode"] == "speech":
        return f"{attempt['file']:<34} say: {attempt['say']}"
    return f"{item['id'] + '_' + attempt['variant']:<34} tap: {attempt['tapped']}"


def print_checklist(items: list[dict], out: Callable[[str], None] = print) -> None:
    current = None
    for item in items:
        if item["stage"] != current:
            current = item["stage"]
            out(f"\n== Stage {current} ==")
        shown = item["target"] if item["response"] != "speech" or item["stage"] < 3 else "(passage)"
        out(f"{item['id']}  [{item['task']}, {item['pool']}]  target: {shown}")
        for attempt in item["attempts"]:
            out(f"    {describe(item, attempt)}")


def call_engine(engine, item: dict, attempt: dict, audio):
    """Run one attempt through its eris_assessment call. Returns the TaskResult or None."""
    name = attempt.get("engine_call")
    if not name:
        return None
    fn = getattr(engine, name)
    aid = f"{item['id']}_{attempt['variant']}"
    if name == "administer_sight_word":
        return fn(audio, item["target"], aid, level=item.get("level"))
    if name == "administer_fluency":
        return fn(audio, item["target"], aid, grade_wpm_benchmark=item["benchmark_wpm"])
    if name == "record_letter_identification":
        return fn(item["target"], attempt["tapped"], aid)
    if name == "record_comprehension":
        return fn(item["question_type"], attempt["tapped"] == item["target"], aid)
    return fn(audio, item["target"], aid)


def _flag(expected, got) -> str:
    if expected is None or got is None:
        return ""
    return "OK" if bool(expected) == bool(got) else "DIFF"


def run_items(items, audio_dir: Path, engine, load_audio, out=print) -> dict:
    counts = {"ran": 0, "ok": 0, "diff": 0, "missing": 0, "skipped": 0}
    for item in items:
        for attempt in item["attempts"]:
            aid = f"{item['id']}_{attempt['variant']}"
            audio = None
            if attempt["mode"] == "speech" and attempt.get("engine_call"):
                path = audio_dir / attempt["file"]
                if not path.exists():
                    counts["missing"] += 1
                    out(f"{aid:<30} MISSING {attempt['file']}")
                    continue
                audio = load_audio(path)
            result = call_engine(engine, item, attempt, audio)
            if result is None:
                counts["skipped"] += 1
                continue
            counts["ran"] += 1
            expect = attempt["expect"]
            flag = _flag(expect.get("correct"), result.correct)
            counts["ok"] += flag == "OK"
            counts["diff"] += flag == "DIFF"
            extras = {k: v for k, v in result.signals.items()
                      if k in ("accuracy_pct", "wpm", "long_pause_count", "wer")}
            out(f"{aid:<30} expect={expect.get('correct')!s:<5} got={result.correct!s:<5} "
                f"{flag:<4} {extras if extras else ''}")
            hints = {k: v for k, v in expect.items() if k.endswith("_approx") or k.endswith("_min")
                     or k in ("long_pause_count", "good")}
            if hints:
                out(f"{'':<30} check against: {hints}")
    out(f"\nran {counts['ran']}  matched {counts['ok']}  differed {counts['diff']}  "
        f"missing files {counts['missing']}  not scored by the engine {counts['skipped']}")
    return counts


def _default_engine():
    sys.path.insert(0, str(REPO))
    from eris_assessment import AssessmentEngine  # heavy: loads the eris models lazily

    return AssessmentEngine()


def _default_loader(path: Path):
    import librosa

    audio, _ = librosa.load(str(path), sr=SAMPLE_RATE, mono=True)
    return audio


def main(argv=None, *, engine_factory=_default_engine, load_audio=_default_loader) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="print the recording checklist")
    mode.add_argument("--run", action="store_true", help="score recordings from --audio-dir")
    p.add_argument("--audio-dir", type=Path, help="folder holding the WAV files")
    p.add_argument("--stage", type=int, action="append", help="limit to a stage (repeatable)")
    p.add_argument("--task", action="append", help="limit to a task, e.g. 1A or S3 (repeatable)")
    p.add_argument("--ids", nargs="+", help="limit to item ids, e.g. 1A_01 P3A")
    p.add_argument("--bank", type=Path, default=BANK_PATH)
    args = p.parse_args(argv)

    items = select_items(load_bank(args.bank), args.stage, args.task, args.ids)
    if not items:
        print("no items match those filters")
        return 1
    if args.list:
        print_checklist(items)
        return 0
    if not args.audio_dir or not args.audio_dir.is_dir():
        p.error("--run needs --audio-dir pointing at a folder")
    run_items(items, args.audio_dir, engine_factory(), load_audio)
    return 0


if __name__ == "__main__":
    sys.exit(main())
