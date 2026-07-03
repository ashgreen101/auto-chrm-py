from __future__ import annotations

import ast
from pathlib import Path

from app.common.paths import script_catalog_path, scripts_dir
from app.common.runtime_utils import atomic_write_json, load_json


class ScriptRegistry:
    HIDDEN_MODULES = {
        "__init__",
        "log_message",
    }

    def load_catalog(self) -> dict:
        catalog = load_json(script_catalog_path(), {})
        if catalog:
            return catalog
        return self._scan_scripts()

    def save_catalog(self, payload: dict) -> None:
        atomic_write_json(script_catalog_path(), payload)

    def _scan_scripts(self) -> dict:
        catalog = {}
        for file in scripts_dir().glob("*.py"):
            if file.stem in self.HIDDEN_MODULES:
                continue
            module_name = file.stem
            if not self._is_syntax_valid(file):
                continue
            catalog[module_name] = {
                "display_name": module_name,
                "category": self._default_category(module_name),
                "enabled": True,
                "hidden_in_gui": False,
                "path": str(Path("scripts") / file.name),
            }
        return catalog

    @staticmethod
    def _default_category(module_name: str) -> str:
        if module_name.startswith("import_"):
            return "Wallet Import"
        if module_name.startswith("login_"):
            return "Login"
        return "Uncategorized"

    @staticmethod
    def _is_syntax_valid(path: Path) -> bool:
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            return True
        except Exception:
            return False
