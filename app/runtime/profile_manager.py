from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

from app.common.constants import (
    DEFAULT_EXTENSION_TEMPLATE,
    DEFAULT_FINGERPRINT_TEMPLATE,
    DEFAULT_GROUP_NAME,
    PROFILE_INDEX_SCHEMA_VERSION,
)
from app.common.errors import DuplicateProfileNameError, ProfileNotFoundError
from app.common.paths import cache_dir, env_custom_data_path, profile_index_path, profiles_dir
from app.common.runtime_utils import atomic_write_json, load_json, now_iso
from app.runtime.fingerprint_manager import FingerprintManager
from app.runtime.proxy_manager import ProxyManager


class ProfileManager:
    def __init__(self) -> None:
        self._fingerprint_manager = FingerprintManager()
        self._proxy_manager = ProxyManager()

    def list_profiles(self) -> list[dict]:
        index = self._load_index()
        index = self._reconcile_local_profiles(index)
        return sorted(index["profiles"].values(), key=self._profile_sort_key)

    @staticmethod
    def _profile_sort_key(item: dict) -> tuple:
        name = str(item.get("name") or "")
        parts = re.split(r"(\d+)", name.lower())
        natural_name = tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts)
        return natural_name, str(item.get("profile_id") or "")

    def get_profile(self, profile_id: str) -> dict:
        profile_dir = self.get_profile_dir(profile_id)
        if not profile_dir.exists():
            raise ProfileNotFoundError(profile_id)
        return {
            "profile": load_json(profile_dir / "profile.json", {}),
            "proxy": load_json(profile_dir / "proxy.json", {}),
            "fingerprint": load_json(profile_dir / "fingerprint.json", {}),
            "runtime": load_json(profile_dir / "runtime.json", {}),
        }

    def get_profile_runtime(self, profile_id: str) -> dict:
        profile_dir = self.get_profile_dir(profile_id)
        if not profile_dir.exists():
            raise ProfileNotFoundError(profile_id)
        return load_json(profile_dir / "runtime.json", self._default_runtime_state())

    def create_profile(
        self,
        name: str,
        group_name: str = DEFAULT_GROUP_NAME,
        remark: str = "",
        proxy: dict | None = None,
        fingerprint_overrides: dict | None = None,
        extension_template: str = DEFAULT_EXTENSION_TEMPLATE,
        fingerprint_template: str = DEFAULT_FINGERPRINT_TEMPLATE,
    ) -> dict:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Profile name is required")
        if self._find_profile_by_name(clean_name):
            raise DuplicateProfileNameError(clean_name)

        profile_id = f"pf_{uuid.uuid4().hex[:8]}"
        profile_dir = self.get_profile_dir(profile_id)
        (profile_dir / "user_data").mkdir(parents=True, exist_ok=True)
        (profile_dir / "extensions").mkdir(parents=True, exist_ok=True)

        profile_payload = {
            "profile_id": profile_id,
            "name": clean_name,
            "group_name": group_name or DEFAULT_GROUP_NAME,
            "remark": remark,
            "extension_template": extension_template,
            "fingerprint_template": fingerprint_template,
            "user_data_path": "",
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "status": "idle",
        }
        proxy_payload = self._proxy_manager.normalize(proxy)
        fingerprint_payload = self._fingerprint_manager.build_fingerprint(
            template_name=fingerprint_template,
            overrides=fingerprint_overrides,
        )

        atomic_write_json(profile_dir / "profile.json", profile_payload)
        atomic_write_json(profile_dir / "proxy.json", proxy_payload)
        atomic_write_json(profile_dir / "fingerprint.json", fingerprint_payload)
        atomic_write_json(profile_dir / "runtime.json", self._default_runtime_state())

        index = self._load_index()
        index["profiles"][profile_id] = {
            "profile_id": profile_id,
            "name": clean_name,
            "group_name": group_name or DEFAULT_GROUP_NAME,
            "remark": remark,
            "extension_template": extension_template,
            "fingerprint_template": fingerprint_template,
            "status": "idle",
        }
        self._save_index(index)
        return self.get_profile(profile_id)

    def update_profile(
        self,
        profile_id: str,
        *,
        name: str | None = None,
        group_name: str | None = None,
        remark: str | None = None,
        proxy: dict | None = None,
        extension_template: str | None = None,
        fingerprint_template: str | None = None,
    ) -> dict:
        payload = self.get_profile(profile_id)
        profile_data = payload["profile"]
        old_name = profile_data["name"]
        next_name = (name or old_name).strip()
        if next_name != old_name and self._find_profile_by_name(next_name):
            raise DuplicateProfileNameError(next_name)

        profile_data["name"] = next_name
        if group_name is not None:
            profile_data["group_name"] = group_name or DEFAULT_GROUP_NAME
        if remark is not None:
            profile_data["remark"] = remark
        if extension_template is not None:
            profile_data["extension_template"] = extension_template
        if fingerprint_template is not None:
            profile_data["fingerprint_template"] = fingerprint_template
        profile_data["updated_at"] = now_iso()

        if proxy is not None:
            payload["proxy"] = self._proxy_manager.normalize(proxy)

        profile_dir = self.get_profile_dir(profile_id)
        atomic_write_json(profile_dir / "profile.json", profile_data)
        atomic_write_json(profile_dir / "proxy.json", payload["proxy"])

        index = self._load_index()
        index["profiles"][profile_id] = {
            "profile_id": profile_id,
            "name": profile_data["name"],
            "group_name": profile_data["group_name"],
            "remark": profile_data.get("remark", ""),
            "extension_template": profile_data["extension_template"],
            "fingerprint_template": profile_data["fingerprint_template"],
            "status": profile_data.get("status", "idle"),
        }
        self._save_index(index)
        return self.get_profile(profile_id)

    def delete_profiles(self, profile_ids: list[str]) -> None:
        index = self._load_index()
        for profile_id in profile_ids:
            profile_dir = self.get_profile_dir(profile_id)
            if profile_dir.exists():
                shutil.rmtree(profile_dir)
            index["profiles"].pop(profile_id, None)
        self._save_index(index)

    def save_runtime_state(self, profile_id: str, runtime_state: dict) -> None:
        profile_dir = self.get_profile_dir(profile_id)
        if not profile_dir.exists():
            raise ProfileNotFoundError(profile_id)
        atomic_write_json(profile_dir / "runtime.json", runtime_state)

    def set_profile_status(self, profile_id: str, status: str) -> None:
        index = self._load_index()
        if profile_id not in index["profiles"]:
            raise ProfileNotFoundError(profile_id)
        index["profiles"][profile_id]["status"] = status
        self._save_index(index)

        profile_data = self.get_profile(profile_id)["profile"]
        profile_data["status"] = status
        profile_data["updated_at"] = now_iso()
        atomic_write_json(self.get_profile_dir(profile_id) / "profile.json", profile_data)

    def get_profile_dir(self, profile_id: str) -> Path:
        return profiles_dir() / profile_id

    def _find_profile_by_name(self, name: str) -> dict | None:
        for profile in self.list_profiles():
            if profile["name"] == name:
                return profile
        return None

    def _load_index(self) -> dict:
        payload = load_json(
            profile_index_path(),
            {"schema_version": PROFILE_INDEX_SCHEMA_VERSION, "profiles": {}},
        )
        if not isinstance(payload, dict):
            payload = {"schema_version": PROFILE_INDEX_SCHEMA_VERSION, "profiles": {}}
        payload.setdefault("schema_version", PROFILE_INDEX_SCHEMA_VERSION)
        payload.setdefault("profiles", {})
        return payload

    def _save_index(self, index_payload: dict) -> None:
        index_payload["schema_version"] = PROFILE_INDEX_SCHEMA_VERSION
        atomic_write_json(profile_index_path(), index_payload)

    def _reconcile_local_profiles(self, index: dict) -> dict:
        changed = False
        changed = self._bootstrap_profiles_from_env_custom_data(index) or changed
        changed = self._bootstrap_profiles_from_cache_dirs(index) or changed

        profiles_root = profiles_dir()
        profiles_root.mkdir(parents=True, exist_ok=True)
        for profile_dir in sorted(profiles_root.iterdir()):
            if not profile_dir.is_dir():
                continue
            profile_id = profile_dir.name
            if profile_id.startswith("."):
                continue
            changed = self._ensure_profile_record(index, profile_id, profile_dir=profile_dir) or changed

        stale_ids = [
            profile_id
            for profile_id in index["profiles"]
            if not self.get_profile_dir(profile_id).exists()
        ]
        for profile_id in stale_ids:
            index["profiles"].pop(profile_id, None)
            changed = True

        if changed:
            self._save_index(index)
        return index

    def _bootstrap_profiles_from_env_custom_data(self, index: dict) -> bool:
        env_data = load_json(env_custom_data_path(), {})
        if not isinstance(env_data, dict):
            return False

        changed = False
        for env_id, custom in env_data.items():
            profile_id = self._clean_profile_id(str(env_id))
            if not profile_id or profile_id in index["profiles"]:
                continue
            profile_dir = self.get_profile_dir(profile_id)
            name = str(custom.get("env_name") or profile_id).strip() if isinstance(custom, dict) else profile_id
            changed = self._ensure_profile_record(index, profile_id, profile_dir=profile_dir, name=name) or changed
        return changed

    def _bootstrap_profiles_from_cache_dirs(self, index: dict) -> bool:
        root = cache_dir()
        if not root.exists():
            return False

        changed = False
        for user_data_dir in sorted(root.iterdir()):
            if not user_data_dir.is_dir() or user_data_dir.name.startswith("."):
                continue
            profile_id = self._clean_profile_id(user_data_dir.name)
            if not profile_id or profile_id in index["profiles"]:
                continue
            profile_dir = self.get_profile_dir(profile_id)
            changed = self._ensure_profile_record(
                index,
                profile_id,
                profile_dir=profile_dir,
                name=user_data_dir.name,
                user_data_path=str(user_data_dir.resolve()),
            ) or changed
        return changed

    def _ensure_profile_record(
        self,
        index: dict,
        profile_id: str,
        *,
        profile_dir: Path,
        name: str | None = None,
        user_data_path: str = "",
    ) -> bool:
        changed = False
        profile_dir.mkdir(parents=True, exist_ok=True)

        profile_data = load_json(profile_dir / "profile.json", {})
        if not isinstance(profile_data, dict):
            profile_data = {}
        if not profile_data:
            profile_data = self._default_profile_payload(profile_id, name or profile_id, user_data_path=user_data_path)
            atomic_write_json(profile_dir / "profile.json", profile_data)
            changed = True
        else:
            defaults = self._default_profile_payload(profile_id, name or profile_data.get("name") or profile_id)
            for key, value in defaults.items():
                if key not in profile_data:
                    profile_data[key] = value
                    changed = True
            if user_data_path and not profile_data.get("user_data_path"):
                profile_data["user_data_path"] = user_data_path
                changed = True
            if changed:
                profile_data["updated_at"] = now_iso()
                atomic_write_json(profile_dir / "profile.json", profile_data)

        if not profile_data.get("user_data_path"):
            (profile_dir / "user_data").mkdir(parents=True, exist_ok=True)
        (profile_dir / "extensions").mkdir(parents=True, exist_ok=True)

        if not (profile_dir / "proxy.json").exists():
            atomic_write_json(profile_dir / "proxy.json", self._proxy_manager.normalize(None))
            changed = True
        if not (profile_dir / "fingerprint.json").exists():
            atomic_write_json(
                profile_dir / "fingerprint.json",
                self._fingerprint_manager.build_fingerprint(profile_data.get("fingerprint_template")),
            )
            changed = True
        if not (profile_dir / "runtime.json").exists():
            atomic_write_json(profile_dir / "runtime.json", self._default_runtime_state())
            changed = True

        index_entry = {
            "profile_id": profile_id,
            "name": profile_data.get("name") or profile_id,
            "group_name": profile_data.get("group_name") or DEFAULT_GROUP_NAME,
            "remark": profile_data.get("remark", ""),
            "extension_template": profile_data.get("extension_template") or DEFAULT_EXTENSION_TEMPLATE,
            "fingerprint_template": profile_data.get("fingerprint_template") or DEFAULT_FINGERPRINT_TEMPLATE,
            "status": profile_data.get("status", "idle"),
        }
        if index["profiles"].get(profile_id) != index_entry:
            index["profiles"][profile_id] = index_entry
            changed = True
        return changed

    @staticmethod
    def _default_profile_payload(profile_id: str, name: str, *, user_data_path: str = "") -> dict:
        return {
            "profile_id": profile_id,
            "name": name,
            "group_name": DEFAULT_GROUP_NAME,
            "remark": "",
            "extension_template": DEFAULT_EXTENSION_TEMPLATE,
            "fingerprint_template": DEFAULT_FINGERPRINT_TEMPLATE,
            "user_data_path": user_data_path,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "status": "idle",
        }

    @staticmethod
    def _clean_profile_id(value: str) -> str:
        cleaned = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in value.strip())
        return cleaned[:64]

    @staticmethod
    def _default_runtime_state() -> dict:
        return {
            "pid": None,
            "debug_port": None,
            "ws_url": "",
            "last_start_time": None,
            "last_stop_time": None,
            "last_known_ip": None,
            "running": False,
        }
