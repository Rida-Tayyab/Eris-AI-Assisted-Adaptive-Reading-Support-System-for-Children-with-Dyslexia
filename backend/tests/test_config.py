from app.config import get_settings, load_config


def test_load_config_reads_assessment_config_json():
    cfg = load_config()
    assert "config_version" in cfg


def test_database_url_comes_from_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/x")
    assert get_settings().database_url == "postgresql+psycopg://u:p@db:5432/x"
