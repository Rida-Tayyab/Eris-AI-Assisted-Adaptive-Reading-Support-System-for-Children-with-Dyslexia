"""Worker answer -> what the assessment stores (ASM-8). Pure functions: no database, no network.

The speech worker (app/speech/worker.py, run in the model environment) answers /listen-item
and /listen-passage with eris_assessment's TaskResult and its own measures. The backend has no
torch, so it never runs the models; it converts those answers into the request models that
POST /sessions/{id}/responses already validates and service.py already stores:

    1A               administer_blending     -> SpeechResultIn
    1B               administer_segmenting   -> SpeechResultIn (phones only, see below)
    1C               administer_letter_sound -> SpeechResultIn (phones only, see below)
    1D, 2A-2D        administer_sight_word   -> SpeechResultIn
    2E               administer_nonword      -> SpeechResultIn (phones only, see below)
    S3 (the passage) administer_connected_text, via /listen-passage -> PassageResultIn

The backend still judges every spoken answer itself (scoring.score_speech_response judges the
last non-filler word heard against the item's accepted answers), so `words` are the words heard,
in the order said, with their timings. Nemotron gives no per-word confidence, so `confidence` is
null, never invented. Sounds are never put through the word recogniser: nonwords (2E, it would
turn "zib" into a real word), a word's sounds said one at a time (1B) and a letter's sound (1C).
Pasketti judges them phone by phone, so a correct answer is stored as the item's own answer (the
nonword, the word whose sounds were said, the letters) and a wrong one as NONWORD_NOT_DECODED,
which no item accepts.

Error candidates: only the six error types reach `error_events` (phonological_omission is folded
into phonological_substitution, as the reading sessions do). word_substitution, insertion and any
other label go to `error_detail`: stored with the answer, never counted in the error profile.
Each event's confidence comes from the candidate's reliability label through config
error_signals.reliability_confidence.

pipeline_version names both models and the analysis: the worker's own version, the word model,
the phone model and this converter's ANALYSIS_VERSION.
"""
from collections.abc import Mapping, Sequence
from typing import Any

from eris.error_types import ERROR_TYPE_NORMALIZATION

from app.api.sessions import ErrorEventIn, PassageResultIn, SpeechResultIn, SpeechWordIn
from app.db.enums import ErrorType

ANALYSIS_VERSION = "assessment-converter/1"

# Task code -> the worker's engine_call (ASM-6 /listen-item). S3 goes to /listen-passage.
ENGINE_CALL_FOR_TASK: Mapping[str, str] = {
    "1A": "administer_blending",
    "1B": "administer_segmenting",
    "1C": "administer_letter_sound",
    "1D": "administer_sight_word",
    "2A": "administer_sight_word",
    "2B": "administer_sight_word",
    "2C": "administer_sight_word",
    "2D": "administer_sight_word",
    "2E": "administer_nonword",
}
PASSAGE_TASK = "S3"
# Judged by the phone model only (Pasketti): no word transcript, no word-level error candidates.
PHONE_TASKS = frozenset({"1B", "1C", "2E"})
SIX_ERROR_TYPES = frozenset(e.value for e in ErrorType)

# A wrong phone-judged answer (1B, 1C, 2E): Pasketti says the phones were not decoded, and there
# is no word transcript. Not a word any item accepts (it has a space and brackets).
NONWORD_NOT_DECODED = "(not decoded)"


class ConversionError(ValueError):
    """The worker's answer is missing something the stored answer needs."""


# --- shared pieces -------------------------------------------------------------------------------


def pipeline_version(answer: Mapping[str, Any]) -> str:
    """'<worker version>; word=<Nemotron id>; phone=<Pasketti id>; analysis=<this module>'."""
    models = answer.get("models") or {}
    worker = answer.get("pipeline_version")
    if not worker or not models.get("word") or not models.get("phone"):
        raise ConversionError("the worker answer must name its pipeline_version and both models")
    return f"{worker}; word={models['word']}; phone={models['phone']}; analysis={ANALYSIS_VERSION}"


def _model(answer: Mapping[str, Any], kind: str) -> str:
    name = (answer.get("models") or {}).get(kind)
    if not name:
        raise ConversionError(f"the worker answer does not name its {kind} model")
    return str(name)


def _heard(answer: Mapping[str, Any]) -> None:
    if answer.get("heard") is not True:
        raise ConversionError("nothing was heard: there is no answer to convert")


def error_events(candidates: Sequence[Mapping[str, Any]],
                 config: Mapping[str, Any]) -> tuple[list[ErrorEventIn], list[dict[str, Any]]]:
    """Pipeline candidate_errors -> (events of the six error types, everything else as detail)."""
    confidence_for = config["error_signals"]["reliability_confidence"]
    events, detail = [], []
    for c in candidates:
        raw = str(c.get("type", ""))
        kind = ERROR_TYPE_NORMALIZATION.get(raw, raw)
        reliability = c.get("reliability")
        if kind not in SIX_ERROR_TYPES or reliability not in confidence_for:
            detail.append(dict(c))
            continue
        expected = c.get("expected") if c.get("expected") is not None else c.get("word")
        recognized = c.get("observed") if c.get("observed") is not None else c.get("heard")
        events.append(ErrorEventIn(
            error_type=kind,
            expected=None if expected is None else str(expected),
            recognized=None if recognized is None else str(recognized),
            confidence=confidence_for[reliability],
        ))
    return events, detail


def _word(w: Mapping[str, Any]) -> SpeechWordIn:
    return SpeechWordIn(word=str(w["word"]), start=w.get("start"), end=w.get("end"),
                        confidence=w.get("confidence"))


def _ordered(words: Sequence[Mapping[str, Any]]) -> list[SpeechWordIn]:
    """Words in the order said (untimed words keep their place at the end)."""
    timed = [w for w in words if w.get("start") is not None]
    untimed = [w for w in words if w.get("start") is None]
    return [_word(w) for w in sorted(timed, key=lambda w: w["start"]) + untimed if w.get("word")]


# --- spoken items --------------------------------------------------------------------------------


def _blending_words(evidence: Mapping[str, Any]) -> list[SpeechWordIn]:
    words = evidence.get("words")
    if words:
        return _ordered(words)
    heard = str(evidence.get("heard") or "")  # no timings sent: the text alone
    return [SpeechWordIn(word=w) for w in heard.split()]


def _sight_words(evidence: Mapping[str, Any]) -> list[SpeechWordIn]:
    words = evidence.get("asr_words")
    if words:
        return _ordered(words)
    # Older answers: rebuild what was said from the aligned words and the extra words.
    said = [{"word": e["heard"], "start": e.get("start"), "end": e.get("end"),
             "confidence": e.get("asr_confidence")}
            for e in evidence.get("word_events") or [] if e.get("heard")]
    said += [{"word": x["heard"], "start": x.get("start"), "end": x.get("end")}
             for x in evidence.get("extra_words") or [] if x.get("heard")]
    return _ordered(said)


def _phone_words(task_result: Mapping[str, Any], target: str) -> list[SpeechWordIn]:
    phones = (task_result.get("evidence") or {}).get("phone_events") or []
    starts = [p["start"] for p in phones if p.get("start") is not None]
    ends = [p["end"] for p in phones if p.get("end") is not None]
    said = target if task_result.get("correct") is True else NONWORD_NOT_DECODED
    return [SpeechWordIn(word=said, start=min(starts) if starts else None,
                         end=max(ends) if ends else None)]


def speech_result(task_code: str, answer: Mapping[str, Any], target: str,
                  config: Mapping[str, Any]) -> SpeechResultIn:
    """A heard /listen-item answer for a spoken item (1A-1D, 2A-2E) -> SpeechResultIn."""
    _heard(answer)
    if task_code not in ENGINE_CALL_FOR_TASK:
        raise ConversionError(f"{task_code} is not a spoken item task")
    task_result = answer.get("task_result") or {}
    evidence = task_result.get("evidence") or {}
    signals = task_result.get("signals") or {}
    if task_code in PHONE_TASKS:
        words, model = _phone_words(task_result, target), _model(answer, "phone")
        events, detail = [], []  # the verdict comes from the phones; no word-level candidates
    else:
        words = _blending_words(evidence) if task_code == "1A" else _sight_words(evidence)
        model = str(evidence.get("asr_model") or _model(answer, "word"))
        events, detail = error_events(evidence.get("candidate_errors") or [], config)
    return SpeechResultIn(
        words=words,
        speech_duration_ms=float(answer.get("speech_ms") or 0),
        asr_model=model,
        pipeline_version=pipeline_version(answer),
        self_corrected=int(signals.get("self_corrections") or 0) > 0,
        error_events=events,
        error_detail=detail,
    )


# --- the passage ---------------------------------------------------------------------------------


def passage_result(answer: Mapping[str, Any], config: Mapping[str, Any]) -> PassageResultIn:
    """A heard /listen-passage answer -> PassageResultIn (Stage 3 and Stage 4 from one reading).
    words_total 0 (sound but no words) is kept: the backend scores it as no_response. Silence is
    not an error type, so that reading carries no error events."""
    _heard(answer)
    m = answer.get("passage_result") or {}
    if "words_total" not in m:
        raise ConversionError("the worker answer has no passage_result")
    nothing_read = m["words_total"] == 0
    events, detail = ([], []) if nothing_read else error_events(
        answer.get("candidate_errors") or [], config)
    return PassageResultIn(
        words_total=m["words_total"],
        words_correct=m["words_correct"],
        wpm=m["wpm"],
        long_pauses=m["long_pauses"],
        long_pause_total_ms=m.get("long_pause_total_ms", 0),
        self_correction_count=m.get("self_correction_count", 0),
        time_to_first_speech_ms=m.get("time_to_first_speech_ms"),
        asr_model=str(m.get("asr_model") or _model(answer, "word")),
        pipeline_version=pipeline_version(answer),
        error_events=events,
        error_detail=detail,
    )
