"""Assessment service (D2-4): connects the database, the content bank, the stage state machine
(D2-2) and the profile builder (D2-3).

No decisions are taken here. On every call the session state is rebuilt from the stored rows
(stage_runs, item_responses), `next_action` says what happens next, and this module only does
what it says: record a stage outcome, open a stage run, pick the requested items from the content
bank, or, at the end, store the profiles that `build_profiles` returns. A restart never loses a
session, because nothing lives in memory between calls.

Stage 1 starts with the preamble from config (stage1.preamble: mic check, then the practice
item; with stage1.practice_before_task the practice item waits until that task's first item is
next). Those answers are stored but never enter a score. Every answer is scored (correct or
wrong): no answer counts as wrong with reason no_response, and no item is ever offered again.
A stage with no speech in any spoken answer is a technical problem: the state machine ends the
session as insufficient_data and the learner profile is left unchanged.

Spoken answers are listened for by the speech worker (ASM-9, app/api/session_listen.py): the
mic check is passed or not (a quiet one stores nothing and is asked again, so Stage 1 is only
served after one passes; a silent mic check stored before this rule still stops the session),
and each spoken item or passage is heard and stored here, never sent by the client. The first
"nothing heard" for a served item stores nothing and asks the child to move closer (remembered
in assessment_sessions.listen_state_json, as nothing lives in memory); the second is stored as
wrong with reason no_response.

The assessment places a child once (ASM-10, see app/assessment/placement.py): a placed child
cannot start another one (assessment_done), and the learner profile is written once, by the
finish that places the child. An unfinished assessment is resumed, not restarted
(session_in_progress carries its id). Insufficient data or an early stop places nobody, so the
child may start again.

Only word-level results and metrics are stored, never audio.
"""
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import null, select
from sqlalchemy.orm import Session

from app.assessment.placement import placed_profile
from app.assessment.profile_builder import (
    AssessmentEvidence,
    ChildInfo,
    ErrorEvent,
    PassageReading,
    SessionInfo,
    build_profiles,
)
from app.assessment.profile_models import AssessmentProfiles
from app.assessment.scoring import (
    ItemPool,
    ItemResult,
    ScoreReason,
    SpeechInput,
    SpeechWord,
    Verdict,
    make_item_result,
    score_speech_response,
    score_tap_response,
    to_item_response_row,
)
from app.assessment.state_machine import (
    STAGES,
    AssessmentState,
    Decision,
    Finish,
    PassageMetrics,
    ServeItems,
    StageComplete,
    StageResult,
    StopReason,
    next_action,
    per_level,
)
from app.config import get_config
from app.db.enums import ErrorType, EvidenceLevel, ResponseStatus, StageOutcome
from app.db.models import (
    AssessmentSession,
    Child,
    ComprehensionQuestion,
    ErrorProfileSnapshot,
    Item,
    ItemResponse,
    LearnerProfile,
    Passage,
    SkillProfileSnapshot,
    StageRun,
)

IN_PROGRESS = "in_progress"
FINISHED = "finished"  # the state machine reached its decision and the profiles are stored
STOPPED_EARLY = "stopped_early"  # ended before a decision; no profiles, learner unchanged

# Content-bank pool (D1-4 seed, items.pool) each request is drawn from: Stage 1 items from
# "core", Stage 2 ladder words from "ladder" and nonwords from "nonword". The seed's "reserve" and
# "spare" items are no longer served: every stage serves its planned items only (ASM-3).
_STAGE1_POOL = "core"
_STAGE2_POOLS = {"ladder": "ladder", "nonword": "nonword"}

ITEM, PASSAGE, QUESTION = "item", "passage", "question"
MIC_CHECK = "mic_check"  # the preamble pool of the mic check item
PRACTICE = "practice"  # the preamble pool of the practice word

# Prompt fields a client may show. Anything else in prompt_json is never sent. 1C's `grapheme` is
# the letters the child sees and says the sound of (the item's answer, shown on purpose: the
# answer is the sound, judged by the phone model). Spoken cues go under prompt["audio"]: they are
# played, never displayed. A 1B item's `sounds` stay in expected_json: they are its answer. A 1A
# item's `sounds` are shown as letter tiles (config 1.15.0); no sound clips are sent, so nothing
# is played. A 2E nonword's `say_like` ("rhymes with rib") stays in the content and is not sent:
# it would tell the child how to read the made-up word.
PROMPT_FIELDS = ("instruction", "word", "nonword", "grapheme", "sounds", "picture")
AUDIO_FIELDS = ("tts_text",)


# --- Errors ------------------------------------------------------------------------------------


class AssessmentError(Exception):
    code = "assessment_error"

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class ChildNotFound(AssessmentError):
    code = "child_not_found"


class SessionNotFound(AssessmentError):
    code = "session_not_found"


class SessionFinished(AssessmentError):
    code = "session_finished"


class SessionNotFinished(AssessmentError):
    code = "session_not_finished"


class ItemNotServed(AssessmentError):
    code = "item_not_served"


class InvalidResponse(AssessmentError):
    code = "invalid_response"


class ContentExhausted(AssessmentError):
    """The state machine asked for items the content bank does not hold (a content gap)."""

    code = "content_exhausted"


class ConfigChanged(AssessmentError):
    code = "config_changed"


class SessionInProgress(AssessmentError):
    """The child already has an assessment in progress (detail.session_id)."""

    code = "session_in_progress"


class AssessmentDone(AssessmentError):
    """The child has already been placed by an assessment (detail.session_id is the one that
    placed them). The assessment runs once per child; later level changes come from reading
    sessions (ASM-10)."""

    code = "assessment_done"


class NotASpeechItem(AssessmentError):
    """Listen was asked for an item that is tapped (or the mic check, which has its own route);
    or a spoken answer was sent to /responses, which takes taps and choices only."""

    code = "not_a_speech_item"


class MicCheckNotDue(AssessmentError):
    """The mic check was asked for when the session is not at the mic check step."""

    code = "mic_check_not_due"


# --- Inputs and outputs ------------------------------------------------------------------------


@dataclass(frozen=True)
class SpeechResultIn:
    """Stand-in for the speech pipeline's result for one spoken word (real audio: Day 3)."""

    words: Sequence[SpeechWord]
    speech_duration_ms: float
    asr_model: str
    pipeline_version: str
    noise_flag: bool = False
    self_corrected: bool = False
    error_events: Sequence[Mapping[str, Any]] = ()
    error_detail: Sequence[Mapping[str, Any]] = ()  # not an error type: stored, never counted


@dataclass(frozen=True)
class PassageResultIn:
    """Stand-in for the speech pipeline's metrics for one read passage (Stage 3)."""

    words_total: int
    words_correct: int
    wpm: float
    long_pauses: int
    asr_model: str
    pipeline_version: str
    long_pause_total_ms: int = 0
    self_correction_count: int = 0
    time_to_first_speech_ms: int | None = None
    error_events: Sequence[Mapping[str, Any]] = ()
    error_detail: Sequence[Mapping[str, Any]] = ()  # not an error type: stored, never counted


@dataclass(frozen=True)
class ResponseIn:
    item_id: int
    attempt_no: int
    # What item_id refers to: item, passage or question (each has its own ids). The API always
    # sends it; None matches by id alone.
    target: str | None = None
    response_time_ms: int | None = None
    chosen_option: str | None = None
    speech_result: SpeechResultIn | None = None
    passage_result: PassageResultIn | None = None
    # True only when the speech worker heard (or did not hear) the answer: spoken items and the
    # passage are never answered by the client (ASM-9).
    listened: bool = False


@dataclass(frozen=True)
class ServedItem:
    target: str  # item, passage or question
    item_id: int
    task_code: str
    stage_no: int
    response_type: str
    attempt_no: int
    prompt: dict[str, Any]
    options: list[Any] | None
    stage_run_id: int = 0


@dataclass(frozen=True)
class Progress:
    stage: int
    item_number: int
    items_in_stage: int


@dataclass(frozen=True)
class Step:
    kind: str  # mic_check, practice, item, stage_transition, finished
    item: ServedItem | None = None
    progress: Progress | None = None
    decision: Decision | None = None


@dataclass(frozen=True)
class Submitted:
    response_id: int
    status: ResponseStatus
    duplicate: bool


@dataclass(frozen=True)
class SessionResult:
    session: AssessmentSession
    decision: dict[str, Any] | None
    skill_profile: dict[str, Any] | None
    error_profile: dict[str, Any] | None
    learner_profile: dict[str, Any] | None
    learner_profile_updated: bool


# --- Loading and rebuilding --------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class _Row:
    """One stored response with what is needed to rebuild the state."""

    response: ItemResponse
    run: StageRun
    item: Item | None = None
    question: ComprehensionQuestion | None = None
    passage: Passage | None = None

    @property
    def target(self) -> tuple[str, int]:
        r = self.response
        if r.item_id is not None:
            return ITEM, r.item_id
        if r.question_id is not None:
            return QUESTION, r.question_id
        return PASSAGE, r.passage_id

    @property
    def events(self) -> dict[str, Any]:
        e = self.response.events_json
        return e if isinstance(e, dict) else {}


@dataclass
class _Loaded:
    session: AssessmentSession
    child: Child
    cfg: Mapping[str, Any]
    runs: list[StageRun]
    rows: list[_Row] = field(default_factory=list)

    def preamble_pools(self) -> set[str]:
        return set(self.cfg["stage1"]["preamble"])

    def is_preamble(self, row: _Row) -> bool:
        return row.item is not None and row.item.pool in self.preamble_pools()

    def runs_of(self, stage: int) -> list[StageRun]:
        return [r for r in self.runs if r.stage_no == stage]

    def open_run(self, stage: int) -> StageRun | None:
        runs = self.runs_of(stage)
        return runs[-1] if runs and runs[-1].outcome is None else None

    def rows_in(self, run: StageRun) -> list[_Row]:
        return [row for row in self.rows if row.run.id == run.id]


def _load(
    db: Session, session_id: int, *, lock: bool = False, same_config: bool = True
) -> _Loaded:
    """same_config=False loads a session whose rules version is no longer the current one (so
    finish can still close it); nothing may then be asked of the state machine."""
    session = db.get(AssessmentSession, session_id, with_for_update=lock)
    if session is None:
        raise SessionNotFound(f"No assessment session {session_id}.")
    cfg = get_config()
    if same_config and session.config_version != cfg["config_version"]:
        raise ConfigChanged(
            "The assessment rules changed since this session started.",
            session_config_version=session.config_version,
            current_config_version=cfg["config_version"],
        )
    child = db.get(Child, session.child_id)
    runs = list(
        db.scalars(select(StageRun).where(StageRun.session_id == session.id).order_by(StageRun.id))
    )
    loaded = _Loaded(session, child, cfg, runs)
    if not runs:
        return loaded
    by_run = {r.id: r for r in runs}
    responses = db.scalars(
        select(ItemResponse)
        .where(ItemResponse.stage_run_id.in_(by_run))
        .order_by(ItemResponse.id)
    ).all()
    items = _by_id(db, Item, {r.item_id for r in responses})
    questions = _by_id(db, ComprehensionQuestion, {r.question_id for r in responses})
    passages = _by_id(db, Passage, {r.passage_id for r in responses})
    loaded.rows = [
        _Row(
            r,
            by_run[r.stage_run_id],
            items.get(r.item_id),
            questions.get(r.question_id),
            passages.get(r.passage_id),
        )
        for r in responses
    ]
    return loaded


def _by_id(db: Session, model, ids: set[int | None]) -> dict[int, Any]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {row.id: row for row in db.scalars(select(model).where(model.id.in_(ids)))}


def _item_result(row: _Row, cfg: Mapping[str, Any]) -> ItemResult | None:
    """The D2-1 result of an item or question answer (None for a passage)."""
    r, ev = row.response, row.events
    asr = r.asr_json or {}
    if row.item is not None:
        item = row.item
        task, stage, level, item_id = item.task_code, item.stage_no, item.level, r.item_id
    elif row.question is not None:
        task, stage, level, item_id = cfg["stage5"]["task_code"], 5, None, r.question_id
    else:
        return None
    # Rows stored before every answer was scored may hold an older status and an
    # "unscorable_reason"; that key is not read, and such a row never enters a score.
    status = ResponseStatus(r.status)
    reason = ev.get("reason") if status is ResponseStatus.SCORED and r.correct is False else None
    return ItemResult(
        item_id=item_id,
        stage_run_id=row.run.id,
        task_code=task,
        stage_no=stage,
        level=level,
        status=status,
        correct=r.correct,
        response_time_ms=r.response_time_ms,
        attempt_no=r.attempt_no,
        reason=ScoreReason(reason) if reason else None,
        chosen_option=ev.get("chosen_option"),
        said_word=asr.get("said_word"),
        asr_confidence=asr.get("asr_confidence"),
        pool=ItemPool(ev.get("pool", ItemPool.CORE)),
        noise_flag=bool(asr.get("noise_flag", False)),
    )


def _passage_reading(row: _Row) -> PassageReading:
    r, ev, m = row.response, row.events, row.response.asr_json or {}
    status = ResponseStatus(r.status)
    no_response = status is ResponseStatus.SCORED and ev.get("reason") == ScoreReason.NO_RESPONSE
    return PassageReading(
        metrics=PassageMetrics(
            # Nothing read: every word of the passage counts as not read correctly.
            words_total=row.passage.word_count if no_response else m.get("words_total", 0),
            words_correct=m.get("words_correct", 0),
            wpm=m.get("wpm", 0),
            long_pauses=m.get("long_pauses", 0),
            status=status,
            no_speech=no_response,
        ),
        passage_id=str(r.passage_id),
        passage_level=row.passage.level,
        long_pause_total_ms=m.get("long_pause_total_ms", 0),
        self_correction_count=m.get("self_correction_count", 0),
        time_to_first_speech_ms=m.get("time_to_first_speech_ms"),
    )


def _results(loaded: _Loaded) -> list[ItemResult]:
    """Scored-task results; the preamble (mic check, practice) never enters the state."""
    out = []
    for row in loaded.rows:
        if loaded.is_preamble(row):
            continue
        result = _item_result(row, loaded.cfg)
        if result is not None:
            out.append(result)
    return out


def _passage_rows(loaded: _Loaded) -> list[_Row]:
    return [row for row in loaded.rows if row.response.passage_id is not None]


def _stage_results(loaded: _Loaded) -> dict[int, StageResult]:
    out = {}
    for run in loaded.runs:
        if run.outcome is None:
            continue
        s = run.score_json or {}
        out[run.stage_no] = StageResult(
            StageOutcome(run.outcome),
            s.get("score"),
            s.get("borderline", False),
            _stop_reason((s.get("detail") or {}).get("reason")),
        )
    return out


def _stop_reason(value: Any) -> StopReason | None:
    try:
        return StopReason(value) if value else None
    except ValueError:  # a detail "reason" that is not a technical stop
        return None


def _mic_check_heard(loaded: _Loaded) -> bool | None:
    """Speech heard in the (latest) mic check answer; None before it is answered."""
    rows = [row for row in loaded.rows if row.item is not None and row.item.pool == MIC_CHECK]
    if not rows:
        return None
    return rows[-1].events.get("reason") != ScoreReason.NO_RESPONSE


def _state(loaded: _Loaded) -> AssessmentState:
    return AssessmentState(
        grade=loaded.child.grade,
        results=tuple(_results(loaded)),
        passages=tuple(_passage_reading(row).metrics for row in _passage_rows(loaded)),
        stage_results=_stage_results(loaded),
        mic_check_heard=_mic_check_heard(loaded),
    )


# --- Stage runs --------------------------------------------------------------------------------


def _open_run(db: Session, loaded: _Loaded, stage: int) -> StageRun:
    run = loaded.open_run(stage)
    if run is None:
        run = StageRun(session_id=loaded.session.id, stage_no=stage, started_at=_now())
        db.add(run)
        db.flush()
        loaded.runs.append(run)
    return run


def _record_stage(db: Session, loaded: _Loaded, action: StageComplete) -> None:
    """Store a stage outcome the state machine produced (once; a repeated call is a no-op)."""
    run = _open_run(db, loaded, action.stage)
    ended = _now()
    run.outcome = action.outcome
    run.ended_at = ended
    run.score_json = {
        "score": action.score,
        "borderline": action.borderline,
        "detail": dict(action.detail),
    }
    # A stage with no answers of its own (Stage 4 is computed from the Stage 3 recording) has no
    # duration of its own.
    if loaded.rows_in(run):
        run.duration_ms = int((ended - run.started_at).total_seconds() * 1000)
    db.flush()


# --- Picking items from the content bank -------------------------------------------------------


def _stage_of(action: ServeItems, cfg: Mapping[str, Any]) -> int:
    if action.task_code == cfg["stage3"]["task_code"]:
        return 3
    if action.task_code == cfg["stage5"]["task_code"]:
        return 5
    return 1 if action.task_code in cfg["stage1"]["task_order"] else 2


def _pool_for(action: ServeItems, stage: int, cfg: Mapping[str, Any]) -> str:
    if stage == 1:
        return _STAGE1_POOL
    nonword = action.task_code == cfg["stage2"]["nonword_task"]
    return _STAGE2_POOLS["nonword" if nonword else "ladder"]


def _used(loaded: _Loaded, target: str) -> set[int]:
    """Targets already answered in this session (no item is ever served twice)."""
    return {row.target[1] for row in loaded.rows if row.target[0] == target}


def _item_payload(item: Item) -> tuple[str, dict[str, Any], list[Any] | None]:
    p = item.prompt_json or {}
    prompt: dict[str, Any] = {k: p[k] for k in PROMPT_FIELDS if k in p}
    audio = {k: p[k] for k in AUDIO_FIELDS if k in p}
    if audio:
        prompt["audio"] = audio
    return p.get("response_type", "speech"), prompt, p.get("options")


def _serve_item(item: Item, stage: int, run: StageRun) -> ServedItem:
    response_type, prompt, options = _item_payload(item)
    return ServedItem(
        ITEM, item.id, item.task_code, stage, response_type, 1, prompt, options, run.id
    )


def _serve_passage(passage: Passage, run: StageRun, cfg) -> ServedItem:
    return ServedItem(
        PASSAGE, passage.id, cfg["stage3"]["task_code"], run.stage_no, "passage", 1,
        {"title": passage.title, "text": passage.text, "word_count": passage.word_count}, None,
        run.id,
    )


def _serve_question(question: ComprehensionQuestion, run: StageRun, cfg) -> ServedItem:
    options = [{"id": o["id"], "text": o["text"]} for o in question.options_json]
    return ServedItem(
        QUESTION, question.id, cfg["stage5"]["task_code"], 5, "choice", 1,
        {"question": question.question, "type": question.type}, options, run.id,
    )


def _comprehension_passage(loaded: _Loaded) -> int | None:
    """The passage the questions are about: the first usable Stage 3 passage (as D2-3 reports
    in connected_text.passage_id)."""
    for row in _passage_rows(loaded):
        if _passage_reading(row).metrics.usable:
            return row.response.passage_id
    return None


def _pick(db: Session, loaded: _Loaded, action: ServeItems) -> ServedItem:
    cfg = loaded.cfg
    stage = _stage_of(action, cfg)
    if stage in (3, 4):
        used = _used(loaded, PASSAGE)
        query = select(Passage).where(Passage.active.is_(True), Passage.level == action.level)
        if used:
            query = query.where(Passage.id.not_in(used))
        passage = db.scalars(query.order_by(Passage.seed_key)).first()
        if passage is None:
            raise ContentExhausted(
                f"The content bank has no unused passage at level {action.level}.",
                task_code=action.task_code,
            )
        return _serve_passage(passage, _open_run(db, loaded, stage), cfg)
    if stage == 5:
        passage_id = _comprehension_passage(loaded)
        used = _used(loaded, QUESTION)
        query = select(ComprehensionQuestion).where(
            ComprehensionQuestion.passage_id == passage_id
        )
        if used:
            query = query.where(ComprehensionQuestion.id.not_in(used))
        question = db.scalars(query.order_by(ComprehensionQuestion.seed_key)).first()
        if question is None:
            raise ContentExhausted(
                "The content bank has no more questions for the passage that was read.",
                task_code=action.task_code,
                passage_id=passage_id,
            )
        return _serve_question(question, _open_run(db, loaded, 5), cfg)

    used = _used(loaded, ITEM)
    query = (
        select(Item)
        .where(
            Item.active.is_(True),
            Item.task_code == action.task_code,
            Item.pool == _pool_for(action, stage, cfg),
        )
        .order_by(Item.seed_key)
    )
    if action.level is not None:
        query = query.where(Item.level == action.level)
    if used:
        query = query.where(Item.id.not_in(used))
    item = db.scalars(query).first()
    if item is None:
        raise ContentExhausted(
            f"The content bank has no unused {action.task_code} item.", task_code=action.task_code
        )
    return _serve_item(item, stage, _open_run(db, loaded, stage))


# --- The next step -----------------------------------------------------------------------------


def _planned(stage: int, cfg: Mapping[str, Any]) -> int:
    """Number of items in a stage, from config (nothing is served on top)."""
    if stage == 1:
        return sum(cfg["stage1"]["item_counts"].values())
    if stage == 2:
        c = cfg["stage2"]
        ladder = sum(per_level(c["words_per_level"], level) for level in c["levels"])
        return ladder + c["nonword_items"]
    if stage == 3:
        return cfg["stage3"]["passages_per_attempt"]
    if stage == 5:
        return cfg["stage5"]["questions"]
    return 0


def _progress(loaded: _Loaded, served: ServedItem, preamble: bool) -> Progress:
    stage = served.stage_no
    run = next(r for r in loaded.runs if r.id == served.stage_run_id)
    answered = {row.target for row in loaded.rows_in(run) if not loaded.is_preamble(row)}
    if preamble:
        number = 0
    else:
        number = len(answered) + (0 if (served.target, served.item_id) in answered else 1)
    return Progress(stage, number, max(_planned(stage, loaded.cfg), number))


def _step_for(loaded: _Loaded, served: ServedItem) -> Step:
    """A state-machine item: the first one of Stages 2-5 is announced as a stage transition."""
    run = next(r for r in loaded.runs if r.id == served.stage_run_id)
    first_of_stage = not [row for row in loaded.rows_in(run) if not loaded.is_preamble(row)]
    kind = "stage_transition" if served.stage_no > 1 and first_of_stage else "item"
    return Step(kind, served, _progress(loaded, served, False))


def _practice_due(loaded: _Loaded) -> bool:
    """The practice word comes before the Stage 1 items, or, with stage1.practice_before_task,
    just before that task's first item (1D: the practice word is a 1D word)."""
    before = loaded.cfg["stage1"].get("practice_before_task")
    if not before:
        return True
    action = next_action(_state(loaded), loaded.cfg)
    return isinstance(action, ServeItems) and action.task_code == before


def _preamble_step(db: Session, loaded: _Loaded) -> Step | None:
    """Mic check, then the practice item, before the Stage 1 items (the practice item may wait
    for its task, see _practice_due). Each is served once. After a silent mic check nothing
    more is served here: the state machine ends the session."""
    run = loaded.open_run(1)
    # Only the first Stage 1 run has a preamble (older sessions may hold a repeated run).
    if run is None or run.id != loaded.runs_of(1)[0].id:
        return None
    stop_on_silence = loaded.cfg["technical_stop"]["stop_on_silent_mic_check"]
    if stop_on_silence and _mic_check_heard(loaded) is False:
        return None
    done = {row.item.pool for row in loaded.rows_in(run) if loaded.is_preamble(row)}
    for pool in loaded.cfg["stage1"]["preamble"]:
        if pool in done:
            continue
        if pool == PRACTICE and not _practice_due(loaded):
            return None
        item = db.scalars(
            select(Item).where(Item.active.is_(True), Item.pool == pool).order_by(Item.seed_key)
        ).first()
        if item is None:
            raise ContentExhausted(f"The content bank has no {pool} item.", pool=pool)
        served = _serve_item(item, 1, run)
        return Step(pool, served, _progress(loaded, served, True))
    return None


def _advance(db: Session, loaded: _Loaded) -> Step:
    """Work out the next step, storing the stage outcomes the state machine produces on the way."""
    if loaded.session.status != IN_PROGRESS:
        return Step("finished", decision=_stored_decision(loaded.session))
    step = _preamble_step(db, loaded)
    if step is not None:
        return step
    for _ in range(len(STAGES) * 2 + 2):
        action = next_action(_state(loaded), loaded.cfg)
        match action:
            case StageComplete():
                _record_stage(db, loaded, action)
            case ServeItems():
                return _step_for(loaded, _pick(db, loaded, action))
            case Finish():
                return Step("finished", decision=action.decision)
    raise RuntimeError("the state machine did not settle")  # pragma: no cover


# --- Public operations -------------------------------------------------------------------------


def start_session(db: Session, child_id: int) -> tuple[AssessmentSession, Step]:
    """The assessment runs once per child (ASM-10): a child it has placed gets AssessmentDone.
    One assessment in progress per child: SessionInProgress carries its id so the app resumes
    it, and an abandoned one must be finished (it then stops early) before a new one starts.
    The child row is locked for the checks, so two simultaneous requests cannot both open one."""
    child = db.scalars(select(Child).where(Child.id == child_id).with_for_update()).first()
    if child is None:
        raise ChildNotFound(f"No child {child_id}.")
    placed = placed_profile(db, child.id)
    if placed is not None:
        raise AssessmentDone(
            "This child has already been assessed; reading sessions carry on from here.",
            session_id=placed.last_session_id,
        )
    open_session = db.scalars(
        select(AssessmentSession.id).where(
            AssessmentSession.child_id == child.id, AssessmentSession.status == IN_PROGRESS
        )
    ).first()
    if open_session is not None:
        raise SessionInProgress(
            "An assessment is already in progress for this child; finish it first.",
            session_id=open_session,
        )
    cfg = get_config()
    session = AssessmentSession(
        child_id=child.id, config_version=cfg["config_version"], status=IN_PROGRESS
    )
    db.add(session)
    db.flush()
    db.add(StageRun(session_id=session.id, stage_no=1, started_at=_now()))
    db.flush()
    return session, next_step(db, session.id)


def next_step(db: Session, session_id: int) -> Step:
    return _advance(db, _load(db, session_id, lock=True))


def _as_submitted(row: _Row, loaded: _Loaded, duplicate: bool) -> Submitted:
    return Submitted(row.response.id, ResponseStatus(row.response.status), duplicate)


def submit_response(db: Session, session_id: int, body: ResponseIn) -> Submitted:
    loaded = _load(db, session_id, lock=True)
    if loaded.session.status != IN_PROGRESS:
        row = _find_any_duplicate(loaded, body)
        if row is not None:
            return _as_submitted(row, loaded, duplicate=True)
        raise SessionFinished("This assessment session has already finished.")

    served = _advance(db, loaded).item
    if served is not None and (body.item_id, body.attempt_no) == (
        served.item_id,
        served.attempt_no,
    ) and body.target in (None, served.target):
        row = _store_response(db, loaded, served, body)
        loaded.rows.append(row)
        return _as_submitted(row, loaded, duplicate=False)
    # Not the served item: an answer sent again is answered from the stored row.
    dup = _find_any_duplicate(loaded, body)
    if dup is not None:
        return _as_submitted(dup, loaded, duplicate=True)
    if served is None:
        raise SessionFinished("This assessment has no more items; call finish.")
    raise ItemNotServed(
        "This response is not for the item that was served.",
        served_item_id=served.item_id,
        served_attempt_no=served.attempt_no,
    )


def _find_any_duplicate(loaded: _Loaded, body: ResponseIn) -> _Row | None:
    """The latest stored answer for this target (kind and id) and attempt number. Items,
    passages and questions have separate ids, so the kind must match too."""
    for row in reversed(loaded.rows):
        kind, target_id = row.target
        if (
            target_id == body.item_id
            and body.target in (None, kind)
            and row.response.attempt_no == body.attempt_no
        ):
            return row
    return None


# --- Live listening (ASM-9) --------------------------------------------------------------------


@dataclass(frozen=True)
class ListenTarget:
    """What the speech worker must listen for, or the stored answer when this is a resend."""

    served: ServedItem | None = None
    text: str = ""  # the word to say (its expected answer) or the passage text
    level: int | None = None
    stored: Submitted | None = None


@dataclass(frozen=True)
class Listened:
    status: str  # "stored" or "move_closer" (nothing stored: listen again)
    submitted: Submitted | None = None


def _served_now(db: Session, loaded: _Loaded) -> Step:
    if loaded.session.status != IN_PROGRESS:
        raise SessionFinished("This assessment session has already finished.")
    return _advance(db, loaded)


def listen_target(db: Session, session_id: int, item_id: int, target: str) -> ListenTarget:
    """Checks that (target, item_id) is the served spoken item or passage. A resend of an
    answer already stored returns it (nothing to listen to). The caller commits, so no lock is
    held while the worker records."""
    loaded = _load(db, session_id, lock=True)
    probe = ResponseIn(item_id=item_id, attempt_no=1, target=target)
    step = None if loaded.session.status != IN_PROGRESS else _advance(db, loaded)
    served = step.item if step else None
    if served is None or (served.item_id, served.target) != (item_id, target):
        dup = _find_any_duplicate(loaded, probe)
        if dup is not None:
            return ListenTarget(stored=_as_submitted(dup, loaded, duplicate=True))
        if served is None:
            raise SessionFinished("This assessment has no more items; call finish.")
        raise ItemNotServed(
            "This is not the item that was served.",
            served_item_id=served.item_id, served_attempt_no=served.attempt_no,
        )
    if step.kind == MIC_CHECK:
        raise NotASpeechItem("The mic check has its own route: POST /sessions/{id}/mic-check.")
    if served.response_type == "passage":
        return ListenTarget(served, db.get(Passage, served.item_id).text)
    if served.response_type != "speech":
        raise NotASpeechItem("This item is tapped: POST /sessions/{id}/responses.")
    item = db.get(Item, served.item_id)
    return ListenTarget(served, str((item.expected_json or {}).get("answer", "")), item.level)


def store_listened(
    db: Session, session_id: int, item_id: int, target: str, *, heard: bool,
    speech: SpeechResultIn | None = None, passage: PassageResultIn | None = None,
) -> Listened:
    """Store what the worker heard. Nothing heard: the first time for a served item stores
    nothing (move_closer); the second time stores the answer as wrong (no_response)."""
    loaded = _load(db, session_id, lock=True)
    if not heard and loaded.session.status == IN_PROGRESS:
        served = _advance(db, loaded).item
        if served is not None and (served.item_id, served.target) == (item_id, target):
            key = f"{target}:{item_id}:{served.attempt_no}"
            state = dict(loaded.session.listen_state_json or {})
            asked = list(state.get("move_closer", []))
            if key not in asked:
                loaded.session.listen_state_json = {**state, "move_closer": [*asked, key]}
                db.flush()
                return Listened("move_closer")
    body = ResponseIn(
        item_id=item_id, attempt_no=1, target=target, listened=True,
        speech_result=speech if heard else None, passage_result=passage if heard else None,
    )
    return Listened("stored", submit_response(db, session_id, body))


def mic_check_due(db: Session, session_id: int) -> bool:
    """True when the session is at the mic check step; False when it has already passed. The
    caller commits before the worker listens."""
    loaded = _load(db, session_id, lock=True)
    step = _served_now(db, loaded)
    if step.kind == MIC_CHECK:
        return True
    if _mic_check_heard(loaded):
        return False
    raise MicCheckNotDue("This session is not at the mic check.", step_kind=step.kind)


def store_mic_check(db: Session, session_id: int, *, passed: bool,
                    peak_rms: float | None = None) -> bool:
    """A passed mic check is stored (the preamble then moves on to the practice item); a quiet
    one stores nothing, so the mic check is served again. Returns whether it is passed now."""
    loaded = _load(db, session_id, lock=True)
    step = _served_now(db, loaded)
    if step.kind != MIC_CHECK:
        if _mic_check_heard(loaded):
            return True  # passed meanwhile (a resend)
        raise MicCheckNotDue("This session is not at the mic check.", step_kind=step.kind)
    if not passed:
        return False
    served = step.item
    item = db.get(Item, served.item_id)
    result = make_item_result(
        Verdict(status=ResponseStatus.SCORED, correct=True), item_id=item.id,
        stage_run_id=served.stage_run_id, task_code=item.task_code, stage_no=1, level=None,
        response_time_ms=None, attempt_no=served.attempt_no,
    )
    values = to_item_response_row(result)
    values["events_json"] = {**(values["events_json"] or {}), "mic_check": "passed",
                             "peak_rms": peak_rms}
    db.add(ItemResponse(**_sql_nulls(values)))
    db.flush()
    return True


def _error_events(raw: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "error_type": ErrorType(e["error_type"]).value,
            "expected": e.get("expected"),
            "recognized": e.get("recognized"),
            "confidence": e.get("confidence"),
        }
        for e in raw
    ]


def _guessing_event(verdict, expected: Mapping[str, Any], sr: SpeechResultIn,
                    cfg: Mapping[str, Any]) -> list[dict]:
    """A whole_word_guessing event when scoring saw several different words tried (see
    `score_speech_response`), unless the speech pipeline already reported one. With no
    recogniser confidence for those words, the event takes the confidence of a "candidate"
    (error_signals.reliability_confidence), as the pipeline's own guessing events do."""
    if not verdict.guessed_words:
        return []
    if any(e.get("error_type") == ErrorType.WHOLE_WORD_GUESSING for e in sr.error_events):
        return []
    return [
        {
            "error_type": ErrorType.WHOLE_WORD_GUESSING.value,
            "expected": str(expected.get("answer", "")),
            "recognized": " ".join(verdict.guessed_words),
            "confidence": (
                verdict.guess_confidence
                if verdict.guess_confidence is not None
                else cfg["error_signals"]["reliability_confidence"]["candidate"]
            ),
        }
    ]


def _store_response(db: Session, loaded: _Loaded, served: ServedItem, body: ResponseIn) -> _Row:
    cfg = loaded.cfg
    run = next(r for r in loaded.runs if r.id == served.stage_run_id)
    given = [x for x in (body.chosen_option, body.speech_result, body.passage_result) if x]
    if len(given) > 1:
        raise InvalidResponse("Send at most one of chosen_option, speech_result, passage_result.")

    if served.response_type in ("speech", "passage") and not body.listened:
        raise NotASpeechItem(
            "Spoken answers are listened for by the server: POST /sessions/{id}/listen (the mic "
            "check: POST /sessions/{id}/mic-check)."
        )
    if served.target == PASSAGE:
        passage = db.get(Passage, served.item_id)
        response = _passage_response(served, body, run, passage)
        db.add(response)
        db.flush()
        return _Row(response, run, passage=passage)

    if served.target == QUESTION:
        question = db.get(ComprehensionQuestion, served.item_id)
        if body.speech_result or body.passage_result:
            raise InvalidResponse("A question takes chosen_option.")
        verdict = score_tap_response(question.correct_option, body.chosen_option)
        result = make_item_result(
            verdict, item_id=question.id, stage_run_id=run.id, task_code=served.task_code,
            stage_no=5, level=None, response_time_ms=body.response_time_ms,
            attempt_no=body.attempt_no,
        )
        values = to_item_response_row(result)
        values.update(item_id=None, question_id=question.id)
        response = ItemResponse(**_sql_nulls(values))
        db.add(response)
        db.flush()
        return _Row(response, run, question=question)

    item = db.get(Item, served.item_id)
    expected = item.expected_json or {}
    asr_provenance = None
    extra_events: dict[str, Any] = {}
    if served.response_type == "speech":
        if body.chosen_option or body.passage_result:
            raise InvalidResponse("A spoken item takes speech_result.")
        sr = body.speech_result
        if sr is None:  # nothing heard: no response
            verdict = score_speech_response("", [], SpeechInput([], 0), cfg)
        else:
            speech = SpeechInput(list(sr.words), sr.speech_duration_ms, sr.noise_flag)
            verdict = score_speech_response(
                str(expected.get("answer", "")), expected.get("accepted_variants", []), speech, cfg
            )
            asr_provenance = {"asr_model": sr.asr_model, "pipeline_version": sr.pipeline_version}
            events = _error_events(sr.error_events) + _guessing_event(verdict, expected, sr, cfg)
            if events:
                extra_events["error_events"] = events
            if sr.error_detail:
                extra_events["error_detail"] = [dict(d) for d in sr.error_detail]
            if sr.self_corrected:
                extra_events["self_corrected"] = True
    else:
        if body.speech_result or body.passage_result:
            raise InvalidResponse("A tap or choice item takes chosen_option.")
        verdict = score_tap_response(str(expected.get("answer")), body.chosen_option)

    result = make_item_result(
        verdict, item_id=item.id, stage_run_id=run.id, task_code=item.task_code,
        stage_no=item.stage_no, level=item.level, response_time_ms=body.response_time_ms,
        attempt_no=body.attempt_no,
    )
    values = to_item_response_row(result, asr_provenance=asr_provenance)
    if asr_provenance and values["asr_json"] is None:
        values["asr_json"] = dict(asr_provenance)
    if extra_events:
        values["events_json"] = {**(values["events_json"] or {}), **extra_events}
    response = ItemResponse(**_sql_nulls(values))
    db.add(response)
    db.flush()
    return _Row(response, run, item=item)


def _sql_nulls(values: dict[str, Any]) -> dict[str, Any]:
    """Store a missing JSON value as SQL NULL, not JSON null (the asr_json CHECK needs it)."""
    return {k: null() if k.endswith("_json") and v is None else v for k, v in values.items()}


def _passage_response(
    served: ServedItem, body: ResponseIn, run: StageRun, passage: Passage
) -> ItemResponse:
    """A passage reading is always scored. Silence is treated the same however it arrives: no
    passage_result, or one with words_total=0 (the speech pipeline heard nothing). Either way
    none of the passage's words were read: words_correct and wpm are 0, every word of the
    passage counts as not read (see `_passage_reading`) and the reason is no_response."""
    pr = body.passage_result
    if body.chosen_option or body.speech_result:
        raise InvalidResponse("A passage reading takes passage_result.")
    events: dict[str, Any] = {}
    metrics: dict[str, Any] = {}
    if pr is None:
        # No speech model ran, so asr_json stays empty; `_passage_reading` reads it as 0 of the
        # passage's words.
        events["reason"] = ScoreReason.NO_RESPONSE.value
    else:
        if not 0 <= pr.words_correct <= pr.words_total:
            raise InvalidResponse("words_correct must be between 0 and words_total.")
        if pr.words_total == 0:  # the pipeline ran but heard nothing: same as no reading
            events["reason"] = ScoreReason.NO_RESPONSE.value
        if pr.error_events:
            events["error_events"] = _error_events(pr.error_events)
        if pr.error_detail:
            events["error_detail"] = [dict(d) for d in pr.error_detail]
        metrics = {
            "asr_model": pr.asr_model,
            "pipeline_version": pr.pipeline_version,
            "words_total": pr.words_total,
            "words_correct": pr.words_correct,
            "wpm": pr.wpm,
            "long_pauses": pr.long_pauses,
            "long_pause_total_ms": pr.long_pause_total_ms,
            "self_correction_count": pr.self_correction_count,
            "time_to_first_speech_ms": pr.time_to_first_speech_ms,
        }
    return ItemResponse(
        stage_run_id=run.id,
        passage_id=served.item_id,
        status=ResponseStatus.SCORED,
        correct=None,
        response_time_ms=body.response_time_ms,
        attempt_no=body.attempt_no,
        asr_json=metrics or null(),
        events_json=events or null(),
    )


# --- Finishing ---------------------------------------------------------------------------------


def _stored_decision(session: AssessmentSession) -> Decision | None:
    d = session.decision_json
    return None if d is None else Decision(**d)


def _age_months(birth: date, on: date) -> int:
    months = (on.year - birth.year) * 12 + (on.month - birth.month)
    return max(0, months - (1 if on.day < birth.day else 0))


def _evidence(loaded: _Loaded) -> AssessmentEvidence:
    cfg = loaded.cfg
    results = _results(loaded)
    events: list[ErrorEvent] = []
    targets: dict[int, str] = {}
    self_corrections = 0
    ladder = set(cfg["stage2"]["level_task"].values())
    for row in loaded.rows:
        if loaded.is_preamble(row):
            continue
        raw = row.events.get("error_events", [])
        if row.item is not None:
            targets[row.item.id] = str((row.item.expected_json or {}).get("answer", ""))
            if row.events.get("self_corrected") and row.item.task_code in ladder:
                self_corrections += 1
            # The exact answer: an event from a retried attempt or an earlier Stage 1 run is
            # never counted for the answer that replaced it.
            link = {
                "item_id": row.item.id,
                "stage_run_id": row.run.id,
                "attempt_no": row.response.attempt_no,
            }
            stage = row.item.stage_no
        elif row.question is not None:
            # Question ids are numbered apart from item ids, so a question's answer must never
            # go in item_targets: it would replace the target of a 1C item with the same id.
            # The profile builder only reads the targets of Stage 1 tap and choice items.
            continue
        else:
            link = {"passage_id": str(row.response.passage_id)}
            stage = row.run.stage_no
        for e in raw:
            events.append(
                ErrorEvent(
                    ErrorType(e["error_type"]), stage, e.get("expected"), e.get("recognized"),
                    e.get("confidence"), **link,
                )
            )
    durations = {
        run.stage_no: run.duration_ms
        for run in loaded.runs
        if run.outcome is not None and run.duration_ms is not None
    }
    return AssessmentEvidence(
        results=tuple(results),
        stage_results=_stage_results(loaded),
        stage_durations_ms=durations,
        passages=tuple(_passage_reading(row) for row in _passage_rows(loaded)),
        error_events=tuple(events),
        item_targets=targets,
        sight_word_self_corrections=self_corrections,
    )


def _pipeline_version(loaded: _Loaded) -> str:
    for row in loaded.rows:
        asr = row.response.asr_json or {}
        if asr.get("asr_model"):
            return f"{asr['asr_model']} / {asr['pipeline_version']}"
    return "none"


def _store_profiles(db: Session, loaded: _Loaded, decision: Decision) -> AssessmentProfiles:
    session, child, cfg = loaded.session, loaded.child, loaded.cfg
    finished = _now()
    skill_row = SkillProfileSnapshot(
        session_id=session.id, child_id=child.id, scores_json={}, confidence_json={}
    )
    error_row = ErrorProfileSnapshot(
        session_id=session.id, child_id=child.id, counts_json={}, evidence_level=EvidenceLevel.LOW
    )
    db.add_all([skill_row, error_row])
    db.flush()

    # Only an unplaced child gets here (finish_session), so this is the child's one and only
    # learner profile: no previous one to follow, and assessments_completed is 1 (ASM-10).
    learner_row = db.get(LearnerProfile, child.id, with_for_update=True)
    previous = None
    profiles = build_profiles(
        decision,
        _evidence(loaded),
        ChildInfo(str(child.id), child.grade, _age_months(child.birth_date, finished.date())),
        SessionInfo(
            session_id=str(session.id),
            finished_at=finished,
            pipeline_version=_pipeline_version(loaded),
            skill_profile_snapshot_id=str(skill_row.id),
            error_profile_snapshot_id=str(error_row.id),
        ),
        cfg,
        previous,
    )
    skill = profiles.skill_profile.model_dump(mode="json")
    error = profiles.error_profile.model_dump(mode="json")
    skill_row.scores_json = skill["skills"]
    skill_row.confidence_json = {
        name: (value or {}).get("confidence") for name, value in skill["skills"].items()
    }
    skill_row.snapshot_json = skill
    error_row.counts_json = error["counts_json"]
    error_row.evidence_level = EvidenceLevel(error["evidence_level"])
    error_row.snapshot_json = error

    if profiles.learner_profile_updated:
        lp = profiles.learner_profile
        if learner_row is None:
            learner_row = LearnerProfile(child_id=child.id)
            db.add(learner_row)
        learner_row.reading_profile = lp.reading_profile
        learner_row.decoding_level = lp.decoding_level
        learner_row.passage_level = lp.passage_level
        learner_row.last_session_id = session.id
        learner_row.profile_json = lp.model_dump(mode="json")

    session.status = FINISHED
    session.ended_at = finished
    session.final_reading_profile = decision.reading_profile
    session.comprehension_status = decision.comprehension_status
    session.decoding_level = decision.decoding_level
    session.passage_level = decision.passage_level
    session.decision_json = {
        k: (v.value if hasattr(v, "value") else v) for k, v in asdict(decision).items()
    }
    db.flush()
    return profiles


def finish_session(db: Session, session_id: int) -> SessionResult:
    """Store the profiles when the state machine has decided; otherwise stop the session early
    without a decision (no profiles, the learner profile is left as it was).

    Finishing always closes the session, even when it cannot go on: the content bank has run
    out of the items the state machine asks for, or the rules version changed since it started
    (the state machine is then not asked anything under rules the session did not run on).
    """
    loaded = _load(db, session_id, lock=True, same_config=False)
    if loaded.session.status != IN_PROGRESS:
        raise SessionFinished("This assessment session has already finished.")
    decision = None
    # The learner profile is written once (ASM-10). A session started before that rule, for a
    # child another assessment has since placed, is closed without touching the profile.
    already_placed = placed_profile(db, loaded.session.child_id, lock=True) is not None
    if not already_placed and loaded.session.config_version == loaded.cfg["config_version"]:
        try:
            step = _advance(db, loaded)
        except ContentExhausted:
            step = None
        if step is not None and step.kind == "finished":
            decision = step.decision
    if decision is not None:
        _store_profiles(db, loaded, decision)
    else:
        _stop_early(db, loaded)
    return get_result(db, session_id)


def _stop_early(db: Session, loaded: _Loaded) -> None:
    ended = _now()
    for run in loaded.runs:
        if run.outcome is None and run.ended_at is None:
            run.ended_at = ended
    loaded.session.status = STOPPED_EARLY
    loaded.session.ended_at = ended
    db.flush()


def get_result(db: Session, session_id: int) -> SessionResult:
    session = db.get(AssessmentSession, session_id)
    if session is None:
        raise SessionNotFound(f"No assessment session {session_id}.")
    if session.status == IN_PROGRESS:
        raise SessionNotFinished("This assessment session has not finished yet.")
    skill = db.scalars(
        select(SkillProfileSnapshot).where(SkillProfileSnapshot.session_id == session.id)
    ).first()
    error = db.scalars(
        select(ErrorProfileSnapshot).where(ErrorProfileSnapshot.session_id == session.id)
    ).first()
    learner = db.get(LearnerProfile, session.child_id)
    return SessionResult(
        session=session,
        decision=session.decision_json,
        skill_profile=skill.snapshot_json if skill else None,
        error_profile=error.snapshot_json if error else None,
        learner_profile=learner.profile_json if learner else None,
        learner_profile_updated=learner is not None and learner.last_session_id == session.id,
    )
