from __future__ import annotations

from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def app_dir() -> Path:
    return project_root() / "app"


def config_dir() -> Path:
    return project_root() / "config"


def data_dir() -> Path:
    return project_root() / "data"


def profiles_dir() -> Path:
    return data_dir() / "profiles"


def logs_dir() -> Path:
    return project_root() / "log"


def reports_dir() -> Path:
    return data_dir() / "reports"


def cache_dir() -> Path:
    return data_dir() / "cache"


def scripts_dir() -> Path:
    return project_root() / "scripts"


def app_config_path() -> Path:
    return config_dir() / "app_config.json"


def script_catalog_path() -> Path:
    return config_dir() / "script_catalog.json"


def env_custom_data_path() -> Path:
    return data_dir() / "env_custom_data.json"


def smart_chat_data_path() -> Path:
    return data_dir() / "smart_chat_data.json"


def referral_links_path() -> Path:
    return data_dir() / "referral_links.json"


def profile_index_path() -> Path:
    return profiles_dir() / "index.json"


def ensure_project_dirs() -> None:
    for path in (
        config_dir(),
        data_dir(),
        profiles_dir(),
        logs_dir(),
        reports_dir(),
        cache_dir(),
        scripts_dir(),
    ):
        path.mkdir(parents=True, exist_ok=True)
