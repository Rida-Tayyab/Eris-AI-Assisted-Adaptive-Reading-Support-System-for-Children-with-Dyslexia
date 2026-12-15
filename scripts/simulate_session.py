"""Drive the assessment API with a scripted child (D2-4; reused by the Day 5 simulation tests).

The API never sends answers, so the scripted child looks them up in the seed content files
(backend/app/seed/content/), matching each served prompt to its seed item, like a test harness.

Spoken items, the passage and the mic check are listened for by the server (ASM-9): the script
drives POST /sessions/{id}/mic-check and /listen, and taps go to /responses. In tests the app's
speech worker is a ScriptedWorker (below), which answers each listen from the script in the
worker's own shape (app/speech/worker.py), so the answer goes through the real converter.

A script maps a task code to the answers the child gives, in the order the items are served:

    "c" correct, "w" wrong,
    "n" no response: a tap not given, or nothing heard twice for a spoken item (the first time
        the server asks the child to move closer, the second it stores no_response). When no
        speech is heard in a whole stage, the session stops instead (no placement).
    "m" nothing heard the first time (move closer), then the right answer
    "w:x" a wrong tap that picked "x"
    "w@hesitation" a spoken answer that carries a classified error candidate (reliability high)
    "g" a spoken answer that tries several wrong words before the right one ("qqq zzz <answer>")

Passage tasks ("S3") take passage_result dicts (what the worker measures) or "n". The mic check
("MIC") takes "c" (passed) or "n" (too quiet: nothing stored, asked again); it and the practice
item ("PRACTICE") are answered correctly once the script runs out. Every answer is scored, so no
item is ever served twice.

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
SIM_MODELS = {"word": "simulated-asr", "phone": "simulated-phones"}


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


NOT_HEARD = {"heard": False}
# Judged by the phone model only (1B, 1C, 2E): the worker sends no word transcript.
PHONE_CALLS = frozenset({"administer_segmenting", "administer_letter_sound", "administer_nonword"})


def _listen_tokens(token: Any) -> list[Any]:
    """What the worker hears on each /listen call for one scripted answer."""
    if token == "n":
        return ["n", "n"]  # move closer, then stored as no_response
    if token == "m":
        return ["n", "c"]  # move closer, then the right answer
    return [token]


class ScriptedWorker:
    """The speech worker, scripted (a stand-in for app/speech/client.AsrClient): each call
    takes the next queued token and answers as the worker would. Plug it in as the app's
    speech client (dependency get_speech_client)."""

    def __init__(self) -> None:
        self.queue: list[Any] = []
        self.calls: list[tuple] = []

    def _next(self, what: str) -> Any:
        if not self.queue:
            raise AssertionError(f"the scripted worker has no answer queued for {what}")
        token = self.queue.pop(0)
        if isinstance(token, Exception):  # a worker that fails, for tests
            raise token
        if isinstance(token, dict) and "raw" in token:  # any answer, as is
            return token["raw"]
        return token

    def mic_check(self) -> dict:
        self.calls.append(("mic_check",))
        token = self._next("the mic check")
        if isinstance(token, dict):
            return token
        return ({"ok": True, "peak_rms": 0.1} if token != "n"
                else {"ok": False, "reason": "too_quiet", "peak_rms": 0.0})

    def listen_item(self, engine_call: str, target: str, item_id: Any, level: Any = None) -> dict:
        self.calls.append(("listen_item", engine_call, target, item_id, level))
        token = self._next(f"{engine_call} {target!r}")
        if isinstance(token, dict):
            return token
        if token == "n":
            return dict(NOT_HEARD)
        token, _, event = str(token).partition("@")
        said = {"c": [target], "w": ["zzz"], "g": ["qqq", "zzz", target]}[token[0]]
        words = [{"word": w, "start": round(0.2 + 0.6 * k, 2), "end": round(0.7 + 0.6 * k, 2)}
                 for k, w in enumerate(said)]
        candidates = [{"type": event, "word": target, "reliability": "high"}] if event else []
        if engine_call in PHONE_CALLS:  # phones only, never a word transcript
            evidence = {"phone_events": [], "word_level_transcript": None}
        elif engine_call == "administer_blending":
            evidence = {"heard": " ".join(said), "words": words, "candidate_errors": candidates,
                        "asr_model": SIM_MODELS["word"]}
        else:
            evidence = {"asr_words": words, "word_events": [], "extra_words": [],
                        "candidate_errors": candidates, "asr_model": SIM_MODELS["word"]}
        task_result = {"item": target, "correct": said[-1] == target,
                       "signals": {"level": level, "self_corrections": 0}, "evidence": evidence}
        return {"heard": True, "task_result": task_result, "speech_ms": 600,
                "pipeline_version": ASR["pipeline_version"], "models": dict(SIM_MODELS)}

    def listen_passage(self, passage_text: str, item_id: Any) -> dict:
        self.calls.append(("listen_passage", item_id))
        token = self._next("the passage")
        if token == "n":
            return dict(NOT_HEARD)
        if "heard" in token:  # a whole worker answer, as is
            return token
        metrics = {"long_pause_total_ms": 0, "self_correction_count": 0,
                   "time_to_first_speech_ms": 900, **token}
        return {"heard": True, "passage_result": metrics, "candidate_errors": [],
                "speech_ms": 60000, "pipeline_version": ASR["pipeline_version"],
                "models": dict(SIM_MODELS)}


def _wrong_option(options: list, answer: str) -> str:
    for option in options or []:
        value = option["id"] if isinstance(option, dict) else option
        if str(value) != answer:
            return str(value)
    return "x"


def _answer(token: Any, item: Mapping[str, Any], key: AnswerKey) -> dict:
    """The /responses body for a tapped or chosen answer."""
    body = {"item_id": item["item_id"], "target": item["target"], "attempt_no": item["attempt_no"],
            "response_time_ms": 1500}
    mark, _, chosen = str(token).partition(":")
    if item["task_code"] == "S5":
        answer = key.question(item)["correct_option"]
    else:
        answer = str(key.item(item)["expected_json"]["answer"])
    if mark == "n":
        return body  # no tap
    picked = answer if mark == "c" else (chosen or _wrong_option(item.get("options"), answer))
    return {**body, "chosen_option": picked}


def _post(client: Any, path: str, body: dict | None = None) -> dict:
    got = client.post(path, json=body) if body is not None else client.post(path)
    if got.status_code != 200:
        raise RuntimeError(f"{path} {got.status_code}: {got.text}")
    return got.json()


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
    speech: ScriptedWorker | None = None,
) -> dict:
    """Run one session. Returns {"session_id", "steps", "responses", "remaining", "result"}.

    stop_after: stop (without finishing) after this many answers, for restart tests; continue
    with run_session(..., out["remaining"], session_id=out["session_id"]).
    session_id: continue an existing session instead of starting one.
    speech: the ScriptedWorker the app listens with (default: `client.speech`, if set). Without
    one, the server's own worker answers each listen (for example `worker.py --fake`).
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

    worker = speech if speech is not None else getattr(client, "speech", None)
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
        queue = queues.setdefault(name, [])
        if not queue and name in ("MIC", "PRACTICE"):
            queue.append("c")
        if not queue:
            raise AssertionError(f"the script has no more answers for {name}: {step}")
        token, item = queue.pop(0), step["item"]
        if step["kind"] == "mic_check":
            if worker is not None:
                worker.queue.append(token)
            reply = _post(client, f"/sessions/{session_id}/mic-check")
            responses.append({"step": step, "route": "mic-check", "token": token,
                              "stored": reply})
            continue
        if item["response_type"] in ("speech", "passage"):
            body = {"item_id": item["item_id"], "target": item["target"]}
            tries = _listen_tokens(token)
            for heard in tries:
                if worker is not None:
                    worker.queue.append(heard)
                reply = _post(client, f"/sessions/{session_id}/listen", body)
                if reply["status"] == "stored":
                    break
            else:
                raise AssertionError(f"{item['task_code']}: nothing stored after {tries}")
            responses.append({"step": step, "route": "listen", "body": body, "token": token,
                              "stored": reply})
            continue
        body = _answer(token, item, key)
        reply = _post(client, f"/sessions/{session_id}/responses", body)
        responses.append({"step": step, "route": "responses", "body": body, "stored": reply})
    else:
        raise AssertionError("the session did not finish")
    if not finish:
        return out()
    result = client.post(f"/sessions/{session_id}/finish")
    assert result.status_code == 200, result.text
    return out(result=result.json())


# --- Scenarios (one per final result, plus the borderline and no-response paths) ---------------

S1_PASS = {"1A": "cc", "1B": "cc", "1C": "ccc", "1D": "ccc"}
# Config 1.16.0: one word at levels 1-3, two at level 4, three nonwords.
S2_PASS = {"2A": "c", "2B": "c", "2C": "c", "2D": "cc", "2E": "ccc"}
# For a grade 2 child (benchmark 84 words correct per minute).
GOOD_READ = passage(98, 100, wpm=90)

SCENARIOS: dict[str, dict] = {
    # 4 of 10: below the Stage 1 pass mark and its borderline band (config 1.14.0: 6 of 10 passes).
    "stage1_fail": {"1A": "cc", "1B": "cw", "1C": "www", "1D": "cww"},
    # Levels 1 and 2 passed, level 3 not: below the level Stage 2 needs (3).
    "stage2_fail": {**S1_PASS, "2A": "c", "2B": "c", "2C": "w"},
    # 40%: below the story pass mark (config 1.14.0: 60% passes) and its borderline band.
    "stage3_fail": {**S1_PASS, **S2_PASS, "S3": [passage(40, 100, wpm=70)]},
    "stage4_fail": {
        **S1_PASS, **S2_PASS, "S3": [passage(60, 62, wpm=41, pauses=7, long_pause_total_ms=9400)]
    },
    "independent_good": {**S1_PASS, **S2_PASS, "S3": [GOOD_READ], "S5": "cccc"},
    "independent_needs_support": {**S1_PASS, **S2_PASS, "S3": [GOOD_READ], "S5": "ccww"},
    # 5 of 10 (50%) is inside the band around the 50% pass mark (config 1.14.0): the lower level
    # is taken, with borderline_decision, and no extra item is served.
    "borderline": {"1A": "cc", "1B": "cc", "1C": "cww", "1D": "www"},
    # No response to anything: no speech at all in Stage 1 most likely means the microphone did
    # not work, so the session places nobody (insufficient_data, stop_reason no_speech).
    "no_response": {"1A": "nn", "1B": "nn", "1C": "nnn", "1D": "nnn"},
    # The speech pipeline heard nothing in the passage (words_total=0): no speech in Stage 3, so
    # the session places nobody either.
    "silent_reading": {**S1_PASS, **S2_PASS, "S3": [passage(0, 0, 0)]},
    # The mic check is too quiet twice: nothing is stored and it is asked again, then it passes
    # and the session goes on (Stage 1 is only served after a passed mic check).
    "quiet_mic_then_ok": {"MIC": "nnc", "1A": "cc", "1B": "cw", "1C": "cww", "1D": "cww"},
    # The child is asked to move closer once per spoken Stage 1 item, then answers right.
    "move_closer": {**S1_PASS, "1A": "mm", "1D": "mmm", "2A": "c", "2B": "c", "2C": "w"},
}

EXPECTED = {
    "stage1_fail": "emerging_decoder",
    "stage2_fail": "developing_decoder",
    "stage3_fail": "developing_reader",
    "stage4_fail": "growing_fluency",
    "independent_good": "independent_reader",
    "independent_needs_support": "independent_reader",
    "borderline": "emerging_decoder",
    "no_response": None,
    "silent_reading": None,
    "quiet_mic_then_ok": "emerging_decoder",
    "move_closer": "developing_decoder",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--child-id", type=int, required=True)
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="independent_good")
    args = parser.parse_args(argv)

    import httpx

    # A listen can take a whole passage plus the models (app/speech/client.listen_timeout_s).
    with httpx.Client(base_url=args.base_url, timeout=240) as client:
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
