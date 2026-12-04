"""SCRUM-186: a reading session reads a passage picked by the learner's passage level, and
GET /reading-sessions/{id}/passage gives the app its sentences, words and phones.

Real Postgres (conftest.py). The phone lookup needs eSpeak NG, which CI does not have, so the
route tests that look at phones use a stand-in for it.
"""
import pytest
from eris.pipeline import split_reference
from sqlalchemy import text

from app.reading import passages
from tests.reading_helpers import SKILLS, add_assessment


def _start(api, db_engine, child_id, passage_level=None):
    add_assessment(db_engine, child_id, SKILLS)
    if passage_level is not None:
        with db_engine.begin() as conn:
            conn.execute(text("UPDATE learner_profiles SET passage_level = :l WHERE child_id = :c"),
                         {"l": passage_level, "c": child_id})
    response = api.post("/reading-sessions", json={"child_id": child_id})
    assert response.status_code == 201, response.text
    return response.json()


def _close(api, session_id):
    assert api.post(f"/reading-sessions/{session_id}/close").status_code == 200


# --- which passage ------------------------------------------------------------------------------


def test_the_tiers_are_the_librarys_levels_in_reading_profile_order():
    assert passages.tiers() == ["developing_decoder", "developing_reader", "growing_fluency",
                                "independent_reader"]


@pytest.mark.parametrize(("level", "expected"), [
    (None, "PASS_001"),  # no level yet: the first tier
    (1, "PASS_001"),
    (2, "PASS_003"),
    (3, "PASS_006"),
    (4, "PASS_008"),
    (0, "PASS_001"),  # below the lowest level: the first tier
    (9, "PASS_008"),  # above the highest: the last tier
])
def test_a_session_reads_a_passage_for_the_childs_level(api, db_engine, child_id, level,
                                                        expected):
    started = _start(api, db_engine, child_id, level)
    assert started["passage_id"] == expected
    with db_engine.connect() as conn:
        stored = conn.execute(text("SELECT passage_id FROM reading_sessions WHERE id = :i"),
                              {"i": started["reading_session_id"]}).scalar_one()
    assert stored == expected


def test_the_next_session_reads_the_next_unread_passage_then_the_longest_ago(api, db_engine,
                                                                            child_id):
    first = _start(api, db_engine, child_id, 1)
    _close(api, first["reading_session_id"])
    second = api.post("/reading-sessions", json={"child_id": child_id}).json()
    assert (first["passage_id"], second["passage_id"]) == ("PASS_001", "PASS_002")
    _close(api, second["reading_session_id"])
    third = api.post("/reading-sessions", json={"child_id": child_id}).json()
    assert third["passage_id"] == "PASS_001"  # both read: the one read longest ago


def test_a_session_in_progress_keeps_its_passage(api, db_engine, child_id):
    started = _start(api, db_engine, child_id, 2)
    again = api.post("/reading-sessions", json={"child_id": child_id})
    assert again.status_code == 409
    session_id = started["reading_session_id"]
    assert api.get(f"/reading-sessions/{session_id}/passage").json()["passage_id"] == "PASS_003"


# --- the passage route --------------------------------------------------------------------------


def test_the_passage_route_gives_every_sentence_with_its_words_and_phones(
    api, db_engine, child_id, monkeypatch,
):
    monkeypatch.setattr(passages, "word_phones", lambda word: tuple(word.lower()))
    session_id = _start(api, db_engine, child_id)["reading_session_id"]
    response = api.get(f"/reading-sessions/{session_id}/passage")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["reading_session_id"], body["passage_id"], body["title"], body["level"]) == (
        session_id, "PASS_001", "The Rat in the Cat", "developing_decoder")
    library = passages.split_sentences(passages.full_passage_text(
        passages.load_passage("PASS_001")))
    assert [s["text"] for s in body["sentences"]] == library
    first = body["sentences"][0]
    assert (first["number"], first["segment_id"]) == (1, "PASS_001-s01")
    for sentence in body["sentences"]:
        assert "".join(t["text"] for t in sentence["tokens"]) == sentence["text"]
        for token in sentence["tokens"]:
            if token["word_index"] is None:
                assert token["phones"] is None
            else:
                assert token["phones"] == list(token["text"].lower())


def test_each_sentence_has_the_picture_of_the_page_it_starts_on(api, db_engine, child_id,
                                                                 monkeypatch):
    monkeypatch.setattr(passages, "word_phones", lambda word: None)
    session_id = _start(api, db_engine, child_id)["reading_session_id"]
    sentences = api.get(f"/reading-sessions/{session_id}/passage").json()["sentences"]
    assert [s["image_url"] for s in sentences[:3]] == [
        "/passage-images/PASS_001/page_01.png",  # "The cat saw a rat."
        "/passage-images/PASS_001/page_02.png",  # "The rat saw the cat and RAN.": over a page turn
        "/passage-images/PASS_001/page_04.png",  # page 4 starts the next sentence
    ]
    assert sentences[1]["text"] == "The rat saw the cat and RAN."


@pytest.mark.parametrize("passage_id", [p["passage_id"] for p in passages.load_library()])
def test_every_sentences_picture_is_served(client, passage_id, monkeypatch):
    monkeypatch.setattr(passages, "word_phones", lambda word: None)
    for sentence in passages.passage_payload(passage_id)["sentences"]:
        response = client.get(sentence["image_url"])
        assert response.status_code == 200, sentence["image_url"]
        assert response.headers["content-type"] == "image/png"
        file = sentence["image_url"].removeprefix("/passage-images/")
        assert response.content == (passages.PASSAGE_IMAGES / file).read_bytes()


def test_a_passage_without_pages_has_no_pictures(monkeypatch):
    monkeypatch.setattr(passages, "word_phones", lambda word: None)
    monkeypatch.setattr(passages, "load_passage", lambda passage_id: {
        "passage_id": passage_id, "title": "Flat", "passage_level": "developing_decoder",
        "text": "A cat sat. A dog ran."})
    sentences = passages.passage_payload("FLAT")["sentences"]
    assert [(s["text"], s["image_url"]) for s in sentences] == [("A cat sat.", None),
                                                                ("A dog ran.", None)]


def test_only_the_pictures_are_served(client):
    # The library's other files (the JSON, the README) sit one folder up from the pictures.
    assert client.get("/passage-images/passage_library.json").status_code == 404
    assert client.get("/passage-images/README.md").status_code == 404
    assert client.get("/passage-images/PASS_001/missing.png").status_code == 404


def test_an_unknown_session_has_no_passage(api, db_engine):
    assert api.get("/reading-sessions/999999/passage").status_code == 404


def test_a_session_from_before_passages_were_stored_gets_one_when_asked(api, db_engine,
                                                                       child_id):
    session_id = _start(api, db_engine, child_id, 3)["reading_session_id"]
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE reading_sessions SET passage_id = NULL WHERE id = :i"),
                     {"i": session_id})
    assert api.get(f"/reading-sessions/{session_id}/passage").json()["passage_id"] == "PASS_006"
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT passage_id FROM reading_sessions WHERE id = :i"),
                            {"i": session_id}).scalar_one() == "PASS_006"


# --- the words, numbered as the speech pipeline numbers them --------------------------------


@pytest.mark.parametrize("passage_id", [p["passage_id"] for p in passages.load_library()])
def test_every_sentence_numbers_its_words_as_the_pipeline_does(passage_id, monkeypatch):
    """A candidate error's word_index comes from eris.pipeline.split_reference, so the app's
    words must be exactly those (curly quotes, hyphens and digits included)."""
    monkeypatch.setattr(passages, "word_phones", lambda word: None)
    for sentence in passages.passage_payload(passage_id)["sentences"]:
        words = [t["text"] for t in sentence["tokens"] if t["word_index"] is not None]
        assert words == split_reference(sentence["text"]), sentence["text"]
        assert "".join(t["text"] for t in sentence["tokens"]) == sentence["text"]


def test_phones_are_looked_up_as_the_pipeline_does(monkeypatch):
    """eris/phone_branch.py strips quotes and punctuation, then eSpeak NG, then refines."""
    from eris import classifier, utils
    seen = []
    monkeypatch.setattr(utils, "espeak_word_phones", lambda w: seen.append(w) or ["d", "ʒ", "m"])
    monkeypatch.setattr(classifier, "refine_reference_phones", lambda ph: ["ʤ", *ph[2:]])
    passages.word_phones.cache_clear()
    try:
        assert passages.word_phones("“jam,") == ("ʤ", "m")
        assert seen == ["jam"]
    finally:
        passages.word_phones.cache_clear()


def test_warming_looks_up_every_word_of_every_passage(monkeypatch):
    looked_up = []
    monkeypatch.setattr(passages, "word_phones", lambda word: looked_up.append(word))
    passages.warm_phones()
    every_word = [w for p in passages.load_library()
                  for s in passages.split_sentences(passages.full_passage_text(p))
                  for w in split_reference(s)]
    assert looked_up == every_word


@pytest.mark.parametrize(("setting", "warms"), [(None, True), ("1", True), ("0", False),
                                                ("false", False)])
def test_the_server_warms_the_phones_at_startup_unless_turned_off(monkeypatch, setting, warms):
    from fastapi.testclient import TestClient

    from app import main
    started = []
    monkeypatch.setattr(main, "start_warming", lambda: started.append(True))
    if setting is None:
        monkeypatch.delenv("ERIS_WARM_PHONES", raising=False)
    else:
        monkeypatch.setenv("ERIS_WARM_PHONES", setting)
    with TestClient(main.create_app()) as client:
        assert client.get("/health").status_code == 200
    assert started == ([True] if warms else [])


def test_warming_runs_once_per_process(monkeypatch):
    calls = []
    monkeypatch.setattr(passages, "warm_phones", lambda: calls.append(1))
    monkeypatch.setattr(passages, "_warming", None)
    first = passages.start_warming()
    second = passages.start_warming()
    first.join(timeout=5)
    assert first is second
    assert calls == [1]


def test_without_espeak_words_have_no_phones(monkeypatch):
    from eris import utils

    def no_espeak(word):
        raise FileNotFoundError("espeak-ng")

    monkeypatch.setattr(utils, "espeak_word_phones", no_espeak)
    passages.word_phones.cache_clear()
    try:
        assert passages.word_phones("rat") is None
    finally:
        passages.word_phones.cache_clear()
