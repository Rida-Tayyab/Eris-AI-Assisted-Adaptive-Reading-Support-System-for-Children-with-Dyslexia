"""A child's past reading sessions (RS-3), read from what is already stored. Changes nothing.

Words read as written are counted the way the speech pipeline counts them (eris/pipeline.py):
a word that was not heard as written is stored with one of NOT_AS_WRITTEN. Sound-level entries
(phonological_*) can also sit on a word that was heard as written, so they are not counted.

This is deliberately not the engine's bar for choosing a support (min_reliability): that bar
leaves out "low" and "candidate" entries, which is how most words not read as written are
stored, so they would be counted as read.

No reading speed: how long each sentence took is not stored.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from eris.pipeline import split_reference
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import ReadingSessionStatus
from app.db.models import Child, InterventionHistoryEntry, ReadingSegment, ReadingSession
from app.interventions.sessions import ChildNotFound
from app.reading.passages import full_passage_text, load_passage, segment_id, split_sentences

NOT_AS_WRITTEN = frozenset(
    {"omission", "word_substitution", "visual_reversal", "whole_word_guessing"}
)


@dataclass(frozen=True)
class PastSession:
    reading_session_id: int
    status: str
    started_at: datetime
    ended_at: datetime | None
    passage_title: str | None  # None: no passage stored, or no longer in the library
    sentences_read: int
    sentences_total: int
    words_read: int  # in the sentences read; 0 when the words cannot be counted
    words_as_written: int
    interventions_shown: int


def _passage(passage_id: str | None) -> tuple[str | None, dict[str, int]]:
    """The passage's title, and how many words each sentence (by segment_id) has."""
    if passage_id is None:
        return None, {}
    try:
        passage = load_passage(passage_id)
    except LookupError:
        return None, {}
    sentences = split_sentences(full_passage_text(passage))
    return passage["title"], {
        segment_id(passage_id, number): len(split_reference(text))
        for number, text in enumerate(sentences, start=1)
    }


def count_words(word_count: int, errors: list[dict[str, Any]]) -> tuple[int, int]:
    """(words read, words read as written) for one stored sentence."""
    # The word recogniser did not run for this sentence, so which words were read is unknown.
    if any(error.get("word_status") == "unknown" for error in errors):
        return 0, 0
    missed = {
        error.get("word_index") for error in errors
        if error.get("type") in NOT_AS_WRITTEN
        and isinstance(error.get("word_index"), int)
        and 0 <= error["word_index"] < word_count
    }
    return word_count, word_count - len(missed)


def past_sessions(db: Session, child_id: int) -> list[PastSession]:
    """Newest first. A session still open is listed once at least one sentence has been read."""
    if db.get(Child, child_id) is None:
        raise ChildNotFound(child_id)
    rows = db.scalars(
        select(ReadingSession).where(ReadingSession.child_id == child_id)
        .order_by(ReadingSession.started_at.desc(), ReadingSession.id.desc())
    ).all()
    segments: dict[int, list[tuple[str, list[dict[str, Any]]]]] = {}
    for session_id, name, errors in db.execute(
        select(ReadingSegment.reading_session_id, ReadingSegment.segment_id,
               ReadingSegment.candidate_errors_json)
        .join(ReadingSession, ReadingSession.id == ReadingSegment.reading_session_id)
        .where(ReadingSession.child_id == child_id)
    ):
        segments.setdefault(session_id, []).append((name, errors))
    shown = dict(db.execute(
        select(InterventionHistoryEntry.reading_session_id, func.count())
        .where(InterventionHistoryEntry.child_id == child_id)
        .group_by(InterventionHistoryEntry.reading_session_id)
    ).all())

    history = []
    for row in rows:
        stored = segments.get(row.id, [])
        if row.status is not ReadingSessionStatus.CLOSED and not stored:
            continue
        title, word_counts = _passage(row.passage_id)
        counted = [count_words(word_counts[name], errors)
                   for name, errors in stored if name in word_counts]
        history.append(PastSession(
            reading_session_id=row.id,
            status=row.status.value,
            started_at=row.started_at,
            ended_at=row.ended_at,
            passage_title=title,
            sentences_read=len(stored),
            sentences_total=len(word_counts),
            words_read=sum(read for read, _ in counted),
            words_as_written=sum(right for _, right in counted),
            interventions_shown=shown.get(row.id, 0),
        ))
    return history
