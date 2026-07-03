from __future__ import annotations

import logging
from pathlib import Path

from app.common.paths import logs_dir


class LogService:
    def __init__(self) -> None:
        self._logger = logging.getLogger("auto-chrm-py")
        if not self._logger.handlers:
            logs_dir().mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(logs_dir() / "app.log", encoding="utf-8")
            formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s")
            handler.setFormatter(formatter)
            self._logger.addHandler(handler)
            self._logger.setLevel(logging.INFO)

    def get_logger(self) -> logging.Logger:
        return self._logger
