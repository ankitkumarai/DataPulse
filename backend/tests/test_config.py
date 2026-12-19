"""Configuration defaults, overrides, and startup validation."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.core.config import PROJECT_ROOT, Settings


def test_defaults() -> None:
    settings = Settings()
    assert settings.app_name == "DataForge-AI"
    assert settings.app_env == "development"
    assert settings.debug is False
    assert settings.api_host == "127.0.0.1"
    assert settings.api_port == 8000
    assert settings.max_upload_size_mb == 25
    assert settings.allowed_file_extensions == [".csv", ".xlsx"]
    assert settings.data_dir == PROJECT_ROOT / "data"
    assert settings.profile_top_n == 5


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "APP_NAME": "Test DataForge-AI",
        "APP_ENV": "test",
        "DEBUG": "true",
        "API_HOST": "0.0.0.0",
        "API_PORT": "9000",
        "MAX_UPLOAD_SIZE_MB": "10",
        "ALLOWED_FILE_EXTENSIONS": '[".csv"]',
        "DATA_DIR": "data/test-config",
        "PROFILE_TOP_N": "3",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    settings = Settings()
    assert settings.app_name == "Test DataForge-AI"
    assert settings.app_env == "test"
    assert settings.debug is True
    assert settings.api_host == "0.0.0.0"
    assert settings.api_port == 9000
    assert settings.max_upload_size_mb == 10
    assert settings.allowed_file_extensions == [".csv"]
    assert settings.data_dir == (PROJECT_ROOT / "data/test-config").resolve()
    assert settings.profile_top_n == 3


@pytest.mark.parametrize("value", ['[".xls"]', "[]", '[".csv", "../bad"]'])
def test_unsupported_configured_extensions(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ALLOWED_FILE_EXTENSIONS", value)
    with pytest.raises(ValidationError):
        Settings()


def test_environment_takes_precedence_over_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("APP_NAME=From file\nAPI_PORT=9001\n", encoding="utf-8")
    monkeypatch.setitem(Settings.model_config, "env_file", dotenv)
    monkeypatch.setenv("APP_NAME", "From environment")
    settings = Settings()
    assert settings.app_name == "From environment"
    assert settings.api_port == 9001


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("API_PORT", "0"),
        ("API_PORT", "65536"),
        ("MAX_UPLOAD_SIZE_MB", "0"),
        ("PROFILE_TOP_N", "0"),
        ("PROFILE_TOP_N", "21"),
    ],
)
def test_invalid_limits_fail_at_startup(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()
