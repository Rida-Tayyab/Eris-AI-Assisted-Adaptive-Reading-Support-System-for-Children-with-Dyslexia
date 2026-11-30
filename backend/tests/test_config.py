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


def test_settings_still_used_by_scoring_are_kept():
    asr = load_config()["asr"]
    assert {"min_audio_ms", "max_transcript_words", "filler_words"} <= set(asr)
