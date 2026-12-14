"""1A plays recorded sound clips, not the browser voice: the served prompt lists them, the backend
serves them, and seeding refuses a 1A item whose sounds have no recording."""
import pytest
from fastapi.testclient import TestClient

from app.assessment import sound_clips
from app.assessment.service import _item_payload
from app.assessment.sound_clips import SOUND_CLIPS, clip_url, missing_clips
from app.config import get_config
from app.db.models import Item
from app.main import create_app
from app.seed.validate import load_seed_data, validate_seed


def _1a_sounds() -> list[str]:
    """The sounds of the 1A items that are served ("reserve" items never are)."""
    items, _ = load_seed_data()
    return sorted({s for i in items if i["task_code"] == "1A" and i["pool"] != "reserve"
                   for s in i["prompt_json"]["sounds"]})


def test_a_clip_url_is_the_sound_under_item_sounds():
    assert clip_url("m") == "/item-sounds/m.wav"


def test_missing_clips_names_the_sounds_with_no_file(tmp_path):
    (tmp_path / "m.wav").write_bytes(b"RIFF")
    assert missing_clips(["m", "a", "n"], tmp_path) == ["a", "n"]


def test_a_served_1a_item_lists_its_clips_in_order():
    item = Item(task_code="1A", prompt_json={
        "response_type": "speech", "instruction": "Listen to the sounds. Then say the word.",
        "sounds": ["m", "a", "n"], "tts_text": "mmm... aah... nnn"})
    _, prompt, _ = _item_payload(item)
    assert prompt["audio"]["clips"] == ["/item-sounds/m.wav", "/item-sounds/a.wav",
                                        "/item-sounds/n.wav"]


@pytest.mark.parametrize("prompt_json", [
    {"response_type": "speech", "instruction": "Read this word out loud.", "word": "hot"},
    {"response_type": "speech", "instruction": "What sound does this make?", "grapheme": "sh"},
])
def test_an_item_with_no_sounds_has_no_clips(prompt_json):
    _, prompt, _ = _item_payload(Item(task_code="1D", prompt_json=prompt_json))
    assert "clips" not in prompt.get("audio", {})


def test_a_1a_sound_with_no_recording_is_refused(tmp_path, monkeypatch):
    """With no clip the app would have nothing to play, and the child nothing to blend."""
    sounds = _1a_sounds()
    for sound in sounds[1:]:
        (tmp_path / f"{sound}.wav").write_bytes(b"RIFF")
    monkeypatch.setattr(sound_clips, "SOUND_CLIPS", tmp_path)
    items, passages = load_seed_data()
    problems = validate_seed(items, passages, get_config())
    assert any(f"no recording for sound {sounds[0]!r}" in p for p in problems), problems


def test_every_1a_sound_has_a_recording():
    assert _1a_sounds() == ["a", "i", "m", "n", "s", "t"]
    assert missing_clips(_1a_sounds()) == []


def test_the_clips_are_served_as_wav():
    with TestClient(create_app()) as client:
        for sound in _1a_sounds():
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
