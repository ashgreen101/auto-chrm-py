from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ProfileSummary:
    profile_id: str
    name: str
    group_name: str = "default"
    remark: str = ""
    extension_template: str = "metamask-only"
    fingerprint_template: str = "default"
    status: str = "idle"


@dataclass
class StartProfileResult:
    profile_id: str
    pid: int | None
    debug_port: int | None
    ws_url: str


@dataclass
class SessionRecord:
    worker_id: int
    profile_id: str
    pid: int | None
    debug_port: int | None
    ws_url: str
    script_name: str | None = None
    extra: dict = field(default_factory=dict)
