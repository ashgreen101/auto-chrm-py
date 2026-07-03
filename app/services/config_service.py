from __future__ import annotations

from app.common.paths import app_config_path
from app.common.runtime_utils import atomic_write_json, load_json


class ConfigService:
    def load_app_config(self) -> dict:
        return load_json(app_config_path(), {})

    def save_app_config(self, payload: dict) -> None:
        atomic_write_json(app_config_path(), payload)
