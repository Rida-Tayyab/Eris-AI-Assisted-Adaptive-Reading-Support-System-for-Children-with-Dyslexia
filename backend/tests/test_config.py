from app.config import get_settings, load_config


def test_load_config_reads_assessment_config_json():
    cfg = load_config()
    assert "config_version" in cfg


def test_database_url_comes_from_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/x")
    assert get_settings().database_url == "postgresql+psycopg://u:p@db:5432/x"


# Settings removed when every answer became scored (ASM-2): nothing is unscorable, retried,
# repeated or replaced any more, so none of these may come back.
REMOVED_BY_ASM_2 = (
    "stage1.min_scorable_items",
    "stage1.max_stage_repeats_on_insufficient_data",
    "stage1.max_retries_per_item",
    "stage2.min_scorable_nonwords",
    "stage5.spare_questions",
    "stage5.spare_questions_note",
    "asr.min_confidence",
    "asr.max_transcript_words",  # every answer is judged by its last word, however long
)


# Settings removed when every stage got a fixed set of items (ASM-3): no check-again extras,
# spares or replacement passages are served any more.
REMOVED_BY_ASM_3 = (
    "stage1.extra_items_on_borderline",
    "stage1.extra_item_task",
    "stage2.extra_items_on_borderline",
    "stage2.spare_words_per_level",
    "stage2.spare_nonword_items",
    "stage3.extra_passages_on_borderline",
    "stage3.spare_passages",
    "stage3.max_passages_per_session",
    "stage4.extra_passages_on_borderline",
    "stage4.spare_passages",
)


def _has(cfg: dict, path: str) -> bool:
    node = cfg
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return False
        node = node[key]
    return True


def test_settings_for_unscorable_answers_are_gone():
    cfg = load_config()
    assert [p for p in REMOVED_BY_ASM_2 if _has(cfg, p)] == []
    assert set(cfg["provisional"]).isdisjoint(REMOVED_BY_ASM_2)


def test_every_provisional_setting_exists():
    cfg = load_config()
    assert [p for p in cfg["provisional"] if not _has(cfg, p)] == []


def test_asr_settings_still_in_use_are_kept():
    asr = load_config()["asr"]
    # filler_words: scoring. min_audio_ms, silence_rms: the audio pipeline's voice detection
    # (scoring no longer uses min_audio_ms: a short answer is judged like any other).
    assert {"filler_words", "min_audio_ms", "silence_rms"} <= set(asr)


def test_settings_for_extra_items_are_gone():
    cfg = load_config()
    assert [p for p in REMOVED_BY_ASM_3 if _has(cfg, p)] == []
    assert set(cfg["provisional"]).isdisjoint(REMOVED_BY_ASM_3)


def test_the_band_settings_are_kept():
    cfg = load_config()
    assert cfg["borderline"]["resolve_by"] == "lower_level"
    for stage in ("stage1", "stage2", "stage3", "stage4"):
        assert cfg[stage]["borderline_margin"] > 0


def test_app_origins_default_to_the_expo_dev_server(monkeypatch):
    monkeypatch.delenv("ERIS_APP_ORIGINS", raising=False)
    assert get_settings().app_origins == ("http://localhost:8081", "http://127.0.0.1:8081")


def test_app_origins_come_from_environment(monkeypatch):
    monkeypatch.setenv("ERIS_APP_ORIGINS", " https://app.example.com/ , http://10.0.0.5:8081 ")
    assert get_settings().app_origins == ("https://app.example.com", "http://10.0.0.5:8081")


def test_live_mic_settings_are_in_config():
    live = load_config()["live_mic"]
    assert {"sample_rate", "rms_threshold", "no_speech_timeout_s", "end_of_speech_silence_s",
            "max_item_s", "mic_check_s", "block_s", "passage_end_silence_s",
            "max_passage_s"} <= set(live)
    assert live["passage_end_silence_s"] == 5  # ASM-7
    assert live["no_speech_timeout_s"] == 5
    assert live["sample_rate"] == 16000  # what eris_assessment expects


def test_a_reading_session_waits_out_a_hesitation_before_ending_a_sentence():
    # The app ends a sentence's recording after reading_speech.end_silence_s of quiet. A pause
    # of asr.hesitation_onset_ms is a hesitation, to be recorded, so the wait must be longer.
    cfg = load_config()
    end_silence_ms = cfg["reading_speech"]["end_silence_s"] * 1000
    assert end_silence_ms > cfg["asr"]["hesitation_onset_ms"]
    assert cfg["reading_speech"]["end_silence_s"] == 5  # as live_mic.passage_end_silence_s
    assert "reading_speech.end_silence_s" in cfg["provisional"]
