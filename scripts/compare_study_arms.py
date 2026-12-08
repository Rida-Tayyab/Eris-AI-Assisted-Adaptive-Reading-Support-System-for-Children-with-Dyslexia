"""EVAL-3: the adaptive and fixed arms side by side, from the stored reading sessions.

    python scripts/compare_study_arms.py                   # print the report
    python scripts/compare_study_arms.py --out REPORT.md   # also save it

Reads the database in DATABASE_URL, in a read-only transaction. Only counts are printed: no
names, no ids.

What it reads: intervention_records (was the help followed by a recovery), reading_segments (what
was heard in each sentence, how long it took, and when help was shown) and reading_sessions. The
ticket also names reading_events, but that table holds word results from the assessment only:
reading sessions never write to it, so it has nothing to say about either arm over sessions.

A database from before study arms (no migration 0008) is read too: each session's arm is then the
policy it ran under, and no child counts as randomised. Before migration 0009 no reading time was
stored, so speed then has no data.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from eris.pipeline import split_reference  # noqa: E402
from eris_intervention.session_bridge import (  # noqa: E402
    DEFAULT_MIN_RELIABILITY,
    # The engine's own rules for "the same type was heard again", so the two cannot drift.
    _meets_reliability,
    _normalize_error_type,
)
from eris_intervention.types import POLICIES, POLICY_ADAPTIVE  # noqa: E402
from sqlalchemy import create_engine, inspect, select  # noqa: E402
from sqlalchemy.engine import Connection  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.models import (  # noqa: E402
    Child,
    InterventionHistoryEntry,
    ReadingSegment,
    ReadingSession,
)
from app.reading.passages import (  # noqa: E402
    full_passage_text,
    load_passage,
    segment_id,
    split_sentences,
)

RANDOM = "random"
NOT_RECORDED = "not recorded"
# A word not heard as written is stored with one of these.
# TODO: the same word-counting rule as the grown-ups' session history (RS-3,
# app/interventions/history.py: NOT_AS_WRITTEN, count_words). Import it once RS-3 is merged.
NOT_AS_WRITTEN = frozenset(
    {"omission", "word_substitution", "visual_reversal", "whole_word_guessing"}
)


# --- reading the database -----------------------------------------------------------------------


@dataclass(frozen=True)
class Segment:
    segment_id: str
    errors: list
    helped: tuple[str, ...]  # error types help was shown for after this sentence
    speech_ms: int | None  # first to last heard word
    recording_ms: int | None  # the whole recording, quiet included


@dataclass(frozen=True)
class Session:
    child_id: int
    arm: str  # the policy the session ran under
    source: str  # how the child's arm was chosen
    window: int  # recovery_window_segments the session ran with
    min_reliability: str
    passage_id: str | None
    segments: tuple[Segment, ...]  # in reading order
    records: tuple[tuple[str, float | None], ...]  # (outcome, reward)


def _has_column(conn: Connection, table: str, column: str) -> bool:
    return column in {c["name"] for c in inspect(conn).get_columns(table)}


def has_study_arms(conn: Connection) -> bool:
    return _has_column(conn, "children", "study_arm_source")


def load_sessions(conn: Connection) -> list[Session]:
    """Every reading session, each child's in the order they happened. The columns added by
    migrations 0008 and 0009 are asked for only when the database has them."""
    sources: dict[int, str] = {}
    if has_study_arms(conn):
        sources = {
            child: source.value
            for child, source in conn.execute(select(Child.id, Child.study_arm_source))
            if source is not None
        }

    columns = [ReadingSegment.reading_session_id, ReadingSegment.segment_id,
               ReadingSegment.candidate_errors_json, ReadingSegment.interventions_json]
    if _has_column(conn, "reading_segments", "speech_ms"):
        columns += [ReadingSegment.speech_ms, ReadingSegment.recording_ms]
    segments: dict[int, list[Segment]] = defaultdict(list)
    for session_id, name, errors, shown, *times in conn.execute(
        select(*columns).order_by(ReadingSegment.reading_session_id, ReadingSegment.position)
    ):
        helped = tuple(entry["error_type"] for entry in shown)
        speech_ms, recording_ms = times or (None, None)
        segments[session_id].append(Segment(name, errors, helped, speech_ms, recording_ms))

    records: dict[int, list[tuple[str, float | None]]] = defaultdict(list)
    for session_id, outcome, reward in conn.execute(
        select(InterventionHistoryEntry.reading_session_id, InterventionHistoryEntry.outcome,
               InterventionHistoryEntry.reward)
    ):
        records[session_id].append((outcome.value, reward))

    sessions = []
    for session_id, child, passage_id, snapshot in conn.execute(
        select(ReadingSession.id, ReadingSession.child_id, ReadingSession.passage_id,
               ReadingSession.controller_state_json)
        .order_by(ReadingSession.child_id, ReadingSession.started_at, ReadingSession.id)
    ):
        settings = snapshot.get("settings", {})
        sessions.append(Session(
            child_id=child,
            # Sessions from before EVAL-1 stored no policy: they were all adaptive.
            arm=settings.get("policy", POLICY_ADAPTIVE),
            source=sources.get(child, NOT_RECORDED),
            window=settings.get("recovery_window_segments", 1),
            min_reliability=settings.get("min_reliability", DEFAULT_MIN_RELIABILITY),
            passage_id=passage_id,
            segments=tuple(segments.get(session_id, ())),
            records=tuple(records.get(session_id, ())),
        ))
    return sessions


# --- the three measures -------------------------------------------------------------------------


class Rate:
    """Hits out of tries, kept per child: one child's many tries are not many children."""

    def __init__(self) -> None:
        self.by_child: dict[int, list[int]] = defaultdict(lambda: [0, 0])

    def add(self, child: int, hits: int, tries: int = 1) -> None:
        if tries:
            self.by_child[child][0] += hits
            self.by_child[child][1] += tries

    @property
    def hits(self) -> int:
        return sum(h for h, _ in self.by_child.values())

    @property
    def tries(self) -> int:
        return sum(t for _, t in self.by_child.values())

    def pooled(self) -> str:
        if not self.tries:
            return "no data"
        return f"{self.hits}/{self.tries} ({self.hits / self.tries:.0%})"

    def per_child(self) -> str:
        if not self.by_child:
            return "no data"
        mean = fmean(h / t for h, t in self.by_child.values())
        return f"{mean:.0%} ({_children(len(self.by_child))})"

    def words_per_minute(self) -> str:
        """For a Rate of words (hits) over milliseconds (tries)."""
        if not self.tries:
            return "no data"
        mean = fmean(60000 * w / ms for w, ms in self.by_child.values())
        return (f"{60000 * self.hits / self.tries:.0f} ({self.hits} words); "
                f"mean {mean:.0f} ({_children(len(self.by_child))})")


def _children(n: int) -> str:
    return f"{n} child" if n == 1 else f"{n} children"


def recovery(sessions: list[Session]) -> tuple[Rate, Counter]:
    """(recovered out of scored help, counts of help that was never scored by outcome)."""
    rate, unscored = Rate(), Counter()
    for session in sessions:
        for outcome, reward in session.records:
            if outcome == "resolved":
                rate.add(session.child_id, int(reward == 1.0))
            else:
                unscored[outcome] += 1
    return rate, unscored


def heard_again(error_type: str, segments: tuple[Segment, ...], min_reliability: str):
    """True: heard again at the engine's bar. False: not heard at all. None: heard only below
    that bar, which the engine also treats as neither."""
    weak = False
    for segment in segments:
        for error in segment.errors:
            if _normalize_error_type(error["type"]) == error_type:
                if _meets_reliability(error, min_reliability):
                    return True
                weak = True
    return None if weak else False


def recurrence_later_in_session(sessions: list[Session]) -> tuple[Rate, int]:
    """Each time help was shown: was that error type heard again in a sentence AFTER the recovery
    window of the same session? (Inside the window is what the recovery rate measures.) Help with
    no sentence after its window is not counted. Returns (rate, unclear cases left out)."""
    rate, unclear = Rate(), 0
    for session in sessions:
        for i, segment in enumerate(session.segments):
            later = session.segments[i + session.window + 1:]
            if not later:
                continue
            for error_type in segment.helped:
                again = heard_again(error_type, later, session.min_reliability)
                if again is None:
                    unclear += 1
                else:
                    rate.add(session.child_id, int(again))
    return rate, unclear


def recurrence_next_session(sessions: list[Session], arm: str) -> tuple[Rate, int]:
    """For each error type helped in a session: was it heard again in that child's next session
    with any sentences read? `sessions` holds both arms, so "next" is truly the next one; a
    pair counts only when both ran under `arm`. Returns (rate, unclear cases left out)."""
    rate, unclear = Rate(), 0
    by_child: dict[int, list[Session]] = defaultdict(list)
    for session in sessions:
        if session.segments:
            by_child[session.child_id].append(session)
    for child, own in by_child.items():
        for first, second in zip(own, own[1:], strict=False):
            if first.arm != arm or second.arm != arm:
                continue
            for error_type in sorted({t for s in first.segments for t in s.helped}):
                again = heard_again(error_type, second.segments, second.min_reliability)
                if again is None:
                    unclear += 1
                else:
                    rate.add(child, int(again))
    return rate, unclear


def sentence_word_counts(passage_id: str | None) -> dict[str, int]:
    if passage_id is None:
        return {}
    try:
        passage = load_passage(passage_id)
    except LookupError:
        return {}
    return {
        segment_id(passage_id, number): len(split_reference(text))
        for number, text in enumerate(split_sentences(full_passage_text(passage)), start=1)
    }


def counted_sentences(session: Session):
    """(segment, words in the sentence) for each sentence whose words can be counted: not one
    outside the passage, nor one the word recogniser did not run on."""
    counts = sentence_word_counts(session.passage_id)
    for segment in session.segments:
        n = counts.get(segment.segment_id)
        if n is not None and not any(e.get("word_status") == "unknown" for e in segment.errors):
            yield segment, n


def _words_with(segment: Segment, n: int, types: frozenset[str]) -> int:
    return len({
        e.get("word_index") for e in segment.errors
        if e.get("type") in types
        and isinstance(e.get("word_index"), int) and 0 <= e["word_index"] < n
    })


def words(session: Session) -> tuple[int, int]:
    """(words heard as written, words read) over the session's sentences."""
    right = total = 0
    for segment, n in counted_sentences(session):
        total += n
        right += n - _words_with(segment, n, NOT_AS_WRITTEN)
    return right, total


def pace(time_field: str):
    """A measure of (words attempted, milliseconds) over the sentences that have this time.
    Attempted: the sentence's words less those left out."""
    def measure(session: Session) -> tuple[int, int]:
        attempted = total_ms = 0
        for segment, n in counted_sentences(session):
            ms = getattr(segment, time_field)
            said = n - _words_with(segment, n, frozenset({"omission"}))
            if ms and said:
                attempted += said
                total_ms += ms
        return attempted, total_ms
    return measure


SPEEDS = (("first to last word heard", pace("speech_ms")),
          ("over the whole recording", pace("recording_ms")))


def by_session(sessions: list[Session], measure) -> dict[int, dict[str, Rate]]:
    """{n: {arm: rate}} for each child's n-th session with at least one sentence read."""
    table: dict[int, dict[str, Rate]] = {}
    number: Counter = Counter()
    for session in sessions:
        if not session.segments:
            continue
        number[session.child_id] += 1
        row = table.setdefault(number[session.child_id], {arm: Rate() for arm in POLICIES})
        row[session.arm].add(session.child_id, *measure(session))
    return dict(sorted(table.items()))


# --- the report ---------------------------------------------------------------------------------


def _table(first: str, rows: list[tuple[str, list]]) -> list[str]:
    out = [f"| {first} | " + " | ".join(POLICIES) + " |",
           "| --- |" + " --- |" * len(POLICIES)]
    out += [f"| {label} | " + " | ".join(str(c) for c in cells) + " |" for label, cells in rows]
    return out + [""]


def section(title: str, sessions: list[Session]) -> list[str]:
    read = [s for s in sessions if s.segments]
    arms = {arm: [s for s in sessions if s.arm == arm] for arm in POLICIES}
    children = {arm: len({s.child_id for s in read if s.arm == arm}) for arm in POLICIES}

    out = [f"## {title}", "",
           "**Sample size: " + ", ".join(f"{arm} {_children(n)}" for arm, n in children.items())
           + ".**", ""]
    empty = [arm for arm, n in children.items() if not n]
    if empty:
        out += [f"There is no comparison here: no data in the {' or the '.join(empty)} arm.", ""]

    out += _table("Sample", [
        ("Children", [children[a] for a in POLICIES]),
        ("Reading sessions with a sentence read",
         [sum(1 for s in read if s.arm == a) for a in POLICIES]),
        ("Sentences read", [sum(len(s.segments) for s in arms[a]) for a in POLICIES]),
        ("Times help was shown", [sum(len(s.records) for s in arms[a]) for a in POLICIES]),
    ])

    rec = [recovery(arms[a]) for a in POLICIES]
    windows = ", ".join(str(w) for w in sorted({s.window for s in sessions}))
    out += ["### 1. Recovery within the recovery window"
            + (f" ({windows} sentence(s) after help)" if windows else ""), ""]
    out += _table("Higher is better", [
        ("Recovered / scored", [r.pooled() for r, _ in rec]),
        ("Mean of each child's own rate", [r.per_child() for r, _ in rec]),
        ("Not scored: unclear", [u["inconclusive"] for _, u in rec]),
        ("Not scored: session ended", [u["session_ended"] for _, u in rec]),
        ("Not scored: still waiting", [u["pending"] for _, u in rec]),
    ])

    same = [recurrence_later_in_session(arms[a]) for a in POLICIES]
    nxt = [recurrence_next_session(sessions, a) for a in POLICIES]
    out += ["### 2. Recurrence of the same error type "
            "(provisional definition, pending team sign-off)", ""]
    out += _table("Lower is better", [
        ("Later in the same session, after the window", [r.pooled() for r, _ in same]),
        ("Mean of each child's own rate", [r.per_child() for r, _ in same]),
        ("Left out as unclear", [u for _, u in same]),
        ("In the child's next session", [r.pooled() for r, _ in nxt]),
        ("Mean of each child's own rate", [r.per_child() for r, _ in nxt]),
        ("Left out as unclear", [u for _, u in nxt]),
    ])

    trend = by_session(sessions, words)
    out += ["### 3. Accuracy and reading speed over sessions", "",
            "Words heard as written, by each child's 1st, 2nd, ... session. Each cell: all words "
            "pooled; mean of each child's own share.", ""]
    if trend:
        out += _table("Session", [
            (str(n), [f"{row[a].pooled()}; mean {row[a].per_child()}" if row[a].tries
                      else "no data" for a in POLICIES])
            for n, row in trend.items()
        ])
        if len(trend) == 1:
            out += ["Only first sessions exist, so there is no trend yet.", ""]
    else:
        out += ["No data.", ""]
    speeds = [(label, by_session(sessions, measure)) for label, measure in SPEEDS]
    timed = any(r.tries for _, table in speeds for row in table.values() for r in row.values())
    if not timed:
        out += ["Reading speed: **no data**. Reading time is stored only for recorded sentences "
                "read since migration 0009.", ""]
        return out
    out += ["Words per minute. Each cell: all words pooled; mean of each child's own speed. "
            "\"Over the whole recording\" includes the quiet before reading and the quiet that "
            "ends a take, so it reads much lower.", ""]
    out += _table("Session", [
        (f"{n}: {label}", [table[n][a].words_per_minute() for a in POLICIES])
        for n in trend for label, table in speeds
    ])
    return out


def render(sessions: list[Session], arms_recorded: bool, run_on: date) -> str:
    randomised = [s for s in sessions if s.source == RANDOM]
    children_sources = {(s.child_id, s.source) for s in sessions if s.segments}
    by_source = Counter(source for _, source in children_sources)
    out = [
        "# Adaptive vs. fixed: stored reading sessions (EVAL-3)",
        "",
        f"Run on {run_on.isoformat()}. These are descriptive counts. **No significance test is "
        "run**, and a difference between the columns does not show that one policy works "
        "better than the other.",
        "",
    ]
    drawn = {arm: len({s.child_id for s in randomised if s.arm == arm and s.segments})
             for arm in POLICIES}
    if not all(drawn.values()):
        out += ["**There is no comparison yet.** Randomised children with a sentence read: "
                + ", ".join(f"{arm} {n}" for arm, n in drawn.items())
                + ". The numbers below show only that the measurement runs.", ""]
    if not arms_recorded:
        out += ["This database has no study arms yet (migration 0008 not applied). The columns "
                "are the policy each session ran under, and **no child was randomised**.", ""]
    out += section("Randomised children (the comparison)", randomised)
    out += section("All stored sessions (not a comparison)", sessions)
    out += [
        "Includes children whose arm was not chosen by chance, so the columns can differ for "
        "reasons that have nothing to do with the policy. Children with a sentence read, by how "
        "the arm was chosen: "
        + (", ".join(f"{k} {v}" for k, v in sorted(by_source.items())) or "none") + ".",
        "",
        "## Reading these numbers",
        "",
        "- The unit of the study is the child. Many sentences from one child are not many "
        "children, so look at the number of children first.",
        "- The script cannot tell a team member's test run from a child in the study.",
        "- \"Heard\" means what the speech recognition detected, which can be wrong.",
        "- Longer sessions give an error type more chances to be heard again.",
        "- Passages differ from session to session, so a change in accuracy over sessions can "
        "come from the text as much as from the reader.",
        "",
    ]
    return "\n".join(out)


def build_report(conn: Connection, run_on: date | None = None) -> str:
    return render(load_sessions(conn), has_study_arms(conn), run_on or date.today())


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Adaptive vs. fixed, from stored sessions.")
    parser.add_argument("--out", type=Path, help="also save the report to this file")
    args = parser.parse_args(argv)
    engine = create_engine(get_settings().database_url)
    try:
        with engine.connect().execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        ) as conn:
            report = build_report(conn)
    finally:
        engine.dispose()
    print(report)
    if args.out:
        args.out.write_text(report, encoding="utf-8", newline="\n")
        print(f"Saved {args.out}")


if __name__ == "__main__":
    main()
