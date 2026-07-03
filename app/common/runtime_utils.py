from __future__ import annotations

import json
import os
import platform
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import requests


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, ensure_ascii=False)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp_path, path)


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        return int(sock.getsockname()[1])


def wait_for_cdp(debug_port: int, timeout: float = 15.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{debug_port}/json/version"
    last_error = "CDP endpoint not ready"
    while time.time() < deadline:
        try:
            response = requests.get(url, timeout=1.5, proxies={"http": None, "https": None})
            response.raise_for_status()
            payload = response.json()
            if payload.get("webSocketDebuggerUrl"):
                return payload
        except Exception as exc:
            last_error = str(exc)
        time.sleep(0.4)
    raise RuntimeError(last_error)


def open_path(path: Path) -> None:
    system = platform.system()
    if system == "Windows":
        os.startfile(str(path))
    elif system == "Darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
