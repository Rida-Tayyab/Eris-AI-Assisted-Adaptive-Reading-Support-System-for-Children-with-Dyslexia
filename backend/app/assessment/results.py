"""Item results and the summary functions the stage state machine counts with (D2-1 surface).

Pure data and counting: no database, speech model or clock. The one rule that matters here:
only `scored` responses are counted; `unscorable` and `skipped` are left out, so an answer the
microphone could not use never lowers a score.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction

from app.db.enums import ResponseStatus


class ItemPool(StrEnum):
    """Where an item came from in the content bank."""

    CORE = "core"  # the planned items for the task
    SPARE = "spare"  # replaces a core item that could not be scored
    EXTRA = "extra"  # extra evidence for a score inside the check-again zone


@dataclass(frozen=True)
class ItemResult:
    """The final result for one item, after any retry of an unusable answer."""

    stage: int
    task_code: str
    status: ResponseStatus
    correct: bool | None = None
    level: int | None = None
    pool: ItemPool = ItemPool.CORE

    def __post_init__(self) -> None:
        if self.status is ResponseStatus.SCORED and self.correct is None:
            raise ValueError("a scored response must say whether it was correct")
        if self.status is not ResponseStatus.SCORED and self.correct is not None:
            raise ValueError(f"a {self.status} response has no correct/incorrect value")


@dataclass(frozen=True)
class ScoreSummary:
    correct: int
    incorrect: int
    unscorable: int
    skipped: int

    @property
    def scorable(self) -> int:
        return self.correct + self.incorrect

    @property
    def accuracy(self) -> Fraction | None:
        """Correct share of the scorable items, or None when nothing was scorable."""
        return Fraction(self.correct, self.scorable) if self.scorable else None


def summarize(results: Iterable[ItemResult]) -> ScoreSummary:
    correct = incorrect = unscorable = skipped = 0
    for r in results:
        if r.status is ResponseStatus.SCORED:
            if r.correct:
                correct += 1
            else:
                incorrect += 1
        elif r.status is ResponseStatus.UNSCORABLE:
            unscorable += 1
        else:
            skipped += 1
    return ScoreSummary(correct, incorrect, unscorable, skipped)
