"""ASM-12: the laptop run script (scripts/assessment_live_run.py), driven end to end against
the test database. The scripted worker stands in for the models and the microphone; on the
laptop the real worker answers instead. Your keyboard answers come from a scenario script.
"""
import importlib.util
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from app.seed.loader import load_seed
from app.seed.validate import load_seed_data
from tests.test_api_sessions import _client, _new_child, sim
from tests.test_migrations import TEST_DATABASE_URL

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "assessment_live_run.py"
_spec = importlib.util.spec_from_file_location("assessment_live_run", _SCRIPT)
live = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(live)


class ScriptedLaptop:
    """The backend over a TestClient, with you and the microphone scripted: before each listen
    the scripted worker gets this item's next answer, and each tap prompt is answered from the
    same scenario script (c right, w wrong, n silence or no tap)."""

    def __init__(self, client: TestClient, script: dict) -> None:
        self.client, self.key = client, sim.AnswerKey()
        self.queues = {task: list(answers) for task, answers in script.items()}
        self.step: dict | None = None

    def _remember(self, reply) -> None:
        if isinstance(reply, dict):
            step = reply.get("step") or reply.get("next") or (reply if "kind" in reply else None)
            if step:
                self.step = step

    def _token(self):
        name = sim._queue_name(self.step)
        queue = self.queues.get(name)
        if not queue and name in ("MIC", "PRACTICE"):
            return "c"  # as in the simulator: right once the script runs out
        return queue.pop(0)

    def call(self, method: str, path: str, body: dict | None = None):
        if path.endswith(("/listen", "/mic-check")):
            self.client.speech.queue.append(self._token())
        got = self.client.request(method, path, json=body)
        reply = got.json() if got.content else None
        if got.status_code >= 400:
            raise live.ApiError(got.status_code, reply)
        self._remember(reply)
        return reply

    def ask(self, prompt: str) -> str:
        if "Your tap" not in prompt and "How many sounds" not in prompt:
            return ""  # "press Enter, wait for SPEAK NOW, then speak"
        body = sim._answer(self._token(), self.step["item"], self.key)
        return str(body.get("chosen_option", ""))


@pytest.fixture
def bank(db_engine: Engine) -> Engine:
    items, passages = load_seed_data()
    load_seed(db_engine, items, passages)
    return db_engine


def _run(bank: Engine, goal: str, script: dict, reading: bool = True, start_at=1):
    child = _new_child(bank)
    lines: list[str] = []
    with _client(bank) as client:
        laptop = ScriptedLaptop(client, script)
        log = live.RunLog(goal=goal, child_id=child, started_at="2026-12-05T10:00:00+00:00")
        right = live.answered_right(laptop, TEST_DATABASE_URL, goal) if start_at > 1 else None
        driver = live.Driver(api=laptop, ask=laptop.ask, out=lines.append, goal=goal, log=log,
                             answer_right=right, start_at=start_at)
        driver.run(child)
        driver.after(child, reading)
    log.answers = live.stored_answers(TEST_DATABASE_URL, log.session_id)
    return log, lines


def test_a_run_stopping_at_stage_2_with_a_move_closer_and_a_reading_session(bank):
    script = dict(sim.SCENARIOS["stage2_fail"])
    script["1D"] = "n" + script["1D"]  # silent once on the first word: move closer, then answer
    log, lines = _run(bank, "s2", script)

    d = log.decision
    assert (d["reading_profile"], d["failed_stage"]) == ("developing_decoder", 2)
    assert log.problems == []
    assert [e.task for e in log.events if e.kind == "move_closer"] == ["1D"]
    assert set(log.stage_seconds) == {0, 1, 2}
    assert log.learner_profile["reading_profile"] == "developing_decoder"
    assert log.reading["learner_state_source"] == "assessment"
    assert log.reading["reading_environment"] == log.learner_profile["reading_environment"]
    # The stored answers: what was heard, and the second silence of a word is wrong.
    assert any(a["task"] == "1D" and a["heard"] == "" for a in log.answers) is False
    assert {a["task"] for a in log.answers} >= {"MIC", "1A", "1B", "2A"}
    md = live.render_markdown(log)
    assert "Level reached: **developing_decoder**" in md and "Problems found" in md
    assert any("answer WRONG" in line for line in lines)


def test_two_silences_store_a_no_response_answer(bank):
    script = dict(sim.SCENARIOS["stage1_fail"])
    script["1D"] = "nn" + script["1D"][1:]  # the first word: silent twice
    log, _ = _run(bank, "s1", script, reading=False)
    words = [a for a in log.answers if a["task"] == "1D" and "(" not in a["note"]]
    assert any("(practice" in a["note"] for a in log.answers)
    first_word = words[0]
    assert (first_word["correct"], first_word["note"]) == (False, "no_response")
    assert sum(e.kind == "move_closer" for e in log.events) == 1


def test_a_run_that_misses_its_goal_is_reported(bank):
    log, _ = _run(bank, "s3", sim.SCENARIOS["independent_good"], reading=False)
    assert log.problems and "expected to stop at stage 3" in log.problems[0]


def test_the_goal_hints():
    assert live.hint(2, 1) == live.RIGHT[1]
    assert live.hint(2, 2) == live.WRONG[2]
    assert live.hint(4, 3, "S3") == live.WRONG[4]  # Stage 4 is judged on the Stage 3 reading
    assert live.hint(None, 5) == live.RIGHT[5]


@pytest.mark.parametrize(("options", "typed", "sent"), [
    (["m", "n", "s"], "2", "n"),
    (["m", "n", "s"], "s", "s"),
    ([{"id": "a", "text": "storms"}], "B", "b"),
    (None, "3", "3"),
    (["m"], "  ", None),
])
def test_what_a_tap_sends(options, typed, sent):
    assert live.tap_value({"options": options}, typed) == sent


def test_new_audio_files_are_found(tmp_path):
    old = tmp_path / "old.wav"
    old.write_bytes(b"x")
    os.utime(old, (1, 1))
    since = 1000.0
    (tmp_path / "deep").mkdir()
    (tmp_path / "deep" / "new.flac").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("x")
    assert live.audio_files_since([tmp_path], since) == [str(tmp_path / "deep" / "new.flac")]


def test_speak_now_is_shown_while_the_listen_is_still_open():
    lines: list[str] = []
    log = live.RunLog(goal="s5", child_id=1, started_at="x")
    driver = live.Driver(api=None, ask=lambda _: "", out=lines.append, goal="s5", log=log,
                         speak_delay_s=0.01)
    reply, _ = driver._listening(lambda: (live.time.sleep(0.2), "stored")[1])
    assert reply == "stored" and lines == ["  >>> SPEAK NOW"]
    with pytest.raises(live.ApiError):
        driver._listening(lambda: (_ for _ in ()).throw(live.ApiError(503, {})))


@pytest.mark.parametrize(("start_at", "heard"), [
    (2, {"2A", "2B", "2C", "2D", "2E"}),
    (3, {"S3"}),
])
def test_start_at_answers_the_earlier_stages_right(bank, start_at, heard):
    script = {"2A": "ccc", "2B": "ccc", "2C": "ccc", "2D": "ccc", "2E": "wwww",
              "S3": [sim.passage(50, 100, wpm=90)]}
    goal = "s2" if start_at == 2 else "s3"
    log, _ = _run(bank, goal, script, reading=False, start_at=start_at)
    assert log.decision["failed_stage"] == start_at and log.skipped_stages == start_at
    early = [a for a in log.answers if a["stage"] < start_at]
    assert early and all(a["correct"] for a in early)
    # Only the stages from start_at on reached the (scripted) worker as a listen.
    assert {e.task for e in log.events if e.kind == "listen"} == heard
    assert f"(--start-at {start_at})" in live.render_markdown(log)


@pytest.mark.parametrize(("goal", "profile"), [
    ("s4", "growing_fluency"),
    ("s5", "independent_reader"),
])
def test_start_at_4_scripts_the_passage_for_the_goal(bank, goal, profile):
    log, _ = _run(bank, goal, {"S5": "cccc"}, reading=False, start_at=4)
    assert log.decision["reading_profile"] == profile and log.problems == []
    assert not [e for e in log.events if e.kind == "listen"]  # nothing went to the microphone
    taps = {e.task for e in log.events if e.kind == "tap"}
    assert taps == ({"S5"} if goal == "s5" else set())


def test_the_test_suites_temp_files_are_not_reported(tmp_path):
    (tmp_path / "pytest-of-someone" / "t0").mkdir(parents=True)
    (tmp_path / "pytest-of-someone" / "t0" / "new.flac").write_bytes(b"x")
    assert live.audio_files_since([tmp_path], 0.0) == []
