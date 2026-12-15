"""1A shows its sounds as letter tiles and plays nothing (config 1.15.0): the served prompt carries
the sounds and no clips, and seeding refuses a 1A item with no sounds. The recorded clips are
still served under /item-sounds, for when 1A plays its sounds again."""
import pytest
from fastapi.testclient import TestClient

from app.assessment.service import _item_payload
from app.assessment.sound_clips import SOUND_CLIPS, clip_url, missing_clips
from app.config import get_config
from app.db.models import Item
from app.main import create_app
from app.seed.validate import load_seed_data, validate_seed


def test_a_clip_url_is_the_sound_under_item_sounds():
    assert clip_url("m") == "/item-sounds/m.wav"


def test_missing_clips_names_the_sounds_with_no_file(tmp_path):
    (tmp_path / "m.wav").write_bytes(b"RIFF")
    assert missing_clips(["m", "a", "n"], tmp_path) == ["a", "n"]


def test_a_served_1a_item_shows_its_sounds_and_plays_nothing():
    item = Item(task_code="1A", prompt_json={
        "response_type": "speech", "instruction": "Look at the sounds. Then say the word.",
        "sounds": ["m", "a", "n"]})
    _, prompt, _ = _item_payload(item)
    assert prompt == {"instruction": "Look at the sounds. Then say the word.",
                      "sounds": ["m", "a", "n"]}


def test_every_served_1a_item_shows_sounds_and_has_no_spoken_cue():
    items, _ = load_seed_data()
    served = [i for i in items if i["task_code"] == "1A" and i["pool"] == "core"]
    assert [i["prompt_json"]["sounds"] for i in served] == [["m", "a", "n"], ["s", "i", "t"]]
    for item in served:
        _, prompt, _ = _item_payload(Item(task_code="1A", prompt_json=item["prompt_json"]))
        assert "audio" not in prompt, item["seed_key"]


def test_a_1a_item_with_no_sounds_is_refused():
    items, passages = load_seed_data()
    first_1a = next(i for i in items if i["task_code"] == "1A" and i["pool"] == "core")
    del first_1a["prompt_json"]["sounds"]
    problems = validate_seed(items, passages, get_config())
    assert any("1A needs the sounds it shows" in p for p in problems), problems


@pytest.mark.parametrize("prompt_json", [
    {"response_type": "speech", "instruction": "Read this word out loud.", "word": "hot"},
    {"response_type": "speech", "instruction": "What sound does this make?", "grapheme": "sh"},
])
def test_an_item_with_no_sounds_has_no_clips(prompt_json):
    _, prompt, _ = _item_payload(Item(task_code="1D", prompt_json=prompt_json))
    assert "clips" not in prompt.get("audio", {})


def test_the_clips_are_still_served_as_wav():
    with TestClient(create_app()) as client:
        for sound in ("m", "a", "n", "s", "i", "t"):
            reply = client.get(clip_url(sound))
            assert reply.status_code == 200, sound
            assert reply.headers["content-type"] in ("audio/wav", "audio/x-wav")
            assert reply.content[:4] == b"RIFF" and (SOUND_CLIPS / f"{sound}.wav").is_file()


def test_a_nonword_is_sent_without_its_say_like_hint():
    """2E's say_like ("rhymes with rib") would tell the child how to read the made-up word."""
    prompt_json = {"instruction": "Read this made-up word out loud.", "nonword": "zib",
                   "say_like": "rhymes with rib"}
    _, prompt, _ = _item_payload(Item(task_code="2E", prompt_json=prompt_json))
    assert prompt == {"instruction": "Read this made-up word out loud.", "nonword": "zib"}
