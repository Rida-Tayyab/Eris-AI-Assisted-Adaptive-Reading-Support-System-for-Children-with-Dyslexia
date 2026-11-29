"""Assessment service (D2-4): connects the database, the content bank, the stage state machine
(D2-2) and the profile builder (D2-3).

No decisions are taken here. On every call the session state is rebuilt from the stored rows
(stage_runs, item_responses), `next_action` says what happens next, and this module only does
what it says: record a stage outcome, open a stage run, pick the requested items from the content
bank, or, at the end, store the profiles that `build_profiles` returns. A restart never loses a
session, because nothing lives in memory between calls.

Stage 1 starts with the preamble from config (stage1.preamble: mic check, then the practice
item). Those answers are stored but never enter a score. An unscorable answer is offered again
while `should_retry` allows it, before the state machine is asked for anything new.

Only word-level results and metrics are stored, never audio.
"""
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import null, select
from sqlalchemy.orm import Session

from app.assessment.profile_builder import (
    AssessmentEvidence,
    ChildInfo,
    ErrorEvent,
    PassageReading,
    SessionInfo,
    build_profiles,
)
from app.assessment.profile_models import AssessmentProfiles
from app.assessment.profile_models import LearnerProfile as LearnerProfileModel
from app.assessment.scoring import (
    ItemPool,
    ItemResult,
    SpeechInput,
    SpeechWord,
    UnscorableReason,
    Verdict,
    make_item_result,
    score_speech_response,
    score_tap_response,
    should_retry,
    to_item_response_row,
)
from app.assessment.state_machine import (
    STAGES,
    AssessmentState,
    Decision,
    ExtraReason,
    Finish,
    PassageMetrics,
    RepeatMicCheck,
    ServeExtraItems,
    ServeItems,
    StageComplete,
    StageResult,
    next_action,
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

# Content-bank pool (D1-4 seed, items.pool) each kind of request is drawn from.
# Stage 1: planned items come from "core", check-again extras from "reserve".
# Stage 2: ladder words from "ladder", nonwords from "nonword", replacements and extras "spare".
_STAGE1_POOLS = {"core": "core", "extra": "reserve"}
_STAGE2_POOLS = {"ladder": "ladder", "nonword": "nonword", "extra": "spare"}

ITEM, PASSAGE, QUESTION = "item", "passage", "question"

# Prompt fields a client may show. Anything else in prompt_json (for example 1C's `grapheme`,
# which is the answer) is never sent. Spoken cues go under prompt["audio"]: they are played,
# never displayed (a 1C sound cue can be spelled like its answer, e.g. "t").
PROMPT_FIELDS = ("instruction", "word", "nonword", "say_like", "sounds", "picture")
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


class ItemNotFound(AssessmentError):
    """No item (or passage) with this id exists (audio upload)."""

    code = "item_not_found"


class SessionInProgress(AssessmentError):
    """The child already has an assessment in progress (detail.session_id)."""

    code = "session_in_progress"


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
    # Set when the audio check (D3-1) found the clip unusable before any speech model ran.
    unscorable_reason: UnscorableReason | None = None
    # Derived audio facts (levels, timing) stored in events_json["audio"]; never the audio.
    audio: Mapping[str, Any] | None = None
    # ASR details (free transcript, expected-word fit, model version) added to asr_json.
    asr_details: Mapping[str, Any] | None = None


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
    unscorable_reason: str | None = None
    error_events: Sequence[Mapping[str, Any]] = ()
    audio: Mapping[str, Any] | None = None
    asr_details: Mapping[str, Any] | None = None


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
    # How it was served (stored with the answer so the state can be rebuilt).
    pool: ItemPool = ItemPool.CORE
    extra_for_stage: int | None = None
    is_replacement: bool = False
    stage_run_id: int = 0


@dataclass(frozen=True)
class Progress:
    stage: int
    item_number: int
    items_in_stage: int


@dataclass(frozen=True)
class Step:
    kind: str  # mic_check, practice, item, stage_transition, repeat_mic_check, finished
    item: ServedItem | None = None
    progress: Progress | None = None
    decision: Decision | None = None


@dataclass(frozen=True)
class Submitted:
    response_id: int
    status: ResponseStatus
    retry_needed: bool
    duplicate: bool
    unscorable_reason: str | None = None


@dataclass(frozen=True)
class AudioTarget:
    """What an audio upload answers (D3-1). `stored` is set when this answer was already stored:
    the upload is then answered from it, without processing the audio."""

    kind: str  # word or passage
    stored: Submitted | None = None
    served: ServedItem | None = None
    reference_text: str = ""
    consent_audio: bool = False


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
    reason = ev.get("unscorable_reason")
    return ItemResult(
        item_id=item_id,
        stage_run_id=row.run.id,
        task_code=task,
        stage_no=stage,
        level=level,
        status=ResponseStatus(r.status),
        correct=r.correct,
        response_time_ms=r.response_time_ms,
        attempt_no=r.attempt_no,
        unscorable_reason=UnscorableReason(reason) if reason else None,
        chosen_option=ev.get("chosen_option"),
        said_word=asr.get("said_word"),
        asr_confidence=asr.get("asr_confidence"),
        pool=ItemPool(ev.get("pool", ItemPool.CORE)),
    )


def _passage_reading(row: _Row) -> PassageReading:
    r, ev, m = row.response, row.events, row.response.asr_json or {}
    status = ResponseStatus(r.status)
    return PassageReading(
        metrics=PassageMetrics(
            words_total=m.get("words_total", 0),
            words_correct=m.get("words_correct", 0),
            wpm=m.get("wpm", 0),
            long_pauses=m.get("long_pauses", 0),
            status=status,
            extra_for_stage=ev.get("extra_for_stage"),
            is_replacement=ev.get("is_replacement", False),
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
            s.get("extra_items_used", False),
        )
    return out


def _state(loaded: _Loaded) -> AssessmentState:
    return AssessmentState(
        grade=loaded.child.grade,
        results=tuple(_results(loaded)),
        passages=tuple(_passage_reading(row).metrics for row in _passage_rows(loaded)),
        stage_results=_stage_results(loaded),
        stage1_repeats=max(0, len(loaded.runs_of(1)) - 1),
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
        "extra_items_used": action.extra_items_used,
        "detail": dict(action.detail),
    }
    # A stage with no answers of its own (Stage 4 is computed from the Stage 3 recording) has no
    # duration of its own.
    if loaded.rows_in(run):
        run.duration_ms = int((ended - run.started_at).total_seconds() * 1000)
    db.flush()


# --- Picking items from the content bank -------------------------------------------------------


def _stage_of(action: ServeItems | ServeExtraItems, cfg: Mapping[str, Any]) -> int:
    if isinstance(action, ServeExtraItems):
        return action.stage
    if action.task_code == cfg["stage3"]["task_code"]:
        return 3
    if action.task_code == cfg["stage5"]["task_code"]:
        return 5
    return 1 if action.task_code in cfg["stage1"]["task_order"] else 2


def _pool_for(action, stage: int, cfg: Mapping[str, Any]) -> str:
    extra = isinstance(action, ServeExtraItems)
    if stage == 1:
        return _STAGE1_POOLS["extra" if extra else "core"]
    if extra:
        return _STAGE2_POOLS["extra"]
    nonword = action.task_code == cfg["stage2"]["nonword_task"]
    return _STAGE2_POOLS["nonword" if nonword else "ladder"]


def _how_served(action) -> tuple[ItemPool, int | None, bool]:
    if isinstance(action, ServeItems):
        return ItemPool.CORE, None, False
    replacement = action.reason is ExtraReason.REPLACEMENT
    return (ItemPool.SPARE if replacement else ItemPool.EXTRA), action.stage, replacement


def _used(loaded: _Loaded, target: str, stage: int) -> set[int]:
    """Targets already answered. A repeated Stage 1 serves its items again, so only its current
    run counts there."""
    if stage == 1:
        run = loaded.open_run(1)
        rows = loaded.rows_in(run) if run else []
    else:
        rows = loaded.rows
    return {row.target[1] for row in rows if row.target[0] == target}


def _item_payload(item: Item) -> tuple[str, dict[str, Any], list[Any] | None]:
    p = item.prompt_json or {}
    prompt: dict[str, Any] = {k: p[k] for k in PROMPT_FIELDS if k in p}
    audio = {k: p[k] for k in AUDIO_FIELDS if k in p}
    if audio:
        prompt["audio"] = audio
    return p.get("response_type", "speech"), prompt, p.get("options")


def _serve_item(item: Item, stage: int, how, run: StageRun, attempt: int = 1) -> ServedItem:
    response_type, prompt, options = _item_payload(item)
    pool, extra_for, replacement = how
    return ServedItem(
        ITEM, item.id, item.task_code, stage, response_type, attempt, prompt, options,
        pool, extra_for, replacement, run.id,
    )


def _serve_passage(passage: Passage, how, run: StageRun, cfg) -> ServedItem:
    pool, extra_for, replacement = how
    return ServedItem(
        PASSAGE, passage.id, cfg["stage3"]["task_code"], run.stage_no, "passage", 1,
        {"title": passage.title, "text": passage.text, "word_count": passage.word_count}, None,
        pool, extra_for, replacement, run.id,
    )


def _serve_question(question: ComprehensionQuestion, how, run: StageRun, cfg) -> ServedItem:
    pool, extra_for, replacement = how
    options = [{"id": o["id"], "text": o["text"]} for o in question.options_json]
    return ServedItem(
        QUESTION, question.id, cfg["stage5"]["task_code"], 5, "choice", 1,
        {"question": question.question, "type": question.type}, options,
        pool, extra_for, replacement, run.id,
    )


def _comprehension_passage(loaded: _Loaded) -> int | None:
    """The passage the questions are about: the first usable Stage 3 passage (as D2-3 reports
    in connected_text.passage_id)."""
    for row in _passage_rows(loaded):
        reading = _passage_reading(row)
        if reading.metrics.usable and reading.metrics.extra_for_stage in (None, 3):
            return row.response.passage_id
    return None


def _pick(db: Session, loaded: _Loaded, action) -> ServedItem:
    cfg = loaded.cfg
    stage = _stage_of(action, cfg)
    how = _how_served(action)
    if stage in (3, 4):
        used = _used(loaded, PASSAGE, stage)
        query = select(Passage).where(Passage.active.is_(True), Passage.level == action.level)
        if used:
            query = query.where(Passage.id.not_in(used))
        passage = db.scalars(query.order_by(Passage.seed_key)).first()
        if passage is None:
            raise ContentExhausted(
                f"The content bank has no unused passage at level {action.level}.",
                task_code=action.task_code,
            )
        return _serve_passage(passage, how, _open_run(db, loaded, stage), cfg)
    if stage == 5:
        passage_id = _comprehension_passage(loaded)
        used = _used(loaded, QUESTION, stage)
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
        return _serve_question(question, how, _open_run(db, loaded, 5), cfg)

    used = _used(loaded, ITEM, stage)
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
    return _serve_item(item, stage, how, _open_run(db, loaded, stage))


# --- The next step -----------------------------------------------------------------------------


def _planned(stage: int, cfg: Mapping[str, Any]) -> int:
    """Planned number of items in a stage, from config (extras come on top)."""
    if stage == 1:
        return sum(cfg["stage1"]["item_counts"].values())
    if stage == 2:
        c = cfg["stage2"]
        return len(c["levels"]) * c["words_per_level"] + c["nonword_items"]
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


def _preamble_kind(loaded: _Loaded, pool: str, run: StageRun) -> str:
    first = run.id == loaded.runs_of(1)[0].id
    return "repeat_mic_check" if pool == "mic_check" and not first else pool


def _preamble_step(db: Session, loaded: _Loaded) -> Step | None:
    """Mic check (and, in the first run, the practice item) before Stage 1 items."""
    run = loaded.open_run(1)
    if run is None:
        return None
    # The first run has the whole preamble; a repeated Stage 1 runs the mic check again.
    first = run.id == loaded.runs_of(1)[0].id
    steps = list(loaded.cfg["stage1"]["preamble"]) if first else ["mic_check"]
    done = {row.item.pool for row in loaded.rows_in(run) if loaded.is_preamble(row)}
    for pool in steps:
        if pool in done:
            continue
        item = db.scalars(
            select(Item).where(Item.active.is_(True), Item.pool == pool).order_by(Item.seed_key)
        ).first()
        if item is None:
            raise ContentExhausted(f"The content bank has no {pool} item.", pool=pool)
        served = _serve_item(item, 1, (ItemPool.CORE, None, False), run)
        return Step(_preamble_kind(loaded, pool, run), served, _progress(loaded, served, True))
    return None


def _retry_step(db: Session, loaded: _Loaded) -> Step | None:
    """Offer the last answer again while it was unscorable and a retry is allowed."""
    if not loaded.rows:
        return None
    last = loaded.rows[-1]
    if last.item is None or last.run.outcome is not None:
        return None
    result = _item_result(last, loaded.cfg)
    if result is None or not should_retry(result, loaded.cfg):
        return None
    how = (result.pool, None, False)
    served = _serve_item(last.item, last.item.stage_no, how, last.run, result.attempt_no + 1)
    if loaded.is_preamble(last):
        kind = _preamble_kind(loaded, last.item.pool, last.run)
        return Step(kind, served, _progress(loaded, served, True))
    return Step("item", served, _progress(loaded, served, False))


_CHECK_AGAIN = "check_again"


def _remember_check_again(db: Session, loaded: _Loaded, action: ServeExtraItems) -> None:
    """The state machine asks for a whole batch of check-again extras and decides again only
    after all of them. Asked one item at a time, it would decide after the first one, so the
    batch is kept on the open stage run until it has been served."""
    run = _open_run(db, loaded, action.stage)
    target = _state(loaded).extra_items_used(action.stage) + action.count
    batch = {"task_code": action.task_code, "level": action.level, "target": target}
    run.score_json = {**(run.score_json or {}), _CHECK_AGAIN: batch}
    db.flush()


def _check_again_step(db: Session, loaded: _Loaded) -> Step | None:
    """The rest of a check-again batch, served before the state machine is asked again."""
    state = _state(loaded)
    stage = state.current_stage
    run = loaded.open_run(stage) if stage is not None else None
    batch = (run.score_json or {}).get(_CHECK_AGAIN) if run is not None else None
    if not batch:
        return None
    left = batch["target"] - state.extra_items_used(stage)
    if left <= 0:
        return None
    action = ServeExtraItems(stage, batch["task_code"], left, batch["level"])
    return _step_for(loaded, _pick(db, loaded, action))


def _advance(db: Session, loaded: _Loaded) -> Step:
    """Work out the next step, storing the stage outcomes the state machine produces on the way."""
    if loaded.session.status != IN_PROGRESS:
        return Step("finished", decision=_stored_decision(loaded.session))
    for check in (_retry_step, _preamble_step, _check_again_step):
        step = check(db, loaded)
        if step is not None:
            return step
    for _ in range(len(STAGES) * 2 + 2):
        action = next_action(_state(loaded), loaded.cfg)
        match action:
            case StageComplete():
                _record_stage(db, loaded, action)
            case RepeatMicCheck():
                run = StageRun(session_id=loaded.session.id, stage_no=1, started_at=_now())
                db.add(run)
                db.flush()
                loaded.runs.append(run)
                return _preamble_step(db, loaded)
            case ServeExtraItems(reason=ExtraReason.BORDERLINE):
                _remember_check_again(db, loaded, action)
                return _step_for(loaded, _pick(db, loaded, action))
            case ServeItems() | ServeExtraItems():
                return _step_for(loaded, _pick(db, loaded, action))
            case Finish():
                return Step("finished", decision=action.decision)
    raise RuntimeError("the state machine did not settle")  # pragma: no cover


# --- Public operations -------------------------------------------------------------------------


def start_session(db: Session, child_id: int) -> tuple[AssessmentSession, Step]:
    """One assessment in progress per child: an abandoned one must be finished (it then stops
    early) before a new one starts, so an older session can never be finished after a newer
    one and overwrite its learner profile. The child row is locked for the check, so two
    simultaneous requests cannot both open one."""
    child = db.scalars(select(Child).where(Child.id == child_id).with_for_update()).first()
    if child is None:
        raise ChildNotFound(f"No child {child_id}.")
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
    result = _item_result(row, loaded.cfg)
    retry = result is not None and should_retry(result, loaded.cfg)
    return Submitted(
        row.response.id, ResponseStatus(row.response.status), retry, duplicate,
        row.events.get("unscorable_reason"),
    )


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


_AUDIO_KINDS = {"speech": "word", "passage": "passage"}


def audio_target(
    db: Session, session_id: int, item_id: int, attempt_no: int, kind: str
) -> AudioTarget:
    """Check an audio upload before its audio is processed (D3-1): the same rules as
    submit_response (stored answer, finished session, served item), plus that the served item
    takes a recording of this kind. 404 when the item does not exist at all."""
    loaded = _load(db, session_id, lock=True)
    probe = ResponseIn(item_id=item_id, attempt_no=attempt_no)
    consent = bool(loaded.child is not None and loaded.child.consent_audio)
    if loaded.session.status != IN_PROGRESS:
        row = _find_any_duplicate(loaded, probe)
        if row is not None:
            return AudioTarget(kind, stored=_as_submitted(row, loaded, duplicate=True))
        raise SessionFinished("This assessment session has already finished.")

    served = _advance(db, loaded).item
    if served is not None and (item_id, attempt_no) == (served.item_id, served.attempt_no):
        wanted = _AUDIO_KINDS.get(served.response_type)
        if wanted is None:
            raise InvalidResponse("This item is answered by a tap, not a recording.")
        if wanted != kind:
            raise InvalidResponse(f"This item takes a {wanted} recording, not a {kind} one.")
        if served.target == PASSAGE:
            text = db.get(Passage, served.item_id).text
        else:
            text = str((db.get(Item, served.item_id).expected_json or {}).get("answer", ""))
        return AudioTarget(kind, served=served, reference_text=text, consent_audio=consent)
    dup = _find_any_duplicate(loaded, probe)
    if dup is not None:
        return AudioTarget(kind, stored=_as_submitted(dup, loaded, duplicate=True))
    if db.get(Passage if kind == "passage" else Item, item_id) is None:
        raise ItemNotFound(f"No item {item_id}.", item_id=item_id)
    if served is None:
        raise SessionFinished("This assessment has no more items; call finish.")
    raise ItemNotServed(
        "This response is not for the item that was served.",
        served_item_id=served.item_id,
        served_attempt_no=served.attempt_no,
    )


def ensure_open(db: Session, session_id: int) -> None:
    """404 for an unknown session, 409 for a finished one (mic check)."""
    session = db.get(AssessmentSession, session_id)
    if session is None:
        raise SessionNotFound(f"No assessment session {session_id}.")
    if session.status != IN_PROGRESS:
        raise SessionFinished("This assessment session has already finished.")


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


def _store_response(db: Session, loaded: _Loaded, served: ServedItem, body: ResponseIn) -> _Row:
    cfg = loaded.cfg
    run = next(r for r in loaded.runs if r.id == served.stage_run_id)
    given = [x for x in (body.chosen_option, body.speech_result, body.passage_result) if x]
    if len(given) > 1:
        raise InvalidResponse("Send at most one of chosen_option, speech_result, passage_result.")

    if served.target == PASSAGE:
        response = _passage_response(served, body, run)
        db.add(response)
        db.flush()
        return _Row(response, run, passage=db.get(Passage, served.item_id))

    if served.target == QUESTION:
        question = db.get(ComprehensionQuestion, served.item_id)
        if body.speech_result or body.passage_result:
            raise InvalidResponse("A question takes chosen_option.")
        verdict = score_tap_response(question.correct_option, body.chosen_option)
        result = make_item_result(
            verdict, item_id=question.id, stage_run_id=run.id, task_code=served.task_code,
            stage_no=5, level=None, response_time_ms=body.response_time_ms,
            attempt_no=body.attempt_no, pool=served.pool,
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
        if sr is None:
            verdict = Verdict(status=ResponseStatus.SKIPPED)
        elif sr.unscorable_reason is not None:
            verdict = Verdict(
                status=ResponseStatus.UNSCORABLE,
                unscorable_reason=UnscorableReason(sr.unscorable_reason),
            )
            asr_provenance = {"asr_model": sr.asr_model, "pipeline_version": sr.pipeline_version}
        else:
            speech = SpeechInput(list(sr.words), sr.speech_duration_ms, sr.noise_flag)
            verdict = score_speech_response(
                str(expected.get("answer", "")), expected.get("accepted_variants", []), speech, cfg
            )
            asr_provenance = {"asr_model": sr.asr_model, "pipeline_version": sr.pipeline_version}
            if sr.error_events:
                extra_events["error_events"] = _error_events(sr.error_events)
            if sr.self_corrected:
                extra_events["self_corrected"] = True
        if sr is not None and sr.audio:
            extra_events["audio"] = dict(sr.audio)
    else:
        if body.speech_result or body.passage_result:
            raise InvalidResponse("A tap or choice item takes chosen_option.")
        verdict = score_tap_response(str(expected.get("answer")), body.chosen_option)

    result = make_item_result(
        verdict, item_id=item.id, stage_run_id=run.id, task_code=item.task_code,
        stage_no=item.stage_no, level=item.level, response_time_ms=body.response_time_ms,
        attempt_no=body.attempt_no, pool=served.pool,
    )
    values = to_item_response_row(result, asr_provenance=asr_provenance)
    if asr_provenance and values["asr_json"] is None:
        values["asr_json"] = dict(asr_provenance)
    sr = body.speech_result
    if values["asr_json"] is not None and sr is not None and sr.asr_details:
        values["asr_json"] = {**sr.asr_details, **values["asr_json"]}
    if extra_events:
        values["events_json"] = {**(values["events_json"] or {}), **extra_events}
    response = ItemResponse(**_sql_nulls(values))
    db.add(response)
    db.flush()
    return _Row(response, run, item=item)


def _sql_nulls(values: dict[str, Any]) -> dict[str, Any]:
    """Store a missing JSON value as SQL NULL, not JSON null (the asr_json CHECK needs it)."""
    return {k: null() if k.endswith("_json") and v is None else v for k, v in values.items()}


def _passage_response(served: ServedItem, body: ResponseIn, run: StageRun) -> ItemResponse:
    pr = body.passage_result
    if body.chosen_option or body.speech_result:
        raise InvalidResponse("A passage reading takes passage_result.")
    events: dict[str, Any] = {"extra_for_stage": served.extra_for_stage}
    if served.is_replacement:
        events["is_replacement"] = True
    if pr is None:
        status, metrics = ResponseStatus.SKIPPED, {}
    else:
        if not 0 <= pr.words_correct <= pr.words_total:
            raise InvalidResponse("words_correct must be between 0 and words_total.")
        status = ResponseStatus.UNSCORABLE if pr.unscorable_reason else ResponseStatus.SCORED
        if pr.unscorable_reason:
            events["unscorable_reason"] = UnscorableReason(pr.unscorable_reason).value
        if pr.error_events:
            events["error_events"] = _error_events(pr.error_events)
        if pr.audio:
            events["audio"] = dict(pr.audio)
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
        if pr.asr_details:
            metrics = {**pr.asr_details, **metrics}
    return ItemResponse(
        stage_run_id=run.id,
        passage_id=served.item_id,
        status=status,
        correct=None,
        response_time_ms=body.response_time_ms,
        attempt_no=body.attempt_no,
        asr_json=metrics or null(),
        events_json=events,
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
            targets[row.question.id] = row.question.correct_option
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


# asr_model stored when the audio check stopped a clip before any model ran (app.api.audio).
_MODEL_NOT_RUN = "not_run"


def _pipeline_version(loaded: _Loaded) -> str:
    """The speech pipeline behind this session's results, for the skill snapshot: from the
    first answer a model actually heard."""
    for row in loaded.rows:
        asr = row.response.asr_json or {}
        if asr.get("asr_model") and asr["asr_model"] != _MODEL_NOT_RUN:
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

    learner_row = db.get(LearnerProfile, child.id, with_for_update=True)
    previous = (
        LearnerProfileModel.model_validate(learner_row.profile_json)
        if learner_row is not None and learner_row.profile_json
        else None
    )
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
    if loaded.session.config_version == loaded.cfg["config_version"]:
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
