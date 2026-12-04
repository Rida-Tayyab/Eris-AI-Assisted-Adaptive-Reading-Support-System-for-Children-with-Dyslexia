"""SCRUM-147: the dev/debug app (demo/web_app.py) and the storybook page it serves.

- /demo/segments.json is built from the terminal run's own script, never a second copy.
- The page, its scripts and the PASS_001 illustration are served, with the CC BY 4.0 credit.
- app.main is untouched: no /demo routes, CORS only for the mobile app's origin.
- --web: fresh, seeded database; the page's calls give the terminal run's exact sequence.
- The page's own logic (stale-session safeguard, notice, word split) runs under node --test.

Postgres tests: skipped if it is down, a failure under CI=true (conftest.py). The node tests
follow the same rule if node is not installed.
"""
import json
import os
import re
import shutil
import subprocess
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db
from app.main import create_app
from app.reading.passages import pages_for_sentences
from demo import web_app
from demo.reading_session import (
    PASSAGE_LIBRARY_DIR,
    Api,
    build_segments,
    load_passage,
    main,
    not_acted_on_reason,
    run_demo,
    seed_demo_child,
    sentence_words,
    web_demo,
)
from demo.web_app import WEB_DIR, create_demo_app
from tests.reading_helpers import free_port

ASSETS = WEB_DIR / "assets"


@pytest.fixture
def demo_client(db_engine: Engine) -> Iterator[TestClient]:
    """The dev/debug app, with each request using a session on the test database."""
    def test_db() -> Iterator[Session]:
        with Session(db_engine, expire_on_commit=False) as db:
            yield db

    app = create_demo_app()
    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as client:
        yield client


# --- segments.json: one source of truth ---------------------------------------------------


def test_segments_json_is_the_terminal_demos_script_for_the_seeded_child(db_engine, demo_client):
    child_id = seed_demo_child(db_engine)
    response = demo_client.get("/demo/segments.json")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["child_id"] == child_id
    passage = load_passage()
    assert body["passage"] == {"passage_id": "PASS_001", "title": passage["title"],
                               "level": passage["passage_level"]}

    expected = build_segments(passage)
    assert [(s["number"], s["segment_id"], s["sentence"], s["candidate_errors"])
            for s in body["segments"]] == [
        (s.number, s.segment_id, s.sentence, s.candidate_errors) for s in expected]
    for seg in body["segments"]:
        # The tokens rebuild the sentence, and word tokens carry the errors' word_index.
        assert "".join(t["text"] for t in seg["tokens"]) == seg["sentence"]
        assert [t["text"] for t in seg["tokens"] if t["word_index"] is not None] == \
            sentence_words(seg["sentence"])
        assert [t["word_index"] for t in seg["tokens"] if t["word_index"] is not None] == \
            list(range(len(sentence_words(seg["sentence"]))))
        assert seg["not_acted_on"] == [not_acted_on_reason(e) for e in seg["candidate_errors"]]
    reasons = {s["number"]: s["not_acted_on"] for s in body["segments"] if any(s["not_acted_on"])}
    assert set(reasons) == {9, 14}  # paused hesitation; low-reliability reversal

    # SCRUM-145: each segment carries the page its sentence starts on, so the reading view can
    # show that page's own illustration alongside its own text.
    expected_pages = pages_for_sentences(passage)
    assert [(s["page_number"], s["image_file"]) for s in body["segments"]] == expected_pages
    assert all(page is not None for page in expected_pages)  # PASS_001 has pages[]
    for page_number, image_file in expected_pages:
        assert (PASSAGE_LIBRARY_DIR / image_file).is_file(), image_file
        assert image_file == f"images/PASS_001/page_{page_number:02d}.png"


@pytest.fixture
def fresh_phones() -> Iterator[None]:
    web_app.word_phones.cache_clear()
    yield
    web_app.word_phones.cache_clear()


def test_every_word_carries_its_phones_for_same_sound_cues(
    db_engine, demo_client, fresh_phones, monkeypatch,
):
    """A word cue with nothing to spread to goes on the words that hold the sound the child got
    wrong (supports.js), so each word comes with its phones; the text between words has none."""
    monkeypatch.setattr(web_app, "word_phones", lambda word: tuple(word.lower()))
    seed_demo_child(db_engine)
    for seg in demo_client.get("/demo/segments.json").json()["segments"]:
        for token in seg["tokens"]:
            if token["word_index"] is None:
                assert token["phones"] is None
            else:
                assert token["phones"] == list(token["text"].lower())


def test_word_phones_are_the_pipelines_own(fresh_phones, monkeypatch):
    """The same two steps as eris/phone_branch.py: eSpeak NG phones, then refined - so a
    word's phones and an error's `expected` phone are in one alphabet."""
    from eris import classifier, utils
    monkeypatch.setattr(utils, "espeak_word_phones", lambda word: ["d", "ʒ", "ʌ", "m"])
    monkeypatch.setattr(classifier, "refine_reference_phones",
                        lambda phones: ["ʤ", *phones[2:]])
    assert web_app.word_phones("jump") == ("ʤ", "ʌ", "m")


def test_without_espeak_words_have_no_phones_and_the_page_still_loads(
    db_engine, demo_client, fresh_phones, monkeypatch,
):
    from eris import utils

    def no_espeak(word):
        raise FileNotFoundError("espeak-ng")

    monkeypatch.setattr(utils, "espeak_word_phones", no_espeak)
    assert web_app.word_phones("rat") is None
    seed_demo_child(db_engine)
    response = demo_client.get("/demo/segments.json")
    assert response.status_code == 200
    assert all(token["phones"] is None
               for seg in response.json()["segments"] for token in seg["tokens"])


def test_without_a_demo_child_segments_json_says_how_to_start(db_engine, demo_client):
    response = demo_client.get("/demo/segments.json")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "demo_not_seeded"
    assert "--web" in response.json()["detail"]["message"]


# --- the page and its assets ----------------------------------------------------------------


def _normalised(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text)).strip()


def test_the_page_carries_the_illustrations_cc_by_credit():
    demo = TestClient(create_demo_app())
    page = demo.get("/demo/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    html = _normalised(page.text)

    lines = (ASSETS / "PASS_001_attribution.txt").read_text(encoding="utf-8").splitlines()
    start = lines.index("Attribution Text (required, CC BY 4.0):") + 1
    credit = _normalised(" ".join(lines[start:lines.index("", start)]))
    assert credit in html
    for line in lines:
        if line.startswith(("Source:", "License details:")):
            assert f'href="{line.split(": ", 1)[1]}"' in page.text
    assert 'src="static/assets/PASS_001_illustration.webp"' in page.text


def test_the_page_its_scripts_and_the_illustration_are_served():
    demo = TestClient(create_demo_app())
    image = demo.get("/demo/static/assets/PASS_001_illustration.webp")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/webp"
    assert image.content == (ASSETS / "PASS_001_illustration.webp").read_bytes()
    assert image.content[:4] == b"RIFF" and image.content[8:12] == b"WEBP"
    for script in ("app.js", "session.js", "display.js"):
        response = demo.get(f"/demo/static/{script}")
        assert response.status_code == 200, script
        assert "javascript" in response.headers["content-type"], script
    assert demo.get("/demo/static/style.css").status_code == 200


def test_each_pages_own_illustration_is_served(db_engine, demo_client):
    """SCRUM-145: passage_library/images/, not just the one static cover asset, is reachable
    by the page - mounted under its own path so it can't be shadowed by /demo/static."""
    seed_demo_child(db_engine)
    segments = demo_client.get("/demo/segments.json").json()["segments"]
    image_file = segments[0]["image_file"]
    assert image_file == "images/PASS_001/page_01.png"
    response = demo_client.get(f"/demo/passage-library/{image_file}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == (PASSAGE_LIBRARY_DIR / image_file).read_bytes()


def test_the_production_app_is_untouched():
    app = create_app()
    assert not [p for p in app.openapi()["paths"] if p.startswith("/demo")]
    assert TestClient(app).get("/demo/").status_code == 404
    cors = [m for m in app.user_middleware if m.cls is CORSMiddleware]
    assert [m.kwargs["allow_origins"] for m in cors] == [list(get_settings().app_origins)]
    assert "demo" not in Path(create_app.__code__.co_filename).read_text(encoding="utf-8")


def test_the_page_holds_no_copy_of_the_script():
    """The scripted errors reach the page only through segments.json."""
    for path in WEB_DIR.glob("*.js"):
        source = path.read_text(encoding="utf-8")
        for seg in build_segments(load_passage()):
            for error in seg.candidate_errors:
                assert error.get("observed", "\0") not in source, (path.name, error)


# --- the page's own logic, under node ---------------------------------------------------------


def test_marked_letters_are_the_classifiers_reversal_letters():
    """letter_anchoring marks, and is spread onto, words with these letters (display.js);
    they must be the letters eris/classifier.py treats as visual reversals."""
    from eris.classifier import VISUAL_REVERSAL_LETTER_PAIRS

    source = (WEB_DIR / "display.js").read_text(encoding="utf-8")
    found = re.search(r"const CONFUSABLE = new Set\(\[([^\]]*)\]\)", source)
    assert found, "CONFUSABLE not found in display.js"
    page_letters = set(re.findall(r'"(\w)"', found.group(1)))
    assert page_letters == {letter for pair in VISUAL_REVERSAL_LETTER_PAIRS for letter in pair}


def test_the_pages_session_logic_and_drawing_helpers():
    node = shutil.which("node")
    if node is None:
        message = "node is not installed; the page's JavaScript tests did not run."
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    test_file = WEB_DIR / "session.test.mjs"
    # The reporter is pinned: Node's default output differs between versions ("# fail 0"
    # here, "ℹ fail 0" on newer runners), and only the summary below is read from it.
    result = subprocess.run(
        [node, "--test", "--test-reporter=tap", str(test_file)],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    # Pass/fail is node's exit code: any failing test makes it non-zero.
    assert result.returncode == 0, result.stdout + result.stderr
    # Exit code 0 also when nothing ran - and a file with no tests is reported as one passing
    # test - so node must have run exactly the tests the file declares.
    declared = len(re.findall(r"^test\(", test_file.read_text(encoding="utf-8"), re.MULTILINE))
    ran = re.search(r"^# tests (\d+)$", result.stdout, re.MULTILINE)
    assert declared > 0 and ran and int(ran.group(1)) == declared, result.stdout


# --- --web: a fresh, seeded database and the page's calls give the terminal sequence ---------


def test_web_mode_serves_a_fresh_seeded_demo_matching_the_terminal_run(demo_url):
    terminal = run_demo(demo_url, free_port(), out=lambda _: None)

    with web_demo(demo_url, free_port()) as base_url:
        with urllib.request.urlopen(f"{base_url}/demo/segments.json") as response:
            payload = json.load(response)
        with urllib.request.urlopen(f"{base_url}/demo/") as response:
            assert response.status == 200
        # What app.js does, call for call: start, each segment as segments.json gives it,
        # close.
        api = Api(base_url)
        started = api.expect("/reading-sessions", 201, {"child_id": payload["child_id"]})
        assert started["learner_state_source"] == "assessment"  # freshly seeded
        session_id = started["reading_session_id"]
        shown = [
            (seg["segment_id"],
             [(i["error_type"], i["intervention_id"], i["word"])
              for i in api.expect(f"/reading-sessions/{session_id}/segments", 200,
                                  {"segment_id": seg["segment_id"],
                                   "candidate_errors": seg["candidate_errors"]})
              ["interventions"]])
            for seg in payload["segments"]
        ]
        closed = api.expect(f"/reading-sessions/{session_id}/close", 200)

    assert shown == terminal.sequence()
    assert closed["interventions_shown"] == terminal.closed["interventions_shown"]


@pytest.mark.parametrize("name", ["eris", "eris_test"])
def test_web_mode_never_wipes_a_database_without_demo_in_its_name(name):
    with pytest.raises(ValueError, match="must contain 'demo'"):
        with web_demo(f"postgresql+psycopg://eris:x@127.0.0.1:1/{name}", free_port()):
            pass


def test_web_and_keep_serving_are_separate_modes(capsys):
    with pytest.raises(SystemExit):
        main(["--web", "--keep-serving"])
    assert "not allowed with" in capsys.readouterr().err
