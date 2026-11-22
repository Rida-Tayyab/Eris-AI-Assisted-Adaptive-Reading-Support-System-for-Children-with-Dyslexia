"""Consolidated live-mic assessment runner - replaces test_stage1.py..test_stage5.py.

One record_audio(), one test_item(), one quiet-audio threshold - instead of six near-
identical copies across five files. Filtering works like scripts/run_exercises.py's --run
mode, except this one actually records from your mic instead of reading pre-recorded WAVs.

Usage:
    python scripts/test_live.py                        # all 5 stages, like full_assessment.py
    python scripts/test_live.py --stage 1              # just Stage 1
    python scripts/test_live.py --stage 1 2             # Stages 1 and 2
    python scripts/test_live.py --task 1A 1D            # just these tasks, any stage
    python scripts/test_live.py --ids 2E_01 2E_03       # just these specific items
    python scripts/test_live.py --stage 3 --no-pause    # don't stop between stage groups
    python scripts/test_live.py --out my_run.json       # custom results file name

Results are written to assessment_results.json (or --out) in the repo root, same shape as
before.
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    import numpy as np
    import sounddevice as sd
except ImportError:
    print("Missing dependencies. Install with: pip install sounddevice numpy")
    sys.exit(1)

from eris_assessment import AssessmentEngine

SAMPLE_RATE = 16000
DEFAULT_DURATION = 5.0
PASSAGE_DURATION = 15.0  # stages 3+ (connected text / fluency / advanced reading)
QUIET_RMS_THRESHOLD = 0.01  # was 0.001 in the old per-stage scripts - too low to catch
                            # genuinely unusable recordings before wasting a model call


def load_bank() -> dict:
    path = Path(__file__).parent.parent / "docs" / "assessment-exercises.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def select_items(bank: dict, stages=None, tasks=None, ids=None) -> list:
    """Same filtering semantics as run_exercises.py::select_items, so the two tools agree
    on what '--stage 1 --task 1A' means."""
    return [
        i for i in bank["items"]
        if i.get("scored", True)
        and (not stages or i["stage"] in stages)
        and (not tasks or i["task"] in tasks)
        and (not ids or i["id"] in ids)
    ]


def duration_for(item: dict) -> float:
    return PASSAGE_DURATION if item["stage"] >= 3 else DEFAULT_DURATION


def record_audio(duration: float):
    print(f"Recording for {duration}s... SPEAK NOW!")
    try:
        sd.stop()
    except Exception:
        pass

    audio = sd.rec(int(duration * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sd.wait()

    rms = float(np.sqrt(np.mean(audio ** 2)))
    if rms < QUIET_RMS_THRESHOLD:
        print(f"WARNING: very quiet recording (rms={rms:.4f}, threshold={QUIET_RMS_THRESHOLD}) "
              f"- this is likely to score wrong or come back as a word-level omission. "
              f"Check mic input volume/boost before continuing.")
    else:
        print(f"Recorded (volume: {rms:.4f})")

    return audio.flatten()


def describe_prompt(prompt: dict) -> str:
    if "sounds" in prompt:
        return "Blend: " + " - ".join(prompt["sounds"])
    if "word" in prompt:
        return "Read: " + prompt["word"]
    if "nonword" in prompt:
        return "Read (nonword): " + prompt["nonword"]
    if "letter" in prompt:
        return "Sound for: " + str(prompt.get("letter"))
    if "text" in prompt:
        t = prompt["text"]
        return "Read aloud:\n   " + (t[:100] + "..." if len(t) > 100 else t)
    return ""


def test_item(engine, item: dict, results_log: list):
    """Records and scores only the 'correct' speech variant of one item - same convention
    full_assessment.py and run_exercises.py already use."""
    correct_attempt = next(
        (a for a in item.get("attempts", [])
         if a.get("variant") == "correct" and a.get("mode") == "speech" and a.get("engine_call")),
        None,
    )
    if not correct_attempt:
        return None

    engine_call = correct_attempt["engine_call"]
    item_id = item["id"]
    target = item.get("target", "")
    prompt = item.get("prompt", {})

    print(f"\n{'=' * 60}")
    print(f"[{item['stage']}.{item.get('task')}] {item_id}")
    desc = describe_prompt(prompt)
    if desc:
        print(desc)
    shown_target = target if len(str(target)) < 50 else str(target)[:50] + "..."
    print(f"Target: {shown_target}")

    input("ENTER to record...")
    audio_16k = record_audio(duration_for(item))

    try:
        if engine_call == "administer_blending":
            result = engine.administer_blending(audio_16k, target, item_id)
        elif engine_call == "administer_segmenting":
            result = engine.administer_segmenting(audio_16k, target, item_id)
        elif engine_call == "administer_letter_sound":
            letter = prompt.get("letter", target)
            result = engine.administer_letter_sound(audio_16k, letter, item_id)
        elif engine_call == "administer_sight_word":
            result = engine.administer_sight_word(audio_16k, target, item_id, item.get("level"))
        elif engine_call == "administer_nonword":
            result = engine.administer_nonword(audio_16k, target, item_id)
        elif engine_call == "administer_connected_text":
            result = engine.administer_connected_text(audio_16k, target, item_id)
        elif engine_call == "administer_fluency":
            benchmark = item.get("benchmark_wpm", 60)
            result = engine.administer_fluency(audio_16k, target, item_id, benchmark)
        else:
            print(f"Unknown engine_call: {engine_call}")
            return None

        status = "CORRECT" if result.correct else "INCORRECT"
        print(f"\n-> {status}")

        heard = result.evidence.get("heard") if result.evidence else None
        if heard:
            print(f"Heard: {heard[:80]}{'...' if len(heard) > 80 else ''}")

        if result.errors:
            print(f"{len(result.errors)} error(s):")
            for err in result.errors[:3]:
                print(f"   - {err.error_type}")

        results_log.append({
            "item_id": item_id, "stage": item["stage"], "task": item.get("task"),
            "correct": result.correct, "heard": heard, "errors": len(result.errors),
            "timestamp": datetime.now().isoformat(),
        })
        return result

    except Exception as e:
        print(f"ERROR: {e}")
        results_log.append({
            "item_id": item_id, "stage": item["stage"], "task": item.get("task"),
            "error": str(e), "timestamp": datetime.now().isoformat(),
        })
        return None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--stage", type=int, nargs="+", help="limit to stage(s), e.g. --stage 1 2")
    p.add_argument("--task", nargs="+", help="limit to task(s), e.g. --task 1A 1D")
    p.add_argument("--ids", nargs="+", help="limit to specific item ids")
    p.add_argument("--no-pause", action="store_true", help="don't stop between stage groups")
    p.add_argument("--out", default="assessment_results.json", help="results file name")
    args = p.parse_args()

    bank = load_bank()
    items = select_items(bank, args.stage, args.task, args.ids)
    if not items:
        print("No items match those filters.")
        sys.exit(1)

    stages_present = sorted(set(i["stage"] for i in items))
    print(f"\n{'=' * 60}")
    print("ERIS LIVE ASSESSMENT")
    print(f"{len(items)} item(s) across stage(s) {stages_present}")
    print(f"{'=' * 60}")
    input("\nPress ENTER to begin...")

    engine = AssessmentEngine()
    results_log = []
    out_path = Path(__file__).parent.parent / args.out

    for stage_num in stages_present:
        stage_items = [i for i in items if i["stage"] == stage_num]
        print(f"\n\n{'#' * 60}")
        print(f"# STAGE {stage_num}  ({len(stage_items)} item(s))")
        print(f"{'#' * 60}")

        stage_results = [
            r for r in (test_item(engine, item, results_log) for item in stage_items) if r
        ]

        correct = sum(1 for r in stage_results if r.correct)
        print(f"\n--- Stage {stage_num} Summary ---")
        print(f"Completed: {len(stage_results)}/{len(stage_items)}  Correct: {correct}")
        if stage_results:
            print(f"Accuracy: {100 * correct / len(stage_results):.0f}%")

        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(results_log, f, indent=2)
        print(f"Progress saved to {out_path}")

        if not args.no_pause and stage_num != stages_present[-1]:
            input(f"\nStage {stage_num} done. Press ENTER for the next stage...")

    print(f"\n\n{'=' * 60}")
    print("ASSESSMENT COMPLETE")
    print(f"{'=' * 60}")
    total = len([r for r in results_log if "correct" in r])
    correct = len([r for r in results_log if r.get("correct")])
    print(f"Total items: {total}  Correct: {correct}"
          + (f"  ({100 * correct / total:.1f}%)" if total else ""))

    print("\nGenerating profile...")
    profile = engine.finalize()
    for skill, summary in profile.items():
        print(f"\n{skill}:")
        for key, val in summary.items():
            print(f"  {key}: {val}")

    print(f"\nFull results saved to: {out_path}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nInterrupted - partial results were saved after the last completed stage.")
        sys.exit(0)
