"""RS-3: GET /reading-sessions?child_id= against the real Postgres test database.

Acceptance: a finished session is in the list when it is asked for again (a reload). The list is
read from stored rows only. Fixtures (api, db_engine, child_id) are in conftest.py.
"""
from eris.pipeline import (
    DEFAULT_CFG,
    fuse,
    passage_reading_metrics,
    split_reference,
    word_events_from_alignment,
)
from sqlalchemy import text

from app.interventions.history import count_words
from app.reading.passages import full_passage_text, load_passage, split_sentences
from app.speech.client import get_speech_client
from tests.reading_helpers import SKILLS, add_assessment, count_rows
from tests.test_reading_listen_api import FakeSpeech, listen


def _start(api, child_id):
    response = api.post("/reading-sessions", json={"child_id": child_id})
    assert response.status_code == 201, response.text
    return response.json()


def _submit(api, session_id, segment_id, errors):
    response = api.post(f"/reading-sessions/{session_id}/segments",
                        json={"segment_id": segment_id, "candidate_errors": errors})
    assert response.status_code == 200, response.text


def _close(api, session_id):
    assert api.post(f"/reading-sessions/{session_id}/close").status_code == 200


def _history(api, child_id):
    response = api.get("/reading-sessions", params={"child_id": child_id})
    assert response.status_code == 200, response.text
    assert response.json()["child_id"] == child_id
    return response.json()["sessions"]


def _sentences(passage_id):
    """[(segment_id, text)] of a library passage."""
    texts = split_sentences(full_passage_text(load_passage(passage_id)))
    return [(f"{passage_id}-s{n:02d}", t) for n, t in enumerate(texts, start=1)]


def _error(error_type, word_index, reliability="medium", **more):
    return {"type": error_type, "word_index": word_index, "reliability": reliability, **more}


def _ready(db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)


def test_a_finished_session_is_listed_with_what_was_read(api, db_engine, child_id):
    _ready(db_engine, child_id)
    started = _start(api, child_id)
    session_id, passage_id = started["reading_session_id"], started["passage_id"]
    (first_id, first), (second_id, second) = _sentences(passage_id)[:2]
    _submit(api, session_id, first_id, [_error("omission", 0)])
    _submit(api, session_id, second_id, [])
    _close(api, session_id)

    [entry] = _history(api, child_id)

    words = len(split_reference(first)) + len(split_reference(second))
    assert entry["reading_session_id"] == session_id
    assert entry["status"] == "closed"
    assert entry["started_at"] and entry["ended_at"]
    assert entry["passage_title"] == load_passage(passage_id)["title"]
    assert (entry["sentences_read"], entry["sentences_total"]) == (2, len(_sentences(passage_id)))
    # Only the sentences that were read are counted, not the whole story.
    assert (entry["words_read"], entry["words_as_written"]) == (words, words - 1)
    assert entry["interventions_shown"] == count_rows(db_engine, "intervention_records") == 1
    assert _history(api, child_id) == [entry]  # asking again changes nothing


def test_words_are_counted_as_the_speech_pipeline_counts_them():
    """The pipeline's own errors for a reading with letters turned round, a word swapped for a
    different one and a word left out: the count agrees with the pipeline's words_correct,
    although most of those entries are below the engine's reliability bar."""
    reference = "The big dog was on a log"
    words = split_reference(reference)
    # "big" -> "dig", "was" -> "saw", "on" left out, "log" -> "elephant".
    heard = [{"word": w, "start": None, "end": None} for w in "The dig dog saw a elephant".split()]
    events, extra = word_events_from_alignment(words, heard, DEFAULT_CFG)
    candidate_errors = fuse(words, events, extra, None, DEFAULT_CFG)[0]
    correct = passage_reading_metrics(reference, events, extra, 3000, 2)["words_correct"]

    assert correct == 3  # The, dog, a
    assert {"low", "candidate"} <= {e["reliability"] for e in candidate_errors}
    assert count_words(len(words), candidate_errors) == (len(words), correct)


def test_a_sound_entry_on_a_word_heard_as_written_is_not_counted(api, db_engine, child_id):
    _ready(db_engine, child_id)
    started = _start(api, child_id)
    segment_id, sentence = _sentences(started["passage_id"])[0]
    _submit(api, started["reading_session_id"], segment_id, [
        _error("phonological_substitution", 0, "high", word_status="correct"),
        _error("hesitation", 0),
    ])

    [entry] = _history(api, child_id)

    assert entry["words_as_written"] == entry["words_read"] == len(split_reference(sentence))


def test_words_are_not_counted_when_the_word_recogniser_did_not_run(api, db_engine, child_id):
    _ready(db_engine, child_id)
    started = _start(api, child_id)
    segment_id, _ = _sentences(started["passage_id"])[0]
    _submit(api, started["reading_session_id"], segment_id,
            [_error("phonological_substitution", 0, "low", word_status="unknown")])

    [entry] = _history(api, child_id)

    assert (entry["sentences_read"], entry["words_read"], entry["words_as_written"]) == (1, 0, 0)


def test_an_open_session_is_listed_only_once_something_was_read(api, db_engine, child_id):
    _ready(db_engine, child_id)
    started = _start(api, child_id)
    assert _history(api, child_id) == []

    _submit(api, started["reading_session_id"], _sentences(started["passage_id"])[0][0], [])

    [entry] = _history(api, child_id)
    assert (entry["status"], entry["ended_at"]) == ("in_progress", None)


def test_newest_first_and_only_this_child(api, db_engine, child_id):
    _ready(db_engine, child_id)
    with db_engine.begin() as conn:
        other = conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "SELECT parent_id, 'Other Child', '2018-01-01', 2 FROM children WHERE id = :c "
            "RETURNING id"
        ), {"c": child_id}).scalar_one()
    _ready(db_engine, other)
    ids = []
    for child in (child_id, other, child_id):
        ids.append(_start(api, child)["reading_session_id"])
        _close(api, ids[-1])

    assert [e["reading_session_id"] for e in _history(api, child_id)] == [ids[2], ids[0]]
    assert [e["reading_session_id"] for e in _history(api, other)] == [ids[1]]


def test_a_sentence_the_word_recogniser_did_not_run_on_is_not_counted(api, db_engine, child_id):
    """No stored errors can mean "read as written" or "nothing could be told": the recogniser
    failed (degraded), or the pipeline ran phone-only (final). Neither sends a transcript."""
    _ready(db_engine, child_id)
    started = _start(api, child_id)
    session_id = started["reading_session_id"]
    speech = FakeSpeech()
    api.app.dependency_overrides[get_speech_client] = lambda: speech
    sentences = _sentences(started["passage_id"])[:3]
    heard = [("final", "heard"), ("degraded", None), ("final", None)]
    for (segment_id, sentence), (status, transcript) in zip(sentences, heard, strict=True):
        speech.answer = {"status": status, "candidate_errors": [], "transcript": transcript}
        response = listen(api, session_id, segment_id=segment_id, reference_text=sentence)
        assert response.status_code == 200, response.text

    [entry] = _history(api, child_id)

    words = len(split_reference(sentences[0][1]))  # only the first sentence had a word result
    assert entry["sentences_read"] == 3
    assert (entry["words_read"], entry["words_as_written"]) == (words, words)


def test_a_retake_is_the_same_sentence_with_its_latest_words(api, db_engine, child_id):
    _ready(db_engine, child_id)
    started = _start(api, child_id)
    session_id = started["reading_session_id"]
    (first_id, first), (second_id, second) = _sentences(started["passage_id"])[:2]
    _submit(api, session_id, first_id, [_error("omission", 0), _error("omission", 1)])
    _submit(api, session_id, second_id, [_error("omission", 0)])
    _submit(api, session_id, f"{first_id}-take-2", [])
    # A retake that could not be counted leaves the earlier reading's words in place.
    _submit(api, session_id, f"{second_id}-mic-2",
            [_error("phonological_substitution", 0, "low", word_status="unknown")])

    [entry] = _history(api, child_id)

    words = len(split_reference(first)) + len(split_reference(second))
    assert entry["sentences_read"] == 2
    assert (entry["words_read"], entry["words_as_written"]) == (words, words - 1)


def test_listing_a_session_without_a_passage_stores_nothing(api, db_engine, child_id):
    """A session from before passages were stored: shown without a title, left as it is."""
    _ready(db_engine, child_id)
    session_id = _start(api, child_id)["reading_session_id"]
    _close(api, session_id)
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE reading_sessions SET passage_id = NULL"))

    [entry] = _history(api, child_id)

    assert entry["passage_title"] is None
    assert (entry["sentences_total"], entry["words_read"]) == (0, 0)
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT passage_id FROM reading_sessions")).scalar_one() is None


def test_unknown_child(api):
    assert api.get("/reading-sessions", params={"child_id": 999}).status_code == 404
