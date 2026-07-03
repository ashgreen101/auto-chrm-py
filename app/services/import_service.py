from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from app.services.env_service import EnvService


class ImportService:
    CORE_COLUMNS = [
        "name",
        "group_name",
        "proxy_type",
        "proxy_host",
        "proxy_port",
        "proxy_user",
        "proxy_password",
        "extension_template",
        "fingerprint_template",
        "remark",
    ]

    def __init__(self, env_service: EnvService | None = None) -> None:
        self.env_service = env_service or EnvService()

    def import_profiles_from_xlsx(self, file_path: str) -> dict:
        workbook = load_workbook(filename=file_path)
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            return {"created": 0, "updated": 0}

        headers = [str(value).strip() if value is not None else "" for value in rows[0]]
        created = 0
        updated = 0

        for row in rows[1:]:
            row_dict = {headers[index]: row[index] for index in range(min(len(headers), len(row)))}
            name = str(row_dict.get("name") or "").strip()
            if not name:
                continue

            existing = next((item for item in self.env_service.list_profiles() if item["name"] == name), None)
            proxy = {
                "proxy_type": row_dict.get("proxy_type") or "",
                "host": row_dict.get("proxy_host") or "",
                "port": row_dict.get("proxy_port") or 0,
                "username": row_dict.get("proxy_user") or "",
                "password": row_dict.get("proxy_password") or "",
            }
            payload = {
                "name": name,
                "group_name": row_dict.get("group_name") or "default",
                "remark": row_dict.get("remark") or "",
                "proxy": proxy,
                "extension_template": row_dict.get("extension_template") or "metamask-only",
                "fingerprint_template": row_dict.get("fingerprint_template") or "default",
            }
            if existing:
                self.env_service.update_profile(existing["profile_id"], **payload)
                updated += 1
            else:
                self.env_service.create_profile(**payload)
                created += 1

        return {"created": created, "updated": updated}
