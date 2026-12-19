"""Pin evaluation services to declared defaults, independent of developer overrides."""

from pathlib import Path

from backend.app.core.config import Settings


def evaluation_settings(directory: Path) -> Settings:
    defaults = {
        name: field.get_default(call_default_factory=True)
        for name, field in Settings.model_fields.items()
    }
    defaults["data_dir"] = directory
    return Settings(_env_file=None, **defaults)
