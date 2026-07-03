from __future__ import annotations

from app.runtime.browser_runtime import BrowserRuntime
from app.runtime.profile_manager import ProfileManager


class EnvService:
    def __init__(self) -> None:
        self.profile_manager = ProfileManager()
        self.browser_runtime = BrowserRuntime()

    def list_profiles(self) -> list[dict]:
        return self.profile_manager.list_profiles()

    def create_profile(self, **kwargs) -> dict:
        return self.profile_manager.create_profile(**kwargs)

    def update_profile(self, profile_id: str, **kwargs) -> dict:
        return self.profile_manager.update_profile(profile_id, **kwargs)

    def delete_profiles(self, profile_ids: list[str]) -> None:
        for profile_id in profile_ids:
            try:
                self.browser_runtime.stop_profile(profile_id)
            except Exception:
                pass
        self.profile_manager.delete_profiles(profile_ids)

    def start_profile(self, profile_id: str, launch_args: dict | None = None) -> dict:
        return self.browser_runtime.start_profile(profile_id, launch_args=launch_args)

    def stop_profile(self, profile_id: str) -> dict:
        return self.browser_runtime.stop_profile(profile_id)

    def get_profile_runtime(self, profile_id: str) -> dict:
        return self.browser_runtime.get_profile_runtime(profile_id)

    def get_profile(self, profile_id: str) -> dict:
        return self.profile_manager.get_profile(profile_id)
