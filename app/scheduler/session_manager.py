from __future__ import annotations

from threading import Lock

from app.runtime.models import SessionRecord


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, SessionRecord] = {}
        self._lock = Lock()

    def bind(self, session: SessionRecord) -> None:
        with self._lock:
            self._sessions[session.profile_id] = session

    def get(self, profile_id: str) -> SessionRecord | None:
        with self._lock:
            return self._sessions.get(profile_id)

    def remove(self, profile_id: str) -> None:
        with self._lock:
            self._sessions.pop(profile_id, None)

    def list_sessions(self) -> list[SessionRecord]:
        with self._lock:
            return list(self._sessions.values())
