"""Drive the assessment API with a scripted child (D2-4; reused by the Day 5 simulation tests).

The API never sends answers, so the scripted child looks them up in the seed content files
(backend/app/seed/content/), matching each served prompt to its seed item, like a test harness.

A script maps a task code to the answers the child gives, in the order the items are served:

    "c" correct, "w" wrong,
    "n" no response (no speech heard, no tap, no reading): scored wrong. When nothing at all is
        heard in the mic check or in a whole stage, the session stops instead (no placement).
    "w:x" a wrong tap that picked "x"
    "w@hesitation" a spoken answer that carries a classified error event (confidence 0.9)
    "g" a spoken answer that tries several wrong words before the right one ("bat mat <answer>")

Passage tasks ("S3") take passage_result dicts (the Day 3 speech pipeline stand-in) or "n". The
mic check ("MIC") and the practice item ("PRACTICE") are answered correctly unless the script
says otherwise. Every answer is scored, so no item is ever served twice.

Usage against a running server:

    python scripts/simulate_session.py --base-url http://localhost:8000 --child-id 1 \
        --scenario growing_fluency

Inside tests, call `run_session(client, child_id, script)` with a FastAPI TestClient.
"""
import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

CONTENT = Path(__file__).resolve().parents[1] / "backend" / "app" / "seed" / "content"
ASR = {"asr_model": "simulated-asr", "pipeline_version": "sim-0.1"}


def _load(name: str, key: str) -> list[dict]:
    data = json.loads((CONTENT / name).read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data[key]


class AnswerKey:
    """Finds the expected answer of a served item from the seed files."""

    def __init__(self) -> None:
        self.items = _load("items.json", "items")
        self.questions = {
            q["question"]: q for p in _load("passages.json", "passages") for q in p["questions"]
        }

    def item(self, served: Mapping[str, Any]) -> dict:
        prompt, options = dict(served["prompt"]), served.get("options")
        prompt.update(prompt.pop("audio", {}))  # spoken cues are sent apart from shown fields
        for item in self.items:
            p = item["prompt_json"]
            if item["task_code"] != served["task_code"]:
                continue
            if all(p.get(k) == v for k, v in prompt.items()) and p.get("options") == options:
                return item
        raise LookupError(f"no seed item matches {served}")

    def question(self, served: Mapping[str, Any]) -> dict:
        return self.questions[served["prompt"]["question"]]


def passage(correct: int, total: int, wpm: float, pauses: int = 0, **extra: Any) -> dict:
    """A passage_result for the script ("S3")."""
    return {
        "words_total": total,
        "words_correct": correct,
        "wpm": wpm,
        "long_pauses": pauses,
        **ASR,
        **extra,
    }


def _speech(word: str | None) -> dict:
    said = [] if word is None else word.split(" ")
    words = [{"word": w, "start": 0.2, "end": 0.7, "confidence": 0.95} for w in said]
    return {"words": words, "speech_duration_ms": 0 if word is None else 600, **ASR}


def _wrong_option(options: list, answer: str) -> str:
    for option in options or []:
        value = option["id"] if isinstance(option, dict) else option
        if str(value) != answer:
            return str(value)
    return str(int(answer) + 1) if answer.isdigit() else "x"  # 1B: tap a different number


def _answer(token: Any, item: Mapping[str, Any], key: AnswerKey) -> dict:
    body = {"item_id": item["item_id"], "target": item["target"], "attempt_no": item["attempt_no"],
            "response_time_ms": 1500}
    kind = item["response_type"]
    if kind == "passage":
        return body if token == "n" else {**body, "passage_result": token}
    token, _, event = str(token).partition("@")
    mark, _, chosen = token.partition(":")
    if item["task_code"] == "S5":
        answer = key.question(item)["correct_option"]
    else:
        answer = str(key.item(item)["expected_json"]["answer"])
    if kind == "speech":
        word = {"c": answer, "w": "zzz", "n": None, "g": f"qqq zzz {answer}"}[mark]
        speech = _speech(word)  # "n": the recogniser heard nothing
        if event:
            speech["error_events"] = [{"error_type": event, "confidence": 0.9}]
        return {**body, "speech_result": speech}
    if mark == "n":
        return body  # no tap
    picked = answer if mark == "c" else (chosen or _wrong_option(item.get("options"), answer))
    return {**body, "chosen_option": picked}


def _queue_name(step: Mapping[str, Any]) -> str:
    if step["kind"] == "mic_check":
        return "MIC"
    if step["kind"] == "practice":
        return "PRACTICE"
    return step["item"]["task_code"]


def run_session(
    client: Any,
    child_id: int,
    script: Mapping[str, Any],
    *,
    finish: bool = True,
    stop_after: int | None = None,
    session_id: int | None = None,
) -> dict:
    """Run one session. Returns {"session_id", "steps", "responses", "remaining", "result"}.

    stop_after: stop (without finishing) after this many answers, for restart tests; continue
    with run_session(..., out["remaining"], session_id=out["session_id"]).
    session_id: continue an existing session instead of starting one.
    A step the API refuses raises RuntimeError with the status code and body.
    """
    key = AnswerKey()
    queues = {task: list(answers) for task, answers in script.items()}
    if session_id is None:
        started = client.post("/sessions", json={"child_id": child_id})
        assert started.status_code == 201, started.text
        session_id = started.json()["session_id"]
    steps: list[dict] = []
    responses: list[dict] = []
    def out(**more: Any) -> dict:
        return {
            "session_id": session_id, "steps": steps, "responses": responses,
            "remaining": queues, **more,
        }

    for _ in range(500):
        got = client.get(f"/sessions/{session_id}/next-item")
        if got.status_code != 200:
            raise RuntimeError(f"next-item {got.status_code}: {got.text}")
        step = got.json()
        steps.append(step)
        if step["kind"] == "finished":
            break
        if stop_after is not None and len(responses) >= stop_after:
            return out()
        name = _queue_name(step)
        queue = queues.setdefault(name, ["c"] * 50 if name in ("MIC", "PRACTICE") else [])
        if not queue:
            raise AssertionError(f"the script has no more answers for {name}: {step}")
        body = _answer(queue.pop(0), step["item"], key)
        stored = client.post(f"/sessions/{session_id}/responses", json=body)
        assert stored.status_code == 200, stored.text
        responses.append({"step": step, "body": body, "stored": stored.json()})
    else:
        raise AssertionError("the session did not finish")
    if not finish:
        return out()
    result = client.post(f"/sessions/{session_id}/finish")
    assert result.status_code == 200, result.text
    return out(result=result.json())


# --- Scenarios (one per final result, plus the check-again, no-response and no-data paths) ----

S1_PASS = {"1A": "cc", "1B": "cc", "1C": "ccc", "1D": "ccc", "1E": "cc"}
S2_PASS = {"2A": "ccc", "2B": "ccc", "2C": "ccc", "2D": "ccc", "2E": "cccc"}
# For a grade 2 child (benchmark 84 words correct per minute).
GOOD_READ = passage(98, 100, wpm=90)

SCENARIOS: dict[str, dict] = {
    # 6 of 12; the wrong 1E tap is a b/d confusion.
    "stage1_fail": {"1A": "cc", "1B": "cw", "1C": "cww", "1D": "cww", "1E": ["c", "w:b"]},
    "stage2_fail": {**S1_PASS, "2A": "ccc", "2B": "cwc", "2C": "wwc"},
    "stage3_fail": {**S1_PASS, **S2_PASS, "S3": [passage(80, 100, wpm=70)]},
    "stage4_fail": {
        **S1_PASS, **S2_PASS, "S3": [passage(60, 62, wpm=41, pauses=7, long_pause_total_ms=9400)]
    },
    "independent_good": {**S1_PASS, **S2_PASS, "S3": [GOOD_READ], "S5": "cccc"},
    "independent_needs_support": {**S1_PASS, **S2_PASS, "S3": [GOOD_READ], "S5": "ccww"},
    # 9 of 12 is on the edge of the check-again zone: two extra 1D items follow.
    "borderline_then_pass": {
        "1A": "cc", "1B": "cc", "1C": "ccc", "1D": "cww" + "cc", "1E": "cw",
        **S2_PASS, "S3": [GOOD_READ], "S5": "cccc",
    },
    "borderline_then_fail": {"1A": "cc", "1B": "cc", "1C": "ccc", "1D": "cww" + "ww", "1E": "cw"},
    # No response to anything: no speech at all in Stage 1 most likely means the microphone did
    # not work, so the session places nobody (insufficient_data, stop_reason no_speech).
    "no_response": {"1A": "nn", "1B": "nn", "1C": "nnn", "1D": "nnn", "1E": "nn"},
    # The speech pipeline heard nothing in the passage (words_total=0): no speech in Stage 3, so
    # the session places nobody either.
    "silent_reading": {**S1_PASS, **S2_PASS, "S3": [passage(0, 0, 0)]},
    # Nothing heard in the mic check: the session stops before any item.
    "silent_mic": {"MIC": "n"},
}

EXPECTED = {
    "stage1_fail": "emerging_decoder",
    "stage2_fail": "developing_decoder",
    "stage3_fail": "developing_reader",
    "stage4_fail": "growing_fluency",
    "independent_good": "independent_reader",
    "independent_needs_support": "independent_reader",
    "borderline_then_pass": "independent_reader",
    "borderline_then_fail": "emerging_decoder",
    "no_response": None,
    "silent_reading": None,
    "silent_mic": None,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--child-id", type=int, required=True)
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="independent_good")
    args = parser.parse_args(argv)

    import httpx

    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        out = run_session(client, args.child_id, SCENARIOS[args.scenario])
    result = out["result"]
    decision = result["decision"] or {}
    print(f"session {out['session_id']}: {len(out['responses'])} answers")
    print(f"reading_profile: {decision.get('reading_profile')}")
    print(f"comprehension_status: {decision.get('comprehension_status')}")
    print(f"assessment_outcome: {decision.get('assessment_outcome')}")
    return 0 if decision.get("reading_profile") == EXPECTED[args.scenario] else 1


if __name__ == "__main__":
    sys.exit(main())
