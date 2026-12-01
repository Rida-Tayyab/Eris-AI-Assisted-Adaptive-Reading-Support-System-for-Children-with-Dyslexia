from app.config import get_settings, load_config


def test_load_config_reads_assessment_config_json():
    cfg = load_config()
    assert "config_version" in cfg


def test_database_url_comes_from_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/x")
    assert get_settings().database_url == "postgresql+psycopg://u:p@db:5432/x"


def test_app_origins_default_to_the_expo_dev_server(monkeypatch):
    monkeypatch.delenv("ERIS_APP_ORIGINS", raising=False)
    assert get_settings().app_origins == ("http://localhost:8081", "http://127.0.0.1:8081")


def test_app_origins_come_from_environment(monkeypatch):
    monkeypatch.setenv("ERIS_APP_ORIGINS", " https://app.example.com/ , http://10.0.0.5:8081 ")
    assert get_settings().app_origins == ("https://app.example.com", "http://10.0.0.5:8081")
