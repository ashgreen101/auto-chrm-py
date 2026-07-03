from __future__ import annotations

from app.services.config_service import ConfigService


class ExtensionManager:
    def __init__(self, config_service: ConfigService | None = None) -> None:
        self.config_service = config_service or ConfigService()

    def resolve_template(self, template_name: str) -> list[str]:
        app_config = self.config_service.load_app_config()
        templates = app_config.get("extension_templates", {})
        values = templates.get(template_name, [])
        return [str(item) for item in values if item]
