"""The passages a reading session reads (SCRUM-186): which one a child gets, and its sentences as
the app shows them.

The passages are the passage library (passage_library/passage_library.json): StoryWeaver books,
each with a `passage_level` that is one of the reading profiles in assessment_config.json, split
into pages. A reading session reads one passage, sentence by sentence; each sentence is one
segment for the adaptive engine.

Which passage: the learner profile's passage_level (1..4, the assessment's text complexity) picks
a tier - the library's levels in the order of assessment_config.json `reading_profiles`, level n
being the n-th tier the library has (so a level below the first or above the last takes the
nearest one, and a learner with no level yet starts at the first). Within the tier, the first
passage this child has not read yet; when they have read them all, the one read longest ago.

The words of a sentence are numbered exactly as the speech pipeline numbers them
(eris.pipeline.split_reference), so the word_index on a candidate error from
POST /reading-sessions/{id}/segments/listen names the same word the app shows. Each word comes
with its phones as the pipeline makes them (eSpeak NG, canonicalised, refined, as in
eris/phone_branch.py), for putting a word cue on the words with the sound a child got wrong.
"""
import functools
import json
import re
import threading
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.db.models import LearnerProfile, ReadingSession

PASSAGE_LIBRARY = Path(__file__).resolve().parents[3] / "passage_library" / "passage_library.json"
# The pages' pictures. A page's image_file ("images/PASS_001/page_01.png") is relative to
# passage_library/; the app gets them from IMAGES_URL (mounted in app/main.py).
PASSAGE_IMAGES = PASSAGE_LIBRARY.parent / "images"
IMAGES_URL = "/passage-images"
# What eris/phone_branch.py strips from a word before it looks its phones up.
_PHONE_STRIP = ".,!?“”\"'"


@functools.lru_cache(maxsize=1)
def load_library(path: Path = PASSAGE_LIBRARY) -> tuple[dict[str, Any], ...]:
    return tuple(json.loads(path.read_text(encoding="utf-8")))


def load_passage(passage_id: str) -> dict[str, Any]:
    for passage in load_library():
        if passage["passage_id"] == passage_id:
            return passage
    raise LookupError(f"{passage_id} is not in the passage library")


def full_passage_text(passage: dict[str, Any]) -> str:
    """The story's text in reading order: the pages' captions joined (illustration-only pages
    have no caption and are left out)."""
    if "pages" in passage:
        return " ".join(page["text"] for page in passage["pages"] if page["text"])
    return passage["text"]  # the flat shape from before pages[]


def split_sentences(passage_text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", passage_text.strip()) if s]


def pages_for_sentences(passage: dict[str, Any]) -> list[tuple[int, str] | None]:
    """For each sentence `split_sentences(full_passage_text(passage))` returns, the
    (page_number, image_file) of the page that sentence STARTS on - so a sentence is shown
    with the picture of its own page (SCRUM-145, moved here for the app in SCRUM-186).

    A picture-book sentence sometimes runs across a page turn (e.g. "The rat saw the cat"
    on one page finishing "and RAN." on the next): full_passage_text() already joins those
    into one sentence, and this keeps that - the earlier page's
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


def image_url(image_file: str) -> str:
    """Where the app gets a page's picture: "images/PASS_001/page_01.png" ->
    "/passage-images/PASS_001/page_01.png"."""
    return f"{IMAGES_URL}/{image_file.removeprefix('images/')}"


def segment_id(passage_id: str, number: int) -> str:
    return f"{passage_id}-s{number:02d}"


# --- which passage ------------------------------------------------------------------------------


def tiers() -> list[str]:
    """The library's levels, in the order of the reading profiles (easiest first)."""
    present = {passage["passage_level"] for passage in load_library()}
    return [level for level in get_config()["reading_profiles"] if level in present]


def tier_for(passage_level: int | None) -> str:
    """Level n -> the n-th tier; below the first or above the last -> the nearest one."""
    levels = tiers()
    if passage_level is None:
        return levels[0]
    return levels[min(max(passage_level, 1), len(levels)) - 1]


def pick_passage(db: Session, child_id: int, *, exclude_session: int | None = None) -> str:
    """The passage for this child's next reading session (see the module docstring)."""
    profile = db.get(LearnerProfile, child_id)
    tier = tier_for(profile.passage_level if profile is not None else None)
    choices = [p["passage_id"] for p in load_library() if p["passage_level"] == tier]
    read = db.execute(
        select(ReadingSession.passage_id, ReadingSession.started_at, ReadingSession.id)
        .where(ReadingSession.child_id == child_id, ReadingSession.passage_id.is_not(None),
               ReadingSession.id != (exclude_session or -1))
        .order_by(ReadingSession.started_at, ReadingSession.id)
    ).all()
    last_read: dict[str, int] = {}
    for n, (passage_id, _, _) in enumerate(read):
        last_read[passage_id] = n  # later sessions overwrite: the most recent read wins
    unread = [p for p in choices if p not in last_read]
    if unread:
        return unread[0]
    return min(choices, key=lambda p: last_read[p])


def passage_for_session(db: Session, row: ReadingSession) -> str:
    """The session's passage; a session from before passages were stored gets one now."""
    if row.passage_id is None:
        row.passage_id = pick_passage(db, row.child_id, exclude_session=row.id)
        db.flush()
    return row.passage_id


# --- a passage as the app shows it --------------------------------------------------------------


@functools.lru_cache(maxsize=4096)
def word_phones(word: str) -> tuple[str, ...] | None:
    """The word's phones exactly as the speech pipeline expects them. None when eSpeak NG is not
    installed: a word cue then simply has no same-sound words to go on."""
    try:
        from eris import classifier, utils
        bare = word.strip(_PHONE_STRIP)
        if not bare:
            return None
        return tuple(classifier.refine_reference_phones(utils.espeak_word_phones(bare)))
    except (OSError, ImportError):  # no espeak-ng binary (FileNotFoundError) or no eris
        return None


def sentence_tokens(sentence: str) -> list[dict[str, Any]]:
    """The sentence as its words, numbered as the speech pipeline numbers them, and the text
    between them, in order: joined, the tokens give the sentence back. Words carry their
    phones; the text between words has word_index and phones None."""
    from eris.pipeline import split_reference

    tokens: list[dict[str, Any]] = []
    cursor = 0
    for index, word in enumerate(split_reference(sentence)):
        start = sentence.index(word, cursor)
        if start > cursor:
            tokens.append({"text": sentence[cursor:start], "word_index": None, "phones": None})
        phones = word_phones(word)
        tokens.append({"text": word, "word_index": index,
                       "phones": list(phones) if phones is not None else None})
        cursor = start + len(word)
    if cursor < len(sentence):
        tokens.append({"text": sentence[cursor:], "word_index": None, "phones": None})
    return tokens


_warming: threading.Thread | None = None


def warm_phones() -> None:
    """Look every word of every passage up once. eSpeak NG runs once per word, so a passage's
    first lookup takes seconds (the whole library: about two minutes); after this,
    GET /reading-sessions/{id}/passage answers at once."""
    for passage in load_library():
        passage_payload(passage["passage_id"])


def start_warming() -> threading.Thread:
    """warm_phones() in a background thread, once per process: the server is usable at once."""
    global _warming
    if _warming is None:
        _warming = threading.Thread(target=warm_phones, name="warm-phones", daemon=True)
        _warming.start()
    return _warming


def passage_payload(passage_id: str) -> dict[str, Any]:
    passage = load_passage(passage_id)
    sentences = split_sentences(full_passage_text(passage))
    pages = pages_for_sentences(passage)
    return {
        "passage_id": passage_id,
        "title": passage["title"],
        "level": passage["passage_level"],
        "sentences": [
            {"number": n, "segment_id": segment_id(passage_id, n), "text": text,
             "tokens": sentence_tokens(text),
             # The picture of the page the sentence starts on; None for a passage without pages.
             "image_url": image_url(page[1]) if page else None}
            for n, (text, page) in enumerate(zip(sentences, pages, strict=True), start=1)
        ],
    }
