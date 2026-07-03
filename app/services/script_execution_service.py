from __future__ import annotations

import threading
from concurrent.futures import Future

from app.runtime.models import SessionRecord
from app.scheduler.session_manager import SessionManager
from app.scheduler.task_runner import TaskRunner
from app.scheduler.worker_pool import WorkerPool
from app.services.env_service import EnvService
from scripts.log_message import clear_script_context, set_env_id, set_env_name, set_script_name, set_wallet_password


class ScriptExecutionService:
    def __init__(
        self,
        env_service: EnvService | None = None,
        worker_pool: WorkerPool | None = None,
        session_manager: SessionManager | None = None,
        task_runner: TaskRunner | None = None,
    ) -> None:
        self.env_service = env_service or EnvService()
        self.worker_pool = worker_pool or WorkerPool(max_workers=4)
        self.session_manager = session_manager or SessionManager()
        self.task_runner = task_runner or TaskRunner()

    def run_script_for_profile(
        self,
        profile_id: str,
        script_name: str,
        wallet_password: str = "",
        launch_args: dict | None = None,
    ) -> Future:
        return self.worker_pool.submit(self._run_script_for_profile, profile_id, script_name, wallet_password, launch_args)

    def run_scripts_for_profile(
        self,
        profile_id: str,
        script_names: list[str],
        wallet_password: str = "",
        launch_args: dict | None = None,
    ) -> Future:
        return self.worker_pool.submit(self._run_scripts_for_profile, profile_id, script_names, wallet_password, launch_args)

    def _run_scripts_for_profile(
        self,
        profile_id: str,
        script_names: list[str],
        wallet_password: str,
        launch_args: dict | None = None,
    ) -> list[dict]:
        results = []
        started_by_task = False
        try:
            _, started_by_task = self._ensure_profile_started(profile_id, launch_args=launch_args)
        except Exception as exc:
            return [
                {
                    "script_name": script_name,
                    "ok": False,
                    "error": f"启动环境失败: {exc}",
                }
                for script_name in script_names
            ]

        try:
            for script_name in script_names:
                try:
                    result = self._run_script_for_profile(profile_id, script_name, wallet_password)
                except Exception as exc:
                    results.append(
                        {
                            "script_name": script_name,
                            "ok": False,
                            "error": str(exc),
                        }
                    )
                    continue
                results.append(
                    {
                        "script_name": script_name,
                        "ok": True,
                        "result": result,
                    }
                )
        finally:
            if started_by_task:
                try:
                    self.env_service.stop_profile(profile_id)
                except Exception as exc:
                    results.append(
                        {
                            "script_name": "关闭浏览器",
                            "ok": False,
                            "error": str(exc),
                        }
                    )
        return results

    def _run_script_for_profile(
        self,
        profile_id: str,
        script_name: str,
        wallet_password: str,
        launch_args: dict | None = None,
    ):
        stop_event = threading.Event()
        _, started_by_task = self._ensure_profile_started(profile_id, launch_args=launch_args)
        profile_bundle = self.env_service.get_profile(profile_id)
        runtime = self.env_service.get_profile_runtime(profile_id)
        if not runtime.get("running") or not runtime.get("ws_url"):
            raise RuntimeError(f"Profile {profile_id} is not running. Start it before executing scripts.")

        set_script_name(script_name)
        set_env_id(profile_id)
        set_env_name(profile_bundle["profile"].get("name", profile_id))
        set_wallet_password(wallet_password)
        self.session_manager.bind(
            SessionRecord(
                worker_id=0,
                profile_id=profile_id,
                pid=runtime.get("pid"),
                debug_port=runtime.get("debug_port"),
                ws_url=runtime.get("ws_url", ""),
                script_name=script_name,
            )
        )
        try:
            return self.task_runner.run_script(script_name, runtime["ws_url"], stop_event=stop_event)
        finally:
            self.session_manager.remove(profile_id)
            clear_script_context()
            if started_by_task:
                self.env_service.stop_profile(profile_id)

    def _ensure_profile_started(self, profile_id: str, launch_args: dict | None = None) -> tuple[dict, bool]:
        runtime = self.env_service.get_profile_runtime(profile_id)
        if runtime.get("running") and runtime.get("ws_url"):
            return runtime, False

        self.env_service.start_profile(profile_id, launch_args=launch_args)
        runtime = self.env_service.get_profile_runtime(profile_id)
        if not runtime.get("running") or not runtime.get("ws_url"):
            raise RuntimeError(f"Profile {profile_id} did not provide a valid ws_url after startup")
        return runtime, True
