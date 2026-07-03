from __future__ import annotations

import importlib
import threading


class TaskRunner:
    def run_script(self, module_name: str, ws_url: str, stop_event: threading.Event | None = None):
        module = importlib.import_module(f"scripts.{module_name}")
        entry_name = f"{module_name}_actions"
        entry = getattr(module, entry_name, None)
        if not callable(entry):
            raise ValueError(f"Script {module_name} is missing {entry_name}(ws_url, stop_event=None)")
        return entry(ws_url, stop_event=stop_event)
