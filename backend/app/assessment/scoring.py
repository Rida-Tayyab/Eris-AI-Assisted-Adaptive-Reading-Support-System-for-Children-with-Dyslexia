"""Item scoring and the response-status model (D2-1).

Pure logic: no database, no speech model, no network. The speech result arrives as a plain
`SpeechInput`, so everything here can be tested with scripted data.

Every child response becomes exactly one of `scored`, `unscorable` or `skipped`. A correct or
incorrect verdict exists only for `scored`. An unscorable or skipped response is never counted as
wrong, and never enters a score or `n_scorable`. Thresholds are read from the config passed in
(assessment_config.json); none are defined here.
"""
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

# Pure enum module (no SQLAlchemy import); reused so the stored values and these stay identical.
from app.db.enums import ResponseStatus

__all__ = [
    "ItemPool",
    "ItemResult",
    "ResponseStatus",
    "SpeechInput",
    "SpeechWord",
    "Summary",
    "UnscorableReason",
    "Verdict",
    "counted_results",
    "make_item_result",
    "score_speech_response",
    "score_tap_response",
    "should_retry",
    "skill_for_task",
    "summarize",
    "summarize_by_skill",
    "summarize_by_task",
    "to_item_response_row",
]


class ItemPool(StrEnum):
    """Why an item was served. The stage state machine counts its limits with this."""

    CORE = "core"  # the planned items for the task
    SPARE = "spare"  # replaces an item that could not be scored
    EXTRA = "extra"  # extra evidence for a score inside the check-again zone


class UnscorableReason(StrEnum):
    NO_SPEECH = "no_speech"
    TOO_SHORT = "too_short"
    LOW_CONFIDENCE = "low_confidence"
    NOISY_AUDIO = "noisy_audio"
    TOO_MANY_WORDS = "too_many_words"


# Task code -> skill for the tasks outside Stage 1; Stage 1 names come from config
# (stage1.task_skill). Sight-word levels 2A-2D share one skill; S3/S5 are stage-level codes.
LATER_STAGE_TASK_SKILLS: Mapping[str, str] = {
    "2A": "sight_word",
    "2B": "sight_word",
    "2C": "sight_word",
    "2D": "sight_word",
    "2E": "nonword",
    "S3": "connected_text",
    "S5": "comprehension",
}

# Keys every stored asr_json must carry (mirrors the item_responses CHECK constraint).
_ASR_PROVENANCE_KEYS = ("asr_model", "pipeline_version")


# --- Types -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SpeechWord:
    word: str
    start: float
    end: float
    confidence: float


@dataclass(frozen=True)
class SpeechInput:
    """Stand-in for the ASR result: recognised words plus audio-level facts."""

    words: Sequence[SpeechWord]
    speech_duration_ms: float
    noise_flag: bool = False


@dataclass(frozen=True)
class Verdict:
    """Outcome of scoring one response, before item context (ids, timing) is attached."""

    status: ResponseStatus
    correct: bool | None = None
    unscorable_reason: UnscorableReason | None = None
    chosen_option: str | None = None
    said_word: str | None = None
    asr_confidence: float | None = None


@dataclass(frozen=True)
class ItemResult:
    """One response to one item (one attempt)."""

    item_id: int
    stage_run_id: int
    task_code: str
    stage_no: int
    level: int | None
    status: ResponseStatus
    correct: bool | None
    response_time_ms: int | None
    attempt_no: int = 1
    unscorable_reason: UnscorableReason | None = None
    chosen_option: str | None = None
    said_word: str | None = None
    asr_confidence: float | None = None
    pool: ItemPool = ItemPool.CORE

    def __post_init__(self) -> None:
        if self.status == ResponseStatus.SCORED:
            if self.correct is None:
                raise ValueError("a scored result needs a correct value (True or False)")
        elif self.correct is not None:
            raise ValueError(f"correct must be None unless the status is scored ({self.status})")
        if self.status == ResponseStatus.UNSCORABLE:
            if self.unscorable_reason is None:
                raise ValueError("an unscorable result needs an unscorable reason")
        elif self.unscorable_reason is not None:
            raise ValueError("an unscorable reason is only allowed when the status is unscorable")


@dataclass(frozen=True)
class Summary:
    n_scorable: int = 0
    n_correct: int = 0
    n_unscorable: int = 0
    n_skipped: int = 0
    # correct / scorable; None (never 0) when nothing was scorable.
    score: float | None = None
    # Mean over scored responses that have a time; None when there are none.
    mean_response_time_ms: float | None = None


# --- Scoring -----------------------------------------------------------------------------------


def normalise_word(text: str) -> str:
    """Lower case, trim, drop punctuation, collapse inner whitespace."""
    cleaned = re.sub(r"[^\w\s]|_", "", text.lower())
    return " ".join(cleaned.split())


def score_tap_response(expected: str, chosen: str | None) -> Verdict:
    """Tap and multiple-choice items (1B, 1C, 1E, Stage 5). A missing choice is skipped."""
    if chosen is None or chosen == "":
        return Verdict(status=ResponseStatus.SKIPPED)
    return Verdict(
        status=ResponseStatus.SCORED, correct=chosen == expected, chosen_option=chosen
    )


def score_speech_response(
    expected_word: str,
    accepted_variants: Iterable[str],
    speech_input: SpeechInput,
    config: Mapping[str, Any],
) -> Verdict:
    """Speech items (1A, 1D, 2A-2E).

    Only the last non-filler word is judged, so a self-correction ("sin ... sun") counts and a
    right word followed by a different one ("sun ... sin") does not. Filler words come from
    asr.filler_words, unless the word is itself an accepted answer. The confidence used is that
    of the judged word.

    Checks run in this order: no speech / too short, more non-filler words than
    asr.max_transcript_words, low confidence, noise. Each gives an unscorable result.
    """
    asr_cfg = config["asr"]
    accepted = {normalise_word(expected_word), *(normalise_word(v) for v in accepted_variants)}
    fillers = {normalise_word(f) for f in asr_cfg["filler_words"]} - accepted
    heard = [(normalise_word(w.word), w.confidence) for w in speech_input.words]
    words = [(text, conf) for text, conf in heard if text and text not in fillers]
    said_word, confidence = words[-1] if words else (None, None)

    def unscorable(reason: UnscorableReason) -> Verdict:
        return Verdict(
            status=ResponseStatus.UNSCORABLE,
            unscorable_reason=reason,
            asr_confidence=confidence,
        )

    if not words or speech_input.speech_duration_ms <= 0:
        return unscorable(UnscorableReason.NO_SPEECH)
    if speech_input.speech_duration_ms < asr_cfg["min_audio_ms"]:
        return unscorable(UnscorableReason.TOO_SHORT)
    if len(words) > asr_cfg["max_transcript_words"]:
        return unscorable(UnscorableReason.TOO_MANY_WORDS)
    if confidence < asr_cfg["min_confidence"]:
        return unscorable(UnscorableReason.LOW_CONFIDENCE)
    if speech_input.noise_flag:
        return unscorable(UnscorableReason.NOISY_AUDIO)

    return Verdict(
        status=ResponseStatus.SCORED,
        correct=said_word in accepted,
        said_word=said_word,
        asr_confidence=confidence,
    )


def make_item_result(
    verdict: Verdict,
    *,
    item_id: int,
    stage_run_id: int,
    task_code: str,
    stage_no: int,
    level: int | None,
    response_time_ms: int | None,
    attempt_no: int = 1,
    pool: ItemPool = ItemPool.CORE,
) -> ItemResult:
    """Attach item context to a verdict."""
    return ItemResult(
        item_id=item_id,
        stage_run_id=stage_run_id,
        task_code=task_code,
        stage_no=stage_no,
        level=level,
        status=verdict.status,
        correct=verdict.correct,
        response_time_ms=response_time_ms,
        attempt_no=attempt_no,
        unscorable_reason=verdict.unscorable_reason,
        chosen_option=verdict.chosen_option,
        said_word=verdict.said_word,
        asr_confidence=verdict.asr_confidence,
        pool=pool,
    )


def should_retry(result: ItemResult, config: Mapping[str, Any]) -> bool:
    """An unscorable response is retried up to the configured limit; otherwise it stays excluded.

    stage1.max_retries_per_item counts retries, not attempts: 2 allows up to 3 attempts.
    """
    if result.status != ResponseStatus.UNSCORABLE:
        return False
    return result.attempt_no <= config["stage1"]["max_retries_per_item"]


def skill_for_task(task_code: str, config: Mapping[str, Any]) -> str:
    try:
        return {**LATER_STAGE_TASK_SKILLS, **config["stage1"]["task_skill"]}[task_code]
    except KeyError:
        raise ValueError(f"unknown task code: {task_code!r}") from None


# --- Summaries ---------------------------------------------------------------------------------


def counted_results(results: Iterable[ItemResult]) -> list[ItemResult]:
    """Keep only the result that counts for each item in a stage.

    A scored result beats an unscorable or skipped one; then the later stage run wins (higher
    stage_run_id); then the higher attempt number. So a repeated stage never counts an item
    twice, and never discards a scored answer for one that could not be scored. The other
    results stay in the stored record but do not enter any count or score.
    """

    def rank(r: ItemResult) -> tuple[bool, int, int]:
        return (r.status == ResponseStatus.SCORED, r.stage_run_id, r.attempt_no)

    best: dict[tuple[int, int], ItemResult] = {}
    for r in results:
        key = (r.stage_no, r.item_id)
        if key not in best or rank(r) > rank(best[key]):
            best[key] = r
    return list(best.values())


def summarize(results: Iterable[ItemResult]) -> Summary:
    counted = counted_results(results)
    scored = [r for r in counted if r.status == ResponseStatus.SCORED]
    n_correct = sum(1 for r in scored if r.correct)
    times = [r.response_time_ms for r in scored if r.response_time_ms is not None]
    return Summary(
        n_scorable=len(scored),
        n_correct=n_correct,
        n_unscorable=sum(1 for r in counted if r.status == ResponseStatus.UNSCORABLE),
        n_skipped=sum(1 for r in counted if r.status == ResponseStatus.SKIPPED),
        score=n_correct / len(scored) if scored else None,
        mean_response_time_ms=sum(times) / len(times) if times else None,
    )


def _summarize_grouped(
    results: Iterable[ItemResult], key: Callable[[ItemResult], str]
) -> dict[str, Summary]:
    groups: dict[str, list[ItemResult]] = defaultdict(list)
    # Dedupe attempts first, so grouping cannot split a retried item across groups.
    for r in counted_results(results):
        groups[key(r)].append(r)
    return {name: summarize(items) for name, items in groups.items()}


def summarize_by_task(results: Iterable[ItemResult]) -> dict[str, Summary]:
    return _summarize_grouped(results, lambda r: r.task_code)


def summarize_by_skill(
    results: Iterable[ItemResult], config: Mapping[str, Any]
) -> dict[str, Summary]:
    return _summarize_grouped(results, lambda r: skill_for_task(r.task_code, config))


# --- Storage mapping ---------------------------------------------------------------------------


def to_item_response_row(
    result: ItemResult, *, asr_provenance: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Map a result onto `item_responses` columns.

    The unscorable reason, the tapped option and a non-core pool go in `events_json`. Speech
    details go in `asr_json`, which the table requires to name the ASR model and pipeline
    version, so `asr_provenance` must carry both whenever there is speech data to store.
    """
    events: dict[str, Any] = {}
    if result.unscorable_reason is not None:
        events["unscorable_reason"] = str(result.unscorable_reason)
    if result.chosen_option is not None:
        events["chosen_option"] = result.chosen_option
    if result.pool != ItemPool.CORE:
        events["pool"] = str(result.pool)

    asr: dict[str, Any] | None = None
    if result.said_word is not None or result.asr_confidence is not None:
        provenance = dict(asr_provenance or {})
        missing = [k for k in _ASR_PROVENANCE_KEYS if not provenance.get(k)]
        if missing:
            raise ValueError(f"asr_provenance is missing {', '.join(missing)}")
        asr = {
            **provenance,
            "said_word": result.said_word,
            "asr_confidence": result.asr_confidence,
        }

    return {
        "stage_run_id": result.stage_run_id,
        "item_id": result.item_id,
        "status": result.status,
        "correct": result.correct,
        "response_time_ms": result.response_time_ms,
        "attempt_no": result.attempt_no,
        "asr_json": asr,
        "events_json": events or None,
    }
