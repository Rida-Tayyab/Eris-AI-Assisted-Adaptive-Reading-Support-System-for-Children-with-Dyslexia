"""ASM-12: one assessment end to end on the laptop, with the real speech models and microphone.

You play the child. The backend and the speech worker must be running (see backend/README.md,
"End-to-end run on the laptop"). For each step this script shows what the app would show,
tells you what to do for the run's goal, and sends your answer:

* spoken steps (mic check, words, the passage): press Enter, wait for SPEAK NOW, then speak.
  The worker records on the laptop microphone (the app never sends audio), and opens it only
  when the request arrives, about 0.5 s after Enter. Press Enter and stay silent to test the
  move-closer flow (the first silence stores nothing and asks again; the second is stored as
  wrong, reason no_response).
* tapped steps (only the Stage 5 questions): type the option's letter, or just Enter for no
  tap. All of Stage 1 is spoken: 1B (say each sound of the word, one at a time) and 1C (say the
  sound of the letters shown) like 1A and 1D.

--start-at 2, 3 or 4 answers the mic check, practice and the stages before it right without the
microphone (marked as scripted in the log), so the run starts at that stage. --skip-stage1 is
--start-at 2. Stage 4 has no step of its own (it is judged on the Stage 3 reading), so with
--start-at 4 the passage reading is scripted too, as the goal needs it: right but slow for s4,
right at a normal speed otherwise; the run then goes on with the Stage 5 questions, if any.

--goal picks where the run should end:
  s1..s4  answer right until that stage, then badly on purpose, so the child stops there
  s5      answer everything well (independent reader, comprehension good)

At the end it finishes the session, reads the learner profile, optionally starts a reading
session (--reading), checks that no audio file was written, and writes a run log (Markdown and
JSON) under docs/asm-12-runs/. Nothing here decides anything: every threshold lives in
assessment_config.json, and the backend makes every decision.

    .venv\\Scripts\\python scripts\\assessment_live_run.py --goal s2 --reading
"""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_API = "http://127.0.0.1:8000"
DEFAULT_DATABASE_URL = "postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris"
DEFAULT_LOG_DIR = REPO / "docs" / "asm-12-runs"
AUDIO_SUFFIXES = {".wav", ".flac", ".mp3", ".ogg", ".webm", ".m4a", ".aac", ".pcm", ".raw"}
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}

GOALS = {"s1": 1, "s2": 2, "s3": 3, "s4": 4, "s5": None}
STAGE_NAMES = {0: "mic check + practice", 1: "Stage 1 (sounds and letters)",
               2: "Stage 2 (word ladder, made-up words)", 3: "Stage 3 (passage accuracy)",
               4: "Stage 4 (fluency, same reading)", 5: "Stage 5 (questions)"}
# What to do in a stage the run should fail at, on purpose. Stage 4 has no answers of its own:
# it is judged on the Stage 3 reading, so that reading decides it.
WRONG = {
    1: "answer WRONG: say a different word, tap a wrong option",
    2: "answer WRONG: misread the words (the first level's words decide it)",
    3: "read BADLY: skip sentences or misread many words (under 90% right fails)",
    4: "read every word RIGHT (over 95%: 90-95% is borderline and stops at Stage 3) in normal "
       "phrases, with a 2-3 s pause after each sentence (never 5 s: that ends the recording)",
}
RIGHT = {
    0: "say it clearly",
    1: "answer RIGHT",
    2: "read the words RIGHT",
    3: "read the passage well, at a normal speed",
    4: "read the passage well, at a normal speed",
    5: "answer the questions RIGHT",
}


def hint(goal_stage: int | None, stage: int, task_code: str | None = None) -> str:
    """What to do at this step for the run's goal."""
    if task_code == "S3" and goal_stage == 4:
        return WRONG[4]
    if goal_stage is not None and stage == goal_stage:
        return WRONG[stage]
    return RIGHT[stage]


# --- talking to the backend ------------------------------------------------------------------


class ApiError(Exception):
    def __init__(self, status: int, body: Any) -> None:
        super().__init__(f"{status}: {body}")
        self.status, self.body = status, body

    @property
    def code(self) -> str | None:
        detail = self.body.get("detail") if isinstance(self.body, dict) else None
        return detail.get("code") if isinstance(detail, dict) else None


class HttpApi:
    """The running backend, over HTTP. A listen can take up to the backend's listen timeout."""

    def __init__(self, base_url: str, timeout_s: float = 300.0) -> None:
        self.base_url, self.timeout_s = base_url.rstrip("/"), timeout_s

    def call(self, method: str, path: str, body: dict | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"Content-Type": "application/json"} if data else {},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as reply:
                return json.loads(reply.read() or b"null")
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = raw.decode(errors="replace")
            raise ApiError(error.code, payload) from None


# --- the run log ------------------------------------------------------------------------------


@dataclass
class Event:
    stage: int
    kind: str  # mic_check, listen, tap, move_closer, too_quiet, error
    task: str | None
    shown: str
    outcome: str
    seconds: float


@dataclass
class RunLog:
    goal: str
    child_id: int
    started_at: str
    session_id: int | None = None
    events: list[Event] = field(default_factory=list)
    stage_seconds: dict[int, float] = field(default_factory=dict)
    decision: dict | None = None
    learner_profile: dict | None = None
    answers: list[dict] = field(default_factory=list)
    reading: dict | None = None
    audio_files_written: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    total_seconds: float = 0.0
    skipped_stages: int = 0  # stages before this one were answered by the script (--start-at)

    def to_json(self) -> dict:
        out = {k: v for k, v in vars(self).items() if k != "events"}
        out["events"] = [vars(e) for e in self.events]
        out["stage_seconds"] = {STAGE_NAMES[k]: round(v, 1) for k, v in self.stage_seconds.items()}
        return out


def render_markdown(log: RunLog) -> str:
    d = log.decision or {}
    lines = [
        f"# ASM-12 run: goal {log.goal}, child {log.child_id}, session {log.session_id}",
        "",
        f"- Started: {log.started_at}; total {log.total_seconds:.0f} s",
        f"- Level reached: **{d.get('reading_profile')}** (outcome {d.get('assessment_outcome')}, "
        f"stage reached {d.get('stage_reached')}, failed stage {d.get('failed_stage')}, "
        f"comprehension {d.get('comprehension_status')}, stop reason {d.get('stop_reason')})",
        f"- Move closer asked: {sum(e.kind == 'move_closer' for e in log.events)}; "
        f"mic check too quiet: {sum(e.kind == 'too_quiet' for e in log.events)}",
        f"- Audio files written: {len(log.audio_files_written) or 'none'}",
        *([f"- Mic check, practice and Stages 1-{log.skipped_stages - 1} answered right by the "
           f"script (--start-at {log.skipped_stages}), not heard on the microphone"]
          if log.skipped_stages else []),
        "",
        "## Time per stage",
        "",
        "| Stage | Seconds |",
        "| --- | --- |",
        *[f"| {STAGE_NAMES[s]} | {t:.0f} |" for s, t in sorted(log.stage_seconds.items())],
        "",
        "## Answers as stored",
        "",
        "| Stage | Task | Shown | Heard / tapped | Correct | Note |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for a in log.answers:
        lines.append(f"| {a['stage']} | {a['task']} | {a['shown']} | {a['heard']} | "
                     f"{a['correct']} | {a['note']} |")
    if log.reading:
        r = log.reading
        lines += ["", "## Reading session", "",
                  f"- Started: {r.get('status')}; learner_state_source "
                  f"{r.get('learner_state_source')}; passage {r.get('passage_id')} "
                  f"(level {r.get('passage_level_tier')})",
                  f"- reading_environment: `{json.dumps(r.get('reading_environment'))}`"]
    lines += ["", "## Problems found", ""]
    lines += [f"- {p}" for p in log.problems] or ["- none"]
    return "\n".join(lines) + "\n"


# --- what is on screen -----------------------------------------------------------------------


def describe(item: dict) -> str:
    """The step as the app would show it, in one line."""
    p = item.get("prompt") or {}
    if item["target"] == "passage":
        return f"passage \"{p.get('title')}\""
    if item["target"] == "question":
        return p.get("question", "")
    for key in ("word", "nonword", "grapheme"):
        if key in p:
            extra = f" ({p['say_like']})" if p.get("say_like") else ""
            return f"{p[key]}{extra}"
    if "sounds" in p:
        return " - ".join(p["sounds"])
    return (p.get("audio") or {}).get("tts_text") or p.get("instruction", "")


def show(item: dict, out: Callable[[str], None]) -> None:
    p = item.get("prompt") or {}
    out(f"  [{item['task_code']}] {p.get('instruction') or p.get('question', '')}")
    if "audio" in p:
        out(f"  (the app says: \"{p['audio'].get('tts_text')}\")")
    for key in ("word", "nonword", "grapheme", "say_like", "picture"):
        if key in p:
            out(f"  {key}: {p[key]}")
    if "sounds" in p:
        out(f"  sounds: {' - '.join(p['sounds'])}  -> say the whole word")
    if item["task_code"] == "1B":
        out("  -> say each sound of the word, one at a time (a short pause between them)")
    if item["task_code"] == "1C":
        out("  -> say the sound the letters make (not their name)")
    if item["target"] == "passage":
        out(f"  --- {p.get('title')} ---")
        out("  " + str(p.get("text", "")).replace("\n", "\n  "))
        out("  ---")
    for n, option in enumerate(item.get("options") or [], 1):
        if isinstance(option, dict):
            out(f"    {option['id']}) {option['text']}")
        else:
            out(f"    {n}) {option}")


def tap_value(item: dict, typed: str) -> str | None:
    """What /responses gets for what was typed: None for no tap. A plain list of options also
    takes the option's number; the questions take the option id."""
    typed = typed.strip()
    if not typed:
        return None
    options = item.get("options") or []
    if options and isinstance(options[0], dict):
        return typed.lower()
    if options and typed.isdigit() and 1 <= int(typed) <= len(options):
        return str(options[int(typed) - 1])
    return typed


# --- the run ---------------------------------------------------------------------------------


@dataclass
class Driver:
    api: Any
    ask: Callable[[str], str]
    out: Callable[[str], None]
    goal: str
    log: RunLog
    clock: Callable[[], float] = time.monotonic
    # Seconds between Enter and "SPEAK NOW". The worker opens the microphone only when the
    # listen request reaches it (measured on the laptop: about 0.5 s after Enter, of which
    # 240-380 ms is opening the device), so speech started on Enter loses its first sounds.
    speak_delay_s: float = 0.0
    # --start-at: answers the mic check, the practice item and every stage before start_at right
    # without the microphone (it is handed the step and returns the next one).
    answer_right: Callable[[dict], dict] | None = None
    start_at: int = 1

    def _listening(self, fn: Callable[[], Any]) -> tuple[Any, float]:
        """Send the listen request, and tell the speaker when the microphone should be open."""
        if self.speak_delay_s <= 0:
            return self._timed(fn)
        done: dict[str, Any] = {}

        def call() -> None:
            try:
                done["reply"] = fn()
            except BaseException as error:  # handed back to the caller below
                done["error"] = error

        start = self.clock()
        worker = threading.Thread(target=call, daemon=True)
        worker.start()
        worker.join(self.speak_delay_s)
        if worker.is_alive():
            self.out("  >>> SPEAK NOW")
        worker.join()
        if "error" in done:
            raise done["error"]
        return done["reply"], self.clock() - start

    @property
    def goal_stage(self) -> int | None:
        return GOALS[self.goal]

    def _timed(self, fn: Callable[[], Any]) -> tuple[Any, float]:
        start = self.clock()
        result = fn()
        return result, self.clock() - start

    def _retryable(self, fn: Callable[[], Any], what: str) -> Any:
        """Worker down (503) or microphone busy (409): say so, and try again on Enter."""
        while True:
            try:
                return fn()
            except ApiError as error:
                if error.status == 503 or error.code == "microphone_busy":
                    self.log.problems.append(f"{what}: {error}")
                    self.out(f"  !! {error} - is the speech worker running? Enter to retry.")
                    self.ask("")
                    continue
                raise

    def mic_check(self, step: dict) -> dict:
        sid = step["session_id"]
        self.out("\nMIC CHECK")
        show(step["item"], self.out)
        while True:
            self.ask("  Press Enter, wait for SPEAK NOW, say hello (silent: 'too quiet') ")
            reply, seconds = self._listening(lambda: self._retryable(
                lambda: self.api.call("POST", f"/sessions/{sid}/mic-check"), "mic check"))
            kind = "mic_check" if reply["status"] == "passed" else "too_quiet"
            self.log.events.append(Event(0, kind, "MIC", "Say hello!", reply["status"], seconds))
            self.out(f"  -> {reply['status']} ({seconds:.1f} s)")
            if reply["status"] == "passed":
                return reply["next"]
            self.out("  The app shows 'move closer'. Try again.")

    def listen(self, step: dict, stage: int) -> dict:
        sid, item = step["session_id"], step["item"]
        body = {"item_id": item["item_id"], "target": item["target"]}
        while True:
            self.ask("  Press Enter, wait for SPEAK NOW, then speak (silent: 'move closer') ")
            reply, seconds = self._listening(lambda: self._retryable(
                lambda: self.api.call("POST", f"/sessions/{sid}/listen", body), "listen"))
            kind = "listen" if reply["status"] == "stored" else "move_closer"
            self.log.events.append(Event(stage, kind, item["task_code"], describe(item),
                                         reply["status"], seconds))
            self.out(f"  -> {reply['status']} ({seconds:.1f} s)")
            if reply["status"] == "stored":
                return reply["next"]
            self.out("  Nothing heard: the app says 'move closer'. Same item again.")

    def tap(self, step: dict, stage: int) -> dict:
        sid, item = step["session_id"], step["item"]
        typed = self.ask("  Your tap (Enter = no tap): ")
        start = self.clock()
        body = {"item_id": item["item_id"], "target": item["target"],
                "attempt_no": item["attempt_no"], "response_time_ms": 1500}
        chosen = tap_value(item, typed)
        if chosen is not None:
            body["chosen_option"] = chosen
        self.api.call("POST", f"/sessions/{sid}/responses", body)
        self.log.events.append(Event(stage, "tap", item["task_code"], describe(item),
                                     chosen or "(no tap)", self.clock() - start))
        return self.api.call("GET", f"/sessions/{sid}/next-item")

    def run(self, child_id: int) -> RunLog:
        t0 = self.clock()
        try:
            started = self.api.call("POST", "/sessions", {"child_id": child_id})
            step = started["step"]
        except ApiError as error:
            if error.code != "session_in_progress":
                raise
            self.out("  An unfinished assessment exists: resuming it.")
            step = self.api.call("GET", f"/sessions/{error.body['detail']['session_id']}/next-item")
        self.log.session_id = step["session_id"]
        stage, stage_started = 0, self.clock()
        while step["kind"] != "finished":
            item = step["item"]
            now_stage = 0 if step["kind"] in ("mic_check", "practice") else item["stage_no"]
            if now_stage != stage:
                self.log.stage_seconds[stage] = self.clock() - stage_started
                stage, stage_started = now_stage, self.clock()
            if self.answer_right is not None and now_stage < self.start_at:
                self.log.skipped_stages = self.start_at
                self.log.events.append(Event(now_stage, "skipped", item.get("task_code"),
                                             describe(item), "right (scripted)", 0.0))
                step = self.answer_right(step)
                continue
            if step["kind"] == "mic_check":
                step = self.mic_check(step)
                continue
            progress = step.get("progress") or {}
            title = STAGE_NAMES[now_stage] if step["kind"] != "practice" else "practice item"
            self.out(f"\n{title}  item {progress.get('item_number')}/"
                     f"{progress.get('items_in_stage')}")
            self.out(f"  GOAL {self.goal}: {hint(self.goal_stage, now_stage, item['task_code'])}")
            show(item, self.out)
            if item["response_type"] in ("speech", "passage"):
                step = self.listen(step, now_stage)
            else:
                step = self.tap(step, now_stage)
        self.log.stage_seconds[stage] = self.clock() - stage_started
        result = self.api.call("POST", f"/sessions/{self.log.session_id}/finish")
        self.log.decision = result["decision"]
        self.log.total_seconds = self.clock() - t0
        d = result["decision"] or {}
        self.out(f"\nFINISHED: {d.get('reading_profile')} ({d.get('assessment_outcome')}), "
                 f"stage reached {d.get('stage_reached')}, comprehension "
                 f"{d.get('comprehension_status')}")
        self._check_goal(d)
        return self.log

    def _check_goal(self, d: dict) -> None:
        want = self.goal_stage
        if d.get("assessment_outcome") == "insufficient_data":
            self.log.problems.append(f"no speech heard: insufficient_data ({d.get('stop_reason')})")
        elif want is not None and d.get("failed_stage") != want:
            self.log.problems.append(
                f"goal {self.goal}: expected to stop at stage {want}, "
                f"stopped at {d.get('failed_stage')} ({d.get('reading_profile')})")
        elif want is None and d.get("comprehension_status") != "good":
            self.log.problems.append(
                f"goal s5: expected independent_reader + good, got {d.get('reading_profile')} "
                f"+ {d.get('comprehension_status')}")

    def after(self, child_id: int, reading: bool) -> None:
        try:
            self.log.learner_profile = self.api.call("GET", f"/children/{child_id}/learner-profile")
        except ApiError as error:
            self.out(f"  learner profile: {error}")
        if not reading or self.log.learner_profile is None:
            return
        started = self.api.call("POST", "/reading-sessions", {"child_id": child_id})
        rid = started["reading_session_id"]
        passage = self.api.call("GET", f"/reading-sessions/{rid}/passage")
        self.log.reading = {**started, "passage_level_tier": passage.get("level")}
        env = started.get("reading_environment")
        if env != self.log.learner_profile.get("reading_environment"):
            self.log.problems.append("reading session reading_environment differs from the profile")
        self.out(f"\nREADING SESSION {rid}: passage {passage.get('passage_id')} "
                 f"({passage.get('level')}), source {started.get('learner_state_source')}")
        self.out(f"  reading_environment: {json.dumps(env)}")
        self.api.call("POST", f"/reading-sessions/{rid}/close")


# --- outside the API: a test child, the stored answers, audio files -----------------------------


def new_child(database_url: str, grade: int) -> int:
    """A fresh test child (no audio consent). The assessment runs once per child (ASM-10)."""
    from sqlalchemy import create_engine, text

    engine = create_engine(database_url)
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    with engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES (:e, 'email') RETURNING id"
        ), {"e": f"asm12-{stamp}@example.invalid"}).scalar_one()
        child = conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade, consent_audio) "
            "VALUES (:p, :n, '2018-06-01', :g, false) RETURNING id"
        ), {"p": parent, "n": f"ASM-12 {stamp[:14]}", "g": grade}).scalar_one()
    engine.dispose()
    return child


def answered_right(api: Any, database_url: str, goal: str = "s5") -> Callable[[dict], dict]:
    """For --start-at: answers one step (mic check, practice, Stages 1-3) right and
    returns the next step. Taps go through the API as usual. The mic check and spoken answers
    skip the microphone: the simulator's scripted worker says the target, and its answer is
    converted and stored by the same calls the /listen and /mic-check routes make (backend
    env, same database). Stored with the simulator's pipeline_version, so they show as scripted.
    The passage is read as the simulator's scenarios read it: slowly (Stage 4 fails) for goal
    s4, well otherwise.
    """
    sys.path[:0] = [str(REPO / "backend"), str(REPO / "scripts")]
    import simulate_session as sim
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.sessions import passage_to_service, speech_to_service
    from app.assessment import service
    from app.config import get_config
    from app.speech import assessment_converter as conv

    engine, key, worker = create_engine(database_url), sim.AnswerKey(), sim.ScriptedWorker()
    reading = sim.SCENARIOS["stage4_fail"]["S3"][0] if goal == "s4" else sim.GOOD_READ

    def answer(step: dict) -> dict:
        sid, item = step["session_id"], step["item"]
        if item["response_type"] not in ("speech", "passage") and step["kind"] != "mic_check":
            body = {"item_id": item["item_id"], "target": item["target"],
                    "attempt_no": item["attempt_no"], "response_time_ms": 1500,
                    **sim._answer("c", item, key)}
            api.call("POST", f"/sessions/{sid}/responses", body)
            return api.call("GET", f"/sessions/{sid}/next-item")
        with Session(engine) as db:
            if step["kind"] == "mic_check":
                service.store_mic_check(db, sid, passed=True, peak_rms=0.1)
            elif item["response_type"] == "passage":
                target = service.listen_target(db, sid, item["item_id"], item["target"])
                worker.queue.append(dict(reading))
                heard = worker.listen_passage(target.text, target.served.item_id)
                passage = passage_to_service(conv.passage_result(heard, get_config()))
                service.store_listened(db, sid, item["item_id"], item["target"], heard=True,
                                       passage=passage)
            else:
                target = service.listen_target(db, sid, item["item_id"], item["target"])
                served = target.served
                worker.queue.append("c")
                heard = worker.listen_item(conv.ENGINE_CALL_FOR_TASK[served.task_code],
                                           target.text, served.item_id, target.level)
                speech = speech_to_service(
                    conv.speech_result(served.task_code, heard, target.text, get_config()))
                service.store_listened(db, sid, item["item_id"], item["target"], heard=True,
                                       speech=speech)
            db.commit()
        return api.call("GET", f"/sessions/{sid}/next-item")

    return answer


def stored_answers(database_url: str, session_id: int) -> list[dict]:
    """What was stored for each answer: heard word, tapped option, correct, reason."""
    from sqlalchemy import create_engine, text

    engine = create_engine(database_url)
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT s.stage_no, r.correct, r.asr_json, r.events_json, r.passage_id, "
            "r.question_id, i.task_code, i.pool, i.prompt_json FROM item_responses r "
            "JOIN stage_runs s ON s.id = r.stage_run_id LEFT JOIN items i ON i.id = r.item_id "
            "WHERE s.session_id = :s ORDER BY r.id"
        ), {"s": session_id}).mappings().all()
    engine.dispose()
    out = []
    for r in rows:
        asr, events, prompt = r["asr_json"] or {}, r["events_json"] or {}, r["prompt_json"] or {}
        if r["passage_id"] is not None:
            task, shown = "S3", "passage"
            heard = (f"{asr.get('words_correct')}/{asr.get('words_total')} words, "
                     f"{asr.get('wpm')} wpm")
        elif r["question_id"] is not None:
            task, shown, heard = "S5", "question", events.get("chosen_option", "")
        else:
            task = r["task_code"] or ""
            sounds = " ".join(prompt.get("sounds", []))
            spoken = (prompt.get("audio") or {}).get("tts_text") or prompt.get("tts_text")
            shown = (prompt.get("word") or prompt.get("nonword") or prompt.get("grapheme")
                     or sounds or spoken
                     or prompt.get("instruction", ""))
            heard = asr.get("said_word") or events.get("chosen_option") or ""
        note = events.get("reason") or ("mic check" if events.get("mic_check") else "")
        if r["pool"] == "practice":
            note = f"{note} (practice, not scored)".strip()
        out.append({"stage": r["stage_no"], "task": task, "shown": shown, "heard": heard,
                    "correct": r["correct"], "note": note})
    return out


def audio_files_since(roots: Iterable[Path], since: float, max_depth: int = 6) -> list[str]:
    """Audio files created or changed after `since` under the given folders."""
    found = []
    for root in roots:
        if not root.is_dir():
            continue
        base_depth = len(root.parts)
        for folder, dirs, files in os.walk(root):
            if len(Path(folder).parts) - base_depth >= max_depth:
                dirs[:] = []
            # pytest-of-<user>: the test suite's own temp files (a test here writes a .flac).
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith("pytest-of-")]
            for name in files:
                path = Path(folder) / name
                if path.suffix.lower() not in AUDIO_SUFFIXES:
                    continue
                try:
                    if path.stat().st_mtime >= since:
                        found.append(str(path))
                except OSError:
                    continue
    return sorted(found)


def write_log(log: RunLog, log_dir: Path) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    name = f"{log.started_at.replace(':', '').replace('-', '')[:15]}-{log.goal}-child{log.child_id}"
    (log_dir / f"{name}.json").write_text(json.dumps(log.to_json(), indent=2, default=str),
                                          encoding="utf-8")
    md = log_dir / f"{name}.md"
    md.write_text(render_markdown(log), encoding="utf-8")
    return md


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--goal", choices=sorted(GOALS), required=True,
                        help="s1..s4: stop at that stage on purpose; s5: answer everything well")
    parser.add_argument("--api", default=os.environ.get("ERIS_API_URL", DEFAULT_API))
    parser.add_argument("--database-url",
                        default=os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL))
    parser.add_argument("--child-id", type=int, help="default: a new test child")
    parser.add_argument("--grade", type=int, default=2)
    parser.add_argument("--speak-delay", type=float, default=0.8,
                        help="seconds from Enter to SPEAK NOW (the microphone opening time)")
    parser.add_argument("--start-at", type=int, choices=(1, 2, 3, 4), default=1,
                        help="answer the mic check, practice and the stages before this one "
                             "right without the microphone")
    parser.add_argument("--skip-stage1", action="store_true", help="same as --start-at 2")
    parser.add_argument("--reading", action="store_true",
                        help="after the assessment, start (and close) a reading session")
    parser.add_argument("--log-dir", type=Path, default=DEFAULT_LOG_DIR)
    parser.add_argument("--audio-dir", type=Path, action="append", default=[],
                        help="another folder to check for audio files (repo and temp: always)")
    args = parser.parse_args(argv)

    start_at = max(args.start_at, 2 if args.skip_stage1 else 1)
    api = HttpApi(args.api)
    try:
        api.call("GET", "/health")
    except (ApiError, OSError) as error:
        print(f"The backend at {args.api} is not answering ({error}). Start it first.")
        return 2
    since = time.time()
    child = args.child_id or new_child(args.database_url, args.grade)
    log = RunLog(goal=args.goal, child_id=child,
                 started_at=datetime.now(UTC).isoformat(timespec="seconds"))
    print(f"Child {child}, goal {args.goal}. Ctrl+C stops (the session stays open to resume).")
    driver = Driver(api=api, ask=input, out=print, goal=args.goal, log=log,
                    speak_delay_s=args.speak_delay,
                    start_at=start_at,
                    answer_right=(answered_right(api, args.database_url, args.goal)
                                  if start_at > 1 else None))
    try:
        driver.run(child)
        driver.after(child, args.reading)
    except ApiError as error:
        log.problems.append(f"API error: {error}")
        print(f"\n!! {error}")
    except KeyboardInterrupt:
        log.problems.append("stopped by hand (Ctrl+C) before the end")
        print("\nStopped. Run again with --child-id", child, "to resume the same session.")
    if log.session_id is not None:
        log.answers = stored_answers(args.database_url, log.session_id)
    roots = [REPO, Path(tempfile.gettempdir()), *args.audio_dir]
    log.audio_files_written = audio_files_since(roots, since)
    if log.audio_files_written:
        log.problems.append(f"audio files written: {log.audio_files_written}")
    path = write_log(log, args.log_dir)
    report = render_markdown(log)
    print("\n" + report[report.index("## Answers as stored"):])  # what was heard, problems
    print(f"Run log: {path}")
    return 0 if not log.problems else 1


if __name__ == "__main__":
    sys.exit(main())
