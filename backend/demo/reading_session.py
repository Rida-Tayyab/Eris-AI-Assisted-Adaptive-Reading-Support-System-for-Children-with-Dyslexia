"""SCRUM-133: a scripted adaptive reading session, end to end over real HTTP.

Not live mic. PASS_001 "The Rat in the Cat" (passage_library/) is read one sentence per
segment, and each sentence carries the candidate errors the detection pipeline could have
produced, scripted against that sentence's real words. Everything after that is the real
system: uvicorn serving app.main:app, the reading-session endpoints, the intervention engine
and Postgres.

Run from backend/ (Postgres up: docker compose up -d db):

    python -m demo.reading_session                 # one run, then the server stops
    python -m demo.reading_session --keep-serving  # same, then leave the server up
    python -m demo.reading_session --web           # fresh database + the storybook page
                                                   # (SCRUM-147); the browser drives it
    python -m demo.reading_session --web --mic     # + "Read it yourself": the speech
                                                   # models in their own process (SCRUM-149)

Steps:
1. Wipe and migrate the demo database (eris_demo, created if missing). Any database whose
   name does not contain "demo" is refused before anything is touched.
2. Add a demo parent and child, and a hand-written skill_profile_snapshots row standing in
   for a finished assessment.
3. Start uvicorn on that database (refusing a port that is already taken) and wait for /health.
4. POST /reading-sessions, one POST /reading-sessions/{id}/segments per sentence, then
   POST /reading-sessions/{id}/close.
5. Read what was stored back from Postgres and print it.

Same output every run: each segment's exploration is seeded with "<session id>:<position>"
(app.interventions.segments.segment_rng), and a wiped database gives the same ids. A stale
session is not left to the wipe alone: if starting returns 409 session_in_progress, that
session is closed through the API and the start is retried once.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from eris.error_types import NON_ERROR_TYPES
from eris_intervention.session_bridge import (
    _RELIABILITY_RANK,
    COUNT_ONLY_BELOW_THRESHOLD,
    DEFAULT_MIN_RELIABILITY,
    DISABLED_ERROR_TYPES,
)
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.config import get_config, get_settings
from app.db.models import (
    Child,
    InterventionHistoryEntry,
    Parent,
    ReadingSegment,
    ReadingSession,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
# The model environment: torch/NeMo live in the repo-root .venv, not the backend's.
DEFAULT_MODEL_PYTHON = REPO_ROOT / ".venv" / (
    "Scripts/python.exe" if sys.platform == "win32" else "bin/python")
DEFAULT_ASR_PORT = 8766
WORKER_SCRIPT = BACKEND_DIR / "app" / "speech" / "worker.py"  # the speech-model worker
MODEL_LOAD_TIMEOUT_S = 900.0
PASSAGE_LIBRARY = BACKEND_DIR.parent / "passage_library" / "passage_library.json"
# SCRUM-145: the page[].image_file paths in passage_library.json ("images/PASS_001/page_01.png")
# are relative to this directory's parent - i.e. to passage_library/ itself.
PASSAGE_LIBRARY_DIR = PASSAGE_LIBRARY.parent
PASSAGE_ID = "PASS_001"
DEMO_DATABASE = "eris_demo"
DEFAULT_PORT = 8765
DEMO_PARENT_EMAIL = "demo-parent@example.invalid"
DEMO_CHILD_NAME = "Demo Child"

# Stands in for a finished assessment: same shape as the assessment output's "skills" object.
DEMO_SKILLS = {
    "blending": {"score": 0.5, "n_scorable": 4, "confidence": "medium"},
    "letter_sound": {"score": 0.4, "n_scorable": 6, "confidence": "medium"},
    "sight_word": {"score": 0.75, "n_scorable": 12, "confidence": "high"},
    "nonword": {"score": 0.25, "n_scorable": 4, "confidence": "medium"},
    "comprehension": None,  # not reached
}


def _err(error_type: str, word: str, heard: str | None = None,
         reliability: str = "medium") -> dict[str, Any]:
    return {"type": error_type, "word": word, "heard": heard, "reliability": reliability}


# Sentence number (1-based, in passage order) -> the errors scripted for that sentence. A
# word must appear in its sentence; build_segments() checks this. Sentences not listed are
# read cleanly. The story: the same sound slip on "rat" recurs, so the engine tries something
# else; later slips resolve on a clean sentence, so what helped is kept.
SCRIPT: dict[int, list[dict[str, Any]]] = {
    2: [_err("phonological_substitution", "rat", heard="rap")],
    3: [_err("phonological_substitution", "rat", heard="rap")],
    4: [_err("phonological_substitution", "fast", heard="fask")],
    5: [_err("visual_reversal", "But", heard="dut")],
    6: [_err("phonological_substitution", "mat", heard="mad")],
    8: [_err("repetition", "rat")],
    9: [_err("hesitation", "searched")],
    10: [_err("whole_word_guessing", "dustbin", heard="dishes"), _err("repetition", "the")],
    12: [_err("phonological_substitution", "mat", heard="mad")],
    14: [_err("visual_reversal", "Fat", heard="Tat", reliability="low")],
    15: [_err("omission", "No")],
}


# --- the passage and the scripted segments -----------------------------------------------------


def load_passage(passage_id: str = PASSAGE_ID, path: Path = PASSAGE_LIBRARY) -> dict[str, Any]:
    for passage in json.loads(path.read_text(encoding="utf-8")):
        if passage["passage_id"] == passage_id:
            return passage
    raise LookupError(f"{passage_id} is not in {path}")


def full_passage_text(passage: dict[str, Any]) -> str:
    """The story's full text, in reading order, for sentence splitting.

    SCRUM-142 replaced the single joined-text `text` field with a `pages[]` array (one
    caption per story page, so the illustration and that page's own text can be shown
    together). Join the pages back into one string here rather than changing what counts
    as a "sentence" for the scripted demo errors: this reproduces the old `text` field
    byte-for-byte (illustration-only pages have an empty caption and are skipped), so
    `split_sentences()` and the by-sentence-number SCRIPT above are unaffected."""
    if "pages" in passage:
        return " ".join(page["text"] for page in passage["pages"] if page["text"])
    return passage["text"]  # pre-SCRUM-142 flat shape, kept for any caller still on it


def split_sentences(passage_text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", passage_text.strip()) if s]


def pages_for_sentences(passage: dict[str, Any]) -> list[tuple[int, str] | None]:
    """SCRUM-145: for each sentence `split_sentences(full_passage_text(passage))` returns, the
    (page_number, image_file) of the page that sentence STARTS on - so the reading view can
    show that page's own illustration alongside its own text instead of one static cover image.

    A picture-book sentence sometimes runs across a page turn (e.g. "The rat saw the cat"
    on one page finishing "and RAN." on the next): full_passage_text() already joins those
    into one sentence for scripted-error purposes, and this keeps that - the earlier page's
    illustration is used for the whole sentence, since that is what the child sees as they
    start reading it.

    None for every sentence of a pre-SCRUM-142 flat passage (no `pages[]` to map to)."""
    sentences = split_sentences(full_passage_text(passage))
    pages = passage.get("pages")
    if not pages:
        return [None] * len(sentences)
    bounds: list[tuple[int, int, str]] = []  # (start_offset, page_number, image_file)
    offset = 0
    for page in pages:
        if not page["text"]:
            continue
        if bounds:
            offset += 1  # the " " full_passage_text() joins non-empty pages with
        bounds.append((offset, page["page_number"], page["image_file"]))
        offset += len(page["text"])
    full_text = full_passage_text(passage)
    result: list[tuple[int, str] | None] = []
    cursor = 0
    for sentence in sentences:
        start = full_text.index(sentence, cursor)
        cursor = start + len(sentence)
        page_number, image_file = next(
            (pn, img) for (page_offset, pn, img) in reversed(bounds) if page_offset <= start)
        result.append((page_number, image_file))
    return result


WORD = re.compile(r"[A-Za-z']+")


def sentence_words(sentence: str) -> list[str]:
    return WORD.findall(sentence)


def sentence_tokens(sentence: str) -> list[dict[str, Any]]:
    """The sentence as words (with their word_index) and the text between them, in order, so
    the page can mark a word by the same index the candidate errors use."""
    tokens: list[dict[str, Any]] = []
    end = 0
    for index, match in enumerate(WORD.finditer(sentence)):
        if match.start() > end:
            tokens.append({"text": sentence[end:match.start()], "word_index": None})
        tokens.append({"text": match.group(0), "word_index": index})
        end = match.end()
    if end < len(sentence):
        tokens.append({"text": sentence[end:], "word_index": None})
    return tokens


def _candidate_error(scripted: dict[str, Any], sentence: str) -> dict[str, Any]:
    words = [w.lower() for w in sentence_words(sentence)]
    target = scripted["word"].lower()
    if target not in words:
        raise ValueError(f"scripted word {scripted['word']!r} is not in {sentence!r}")
    index = words.index(target)
    if scripted["type"] == "repetition":  # the shape eris/pipeline.py emits for a repetition
        error = {"type": "repetition", "heard": scripted["word"], "after_word_index": index}
    else:
        error = {"type": scripted["type"], "word": scripted["word"], "word_index": index,
                 "expected": scripted["word"]}
        if scripted["heard"] is not None:
            error["observed"] = scripted["heard"]
    # "scripted", not a model name: nothing here came from the speech models.
    error.update(evidence=["scripted"], reliability=scripted["reliability"])
    return error


@dataclass(frozen=True)
class ScriptedSegment:
    number: int  # 1-based sentence number
    segment_id: str
    sentence: str
    candidate_errors: list[dict[str, Any]]


def build_segments(passage: dict[str, Any],
                   script: dict[int, list[dict[str, Any]]] = SCRIPT) -> list[ScriptedSegment]:
    sentences = split_sentences(full_passage_text(passage))
    unknown = sorted(set(script) - set(range(1, len(sentences) + 1)))
    if unknown:
        raise ValueError(f"script names sentences {unknown}; the passage has {len(sentences)}")
    return [
        ScriptedSegment(
            number=n, segment_id=f"{passage['passage_id']}-s{n:02d}", sentence=sentence,
            candidate_errors=[_candidate_error(e, sentence) for e in script.get(n, [])],
        )
        for n, sentence in enumerate(sentences, start=1)
    ]


# --- the demo database ----------------------------------------------------------------------


def default_database_url() -> str:
    url = make_url(get_settings().database_url).set(database=DEMO_DATABASE)
    return url.render_as_string(hide_password=False)


def require_demo_database(database_url: str | URL) -> URL:
    """The wipe below is destructive: only a database named for the demo is ever touched."""
    url = make_url(database_url)
    name = url.database or ""
    if "demo" not in name:
        raise ValueError(f"Refusing to wipe database {name!r}: its name must contain 'demo'.")
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise ValueError(f"Database name {name!r} must be letters, digits and underscores.")
    return url


def reset_demo_database(database_url: str | URL) -> Engine:
    """Create the demo database if missing, empty it and migrate it to head."""
    url = require_demo_database(database_url)
    admin = create_engine(url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"),
                                  {"n": url.database}).first()
            if exists is None:
                conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin.dispose()

    engine = create_engine(url, poolclass=NullPool)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url",
                        url.render_as_string(hide_password=False).replace("%", "%%"))
    command.upgrade(cfg, "head")
    return engine


def seed_demo_child(engine: Engine, skills: dict[str, Any] = DEMO_SKILLS) -> int:
    """A demo parent and child, plus the skill_profile_snapshots row a finished assessment
    would have written (nothing writes one yet, so it is inserted by hand)."""
    with engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES (:e, 'email') RETURNING id"
        ), {"e": DEMO_PARENT_EMAIL}).scalar_one()
        child = conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, :n, '2018-01-01', 2) RETURNING id"
        ), {"p": parent, "n": DEMO_CHILD_NAME}).scalar_one()
        assessment = conn.execute(text(
            "INSERT INTO assessment_sessions (child_id, config_version, status) "
            "VALUES (:c, :v, 'completed') RETURNING id"
        ), {"c": child, "v": get_config()["config_version"]}).scalar_one()
        conn.execute(text(
            "INSERT INTO skill_profile_snapshots (session_id, child_id, scores_json, "
            "confidence_json) VALUES (:s, :c, CAST(:scores AS jsonb), CAST('{}' AS jsonb))"
        ), {"s": assessment, "c": child, "scores": json.dumps(skills)})
        # Reading sessions are seeded from the assessment the learner profile points to.
        conn.execute(text(
            "INSERT INTO learner_profiles (child_id, last_session_id) VALUES (:c, :s)"
        ), {"c": child, "s": assessment})
    return child


def find_demo_child(db: Session) -> int | None:
    """The child seed_demo_child() added, found by the demo parent's email."""
    return db.scalar(select(Child.id).join(Parent, Child.parent_id == Parent.id)
                     .where(Parent.email == DEMO_PARENT_EMAIL).order_by(Child.id))


# --- the real server, over real HTTP ----------------------------------------------------------


def _require_free_port(port: int) -> None:
    # Otherwise /health could be answered by some other server on another database.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            raise RuntimeError(
                f"Port {port} is already in use (a demo server left running?). Stop it, "
                "or pass --port."
            ) from None


@contextmanager
def demo_server(database_url: str | URL, port: int = DEFAULT_PORT,
                startup_timeout: float = 30.0, app_target: str = "app.main:app",
                asr_url: str | None = None) -> Iterator[str]:
    """uvicorn serving app_target on the demo database; yields its base URL. asr_url is the
    speech-model worker for the demo page's mic mode (None: mic mode off)."""
    url = require_demo_database(database_url)
    _require_free_port(port)
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    env.pop("DEMO_ASR_URL", None)  # mic mode only when asked for, never inherited
    if asr_url is not None:
        env["DEMO_ASR_URL"] = asr_url
    env["DEMO_WARM_PHONES"] = "1"  # the page app looks the passage's phones up at start
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", app_target, "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=BACKEND_DIR, env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + startup_timeout
        while True:
            if process.poll() is not None:
                raise RuntimeError(f"the server exited with code {process.returncode}")
            try:
                with urllib.request.urlopen(f"{base_url}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            if time.monotonic() > deadline:
                raise RuntimeError(f"the server did not answer /health in {startup_timeout}s")
            time.sleep(0.2)
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class ApiError(RuntimeError):
    def __init__(self, path: str, status: int, body: Any) -> None:
        super().__init__(f"POST {path} -> {status}: {body}")
        self.status = status
        self.body = body


class Api:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def post(self, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        request = urllib.request.Request(
            self.base_url + path, method="POST",
            data=json.dumps(body if body is not None else {}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, raw.decode(errors="replace")

    def expect(self, path: str, status: int, body: dict[str, Any] | None = None) -> Any:
        got, payload = self.post(path, body)
        if got != status:
            raise ApiError(path, got, payload)
        return payload


def start_session(api: Api, child_id: int) -> tuple[dict[str, Any], list[int]]:
    """Start a session; a session left open (a crashed run) is closed first. Returns the
    started session and the ids of any stale sessions closed on the way."""
    closed: list[int] = []
    status, body = api.post("/reading-sessions", {"child_id": child_id})
    if status == 409 and body["detail"]["code"] == "session_in_progress":
        stale = body["detail"]["reading_session_id"]
        api.expect(f"/reading-sessions/{stale}/close", 200)
        closed.append(stale)
        status, body = api.post("/reading-sessions", {"child_id": child_id})
    if status != 201:
        raise ApiError("/reading-sessions", status, body)
    return body, closed


# --- one run ----------------------------------------------------------------------------------


@dataclass
class DemoRun:
    child_id: int
    session_id: int
    stale_sessions_closed: list[int]
    steps: list[tuple[ScriptedSegment, list[dict[str, Any]]]] = field(default_factory=list)
    closed: dict[str, Any] = field(default_factory=dict)
    stored: dict[str, Any] = field(default_factory=dict)

    def sequence(self) -> list[tuple[str, list[tuple[str, str, str]]]]:
        """What was shown, per segment - the thing two fresh runs must agree on."""
        return [
            (seg.segment_id, [(i["error_type"], i["intervention_id"], i["word"]) for i in shown])
            for seg, shown in self.steps
        ]

    def fingerprint(self) -> str:
        payload = json.dumps({"sequence": self.sequence(), "records": self.stored["records"]})
        return hashlib.sha256(payload.encode()).hexdigest()[:12]


def read_stored(engine: Engine, session_id: int) -> dict[str, Any]:
    """What the run left in Postgres, read back independently of the API responses."""
    with Session(engine) as db:
        row = db.get(ReadingSession, session_id)
        segments = db.scalars(select(ReadingSegment)
                              .where(ReadingSegment.reading_session_id == session_id)
                              .order_by(ReadingSegment.position)).all()
        records = db.scalars(select(InterventionHistoryEntry)
                             .where(InterventionHistoryEntry.reading_session_id == session_id)
                             .order_by(InterventionHistoryEntry.position)).all()
        return {
            "status": row.status.value,
            "ended_at": row.ended_at,
            "segments": [(s.position, s.segment_id) for s in segments],
            "records": [(r.position, r.error_type.value, r.intervention_id, r.outcome.value,
                         r.reward) for r in records],
        }


def run_session(api: Api, engine: Engine, child_id: int,
                segments: list[ScriptedSegment]) -> DemoRun:
    started, stale = start_session(api, child_id)
    run = DemoRun(child_id=child_id, session_id=started["reading_session_id"],
                  stale_sessions_closed=stale)
    for seg in segments:
        body = api.expect(f"/reading-sessions/{run.session_id}/segments", 200,
                          {"segment_id": seg.segment_id, "candidate_errors": seg.candidate_errors})
        run.steps.append((seg, body["interventions"]))
    run.closed = api.expect(f"/reading-sessions/{run.session_id}/close", 200)
    run.stored = read_stored(engine, run.session_id)
    return run


def run_demo(database_url: str | URL, port: int = DEFAULT_PORT,
             keep_serving: bool = False, out: Callable[[str], None] = print) -> DemoRun:
    passage = load_passage()
    segments = build_segments(passage)
    engine = reset_demo_database(database_url)
    try:
        child_id = seed_demo_child(engine)
        with demo_server(database_url, port) as base_url:
            run = run_session(Api(base_url), engine, child_id, segments)
            print_report(run, passage, out)
            if keep_serving:
                out(f"\nServer still running at {base_url} (docs at {base_url}/docs). "
                    "Ctrl+C to stop.")
                _serve_until_interrupted()
        return run
    finally:
        engine.dispose()


def _serve_until_interrupted() -> None:
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


@contextmanager
def web_demo(database_url: str | URL, port: int = DEFAULT_PORT,
             asr_url: str | None = None) -> Iterator[str]:
    """A wiped and seeded demo database, and the demo app (the real API plus the page at
    /demo/) serving it. The browser drives the session; nothing is submitted here."""
    engine = reset_demo_database(database_url)
    try:
        seed_demo_child(engine)
    finally:
        engine.dispose()
    with demo_server(database_url, port, app_target="demo.web_app:app",
                     asr_url=asr_url) as base_url:
        yield base_url


def _worker_health(base_url: str) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(f"{base_url}/health", timeout=2) as response:
            return json.load(response)
    except (urllib.error.URLError, ConnectionError, TimeoutError, ValueError):
        return None


@contextmanager
def asr_worker(model_python: str | Path = DEFAULT_MODEL_PYTHON, port: int = DEFAULT_ASR_PORT,
               load_timeout: float = MODEL_LOAD_TIMEOUT_S,
               out: Callable[[str], None] = print,
               temp_dir: str | Path | None = None) -> Iterator[str]:
    """app/speech/worker.py on the model environment; yields its URL once the models are
    loaded (they load once, at worker start), and stops it afterwards. temp_dir: where the
    worker's temporary files go (NeMo unpacks its checkpoint there) - for a full system drive."""
    model_python = Path(model_python)
    if not model_python.exists():
        raise RuntimeError(f"No model environment at {model_python}; pass --model-python.")
    env = dict(os.environ)
    if temp_dir is not None:
        temp_dir = Path(temp_dir)
        if not temp_dir.is_dir():
            raise RuntimeError(f"--model-temp-dir {temp_dir} is not an existing directory.")
        env.update(TEMP=str(temp_dir), TMP=str(temp_dir), TMPDIR=str(temp_dir))
    _require_free_port(port)
    process = subprocess.Popen(
        [str(model_python), str(WORKER_SCRIPT), "--port", str(port)],
        cwd=REPO_ROOT, env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        out("Loading the speech models (once; this can take a minute or two)...")
        started = time.monotonic()
        next_note = started + 15
        while True:
            if process.poll() is not None:
                raise RuntimeError(
                    f"the speech-model worker exited with code {process.returncode}")
            health = _worker_health(base_url)
            if health is not None and health["status"] == "ready":
                out(f"Speech models ready ({time.monotonic() - started:.0f}s).")
                break
            if health is not None and health["status"] == "error":
                raise RuntimeError(f"the speech models failed to load:\n{health['detail']}")
            now = time.monotonic()
            if now > started + load_timeout:
                raise RuntimeError(f"the speech models did not load in {load_timeout:.0f}s")
            if now > next_note:
                out(f"  still loading ({now - started:.0f}s)...")
                next_note = now + 15
            time.sleep(0.5)
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def serve_web(database_url: str | URL, port: int = DEFAULT_PORT,
              out: Callable[[str], None] = print, mic: bool = False,
              model_python: str | Path = DEFAULT_MODEL_PYTHON,
              asr_port: int = DEFAULT_ASR_PORT,
              model_temp_dir: str | Path | None = None) -> None:
    with contextlib.ExitStack() as stack:
        asr_url = None
        if mic:
            asr_url = stack.enter_context(asr_worker(model_python, asr_port, out=out,
                                                     temp_dir=model_temp_dir))
        base_url = stack.enter_context(web_demo(database_url, port, asr_url=asr_url))
        mode = " - Read it yourself is on" if mic else ""
        out(f"Demo database reset and seeded. Open {base_url}/demo/{mode} (Ctrl+C to stop).")
        _serve_until_interrupted()


# --- printing -------------------------------------------------------------------------------


def _marked(sentence: str, errors: list[dict[str, Any]]) -> str:
    indexes = {e.get("word_index", e.get("after_word_index")) for e in errors}
    words = iter(range(len(sentence_words(sentence))))
    return re.sub(r"[A-Za-z']+",
                  lambda m: f"[{m.group(0)}]" if next(words) in indexes else m.group(0),
                  sentence)


def not_acted_on_reason(error: dict[str, Any]) -> str | None:
    """Why the engine does not act on this error (the controller's own rules), or None if it
    can act on it. Shared by this report and the web page; live speech (SCRUM-149) can give
    any of these, the script only the first two."""
    if error["type"] in NON_ERROR_TYPES:
        return "not one of the six error types, so not counted"
    if error["type"] in DISABLED_ERROR_TYPES:
        return "interventions for this type are currently paused"
    if _RELIABILITY_RANK[error["reliability"]] < _RELIABILITY_RANK[DEFAULT_MIN_RELIABILITY]:
        if error["type"] in COUNT_ONLY_BELOW_THRESHOLD:
            return f"counted, but below the {DEFAULT_MIN_RELIABILITY} bar for acting on it"
        return f"below the {DEFAULT_MIN_RELIABILITY} bar, so not counted or acted on"
    return None


def _not_acted_on(error: dict[str, Any]) -> str:
    reason = not_acted_on_reason(error)
    return "" if reason is None else f" - not acted on: {reason}"


def print_report(run: DemoRun, passage: dict[str, Any],
                 out: Callable[[str], None] = print) -> None:
    out(f'{passage["passage_id"]} "{passage["title"]}" - reading session {run.session_id} '
        f"for child {run.child_id}")
    for stale in run.stale_sessions_closed:
        out(f"(closed reading session {stale}, left open by an earlier run)")
    last: dict[str, str] = {}  # error type -> the intervention shown for it last time
    for seg, shown in run.steps:
        out(f"\n{seg.number:>2}. {_marked(seg.sentence, seg.candidate_errors)}")
        for error in seg.candidate_errors:
            word = error.get("word") or error.get("heard")
            heard = f' (heard "{error["observed"]}")' if "observed" in error else ""
            out(f'    detected: {error["type"]} on "{word}"{heard}, '
                f'reliability {error["reliability"]}{_not_acted_on(error)}')
        if not seg.candidate_errors:
            out("    read cleanly")
        elif not shown:
            out("    -> no intervention shown")
        for item in shown:
            before = last.get(item["error_type"])
            change = ""
            if before is not None:
                change = ("   (same as last time)" if before == item["intervention_id"]
                          else f"   (changed from {before})")
            out(f'    -> {item["label"]} [{item["intervention_id"]}, {item["modality"]}, '
                f'{item["delivery"]}]{change}')
            last[item["error_type"]] = item["intervention_id"]

    c = run.closed
    out(f"\nClosed: {c['segments']} segments, {c['interventions_shown']} interventions shown, "
        f"unresolved {c['unresolved_counts']}")
    out(f"\nStored in Postgres (reading session {run.session_id}, "
        f"status {run.stored['status']}):")
    out(f"  {'#':>2}  {'error type':<26} {'intervention':<24} {'outcome':<14} reward")
    for position, error_type, intervention_id, outcome, reward in run.stored["records"]:
        out(f"  {position:>2}  {error_type:<26} {intervention_id:<24} {outcome:<14} "
            f"{'-' if reward is None else reward}")
    out(f"\nSequence fingerprint: {run.fingerprint()} (the same on every fresh run)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", default=default_database_url(),
                        help=f"demo database; wiped every run (default: {DEMO_DATABASE} on "
                             "the DATABASE_URL server). Its name must contain 'demo'.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keep-serving", action="store_true",
                      help="leave the server running after the run")
    mode.add_argument("--web", action="store_true",
                      help="reset and seed, then serve the storybook page at /demo/; the "
                           "browser drives the session")
    parser.add_argument("--mic", action="store_true",
                        help="with --web: also offer 'Read it yourself' (live mic through "
                             "the speech models, run in their own process)")
    parser.add_argument("--model-python", default=str(DEFAULT_MODEL_PYTHON),
                        help="python of the environment with the speech models")
    parser.add_argument("--asr-port", type=int, default=DEFAULT_ASR_PORT)
    parser.add_argument("--model-temp-dir",
                        help="with --mic: temporary folder for the speech-model worker (NeMo "
                             "unpacks its checkpoint there); use one on a drive with space")
    args = parser.parse_args(argv)
    if args.mic and not args.web:
        parser.error("--mic needs --web (it is a mode of the web page)")
    if args.model_temp_dir and not args.mic:
        parser.error("--model-temp-dir only applies with --mic")
    try:
        if args.web:
            serve_web(args.database_url, args.port, mic=args.mic,
                      model_python=args.model_python, asr_port=args.asr_port,
                      model_temp_dir=args.model_temp_dir)
        else:
            run_demo(args.database_url, args.port, keep_serving=args.keep_serving)
    except (ValueError, RuntimeError) as error:
        print(f"demo failed: {error}", file=sys.stderr)
        return 1
    except OperationalError as error:
        print(f"demo failed: Postgres not reachable - is `docker compose up -d db` running?\n"
              f"{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
