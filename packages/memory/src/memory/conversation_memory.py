from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any


class ConversationMemory:
    """Small, durable transcript store; failed provider replies are not context."""

    _FAILED_REPLY_MARKERS = (
        "no pude generar la respuesta conversacional",
        "no pude generar una respuesta conversacional",
        "la conversación anterior falló en generar una respuesta",
    )

    def __init__(self, db_path: str | Path | None = None, max_turns: int = 24) -> None:
        self._lock = threading.RLock()
        self._max_turns = max(2, int(max_turns))
        self._connection: sqlite3.Connection | None = None
        if db_path is not None:
            path = Path(db_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = sqlite3.connect(str(path), timeout=10.0, check_same_thread=False)
            self._connection.row_factory = sqlite3.Row
            self._connection.execute(
                """CREATE TABLE IF NOT EXISTS conversation_turns (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                    content TEXT NOT NULL,
                    metadata TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            self._connection.commit()

    def add(self, role: str, content: str, metadata: dict[str, Any] | None = None) -> None:
        if role not in {"user", "assistant"}:
            raise ValueError("role must be user or assistant")
        clean = str(content or "").strip()
        if not clean:
            return
        if self._connection is None:
            return
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO conversation_turns(role, content, metadata) VALUES (?, ?, ?)",
                (role, clean[:12000], json.dumps(metadata or {}, ensure_ascii=False, default=str)),
            )
            self._connection.execute(
                "DELETE FROM conversation_turns WHERE sequence NOT IN "
                "(SELECT sequence FROM conversation_turns ORDER BY sequence DESC LIMIT ?)",
                (self._max_turns,),
            )

    @classmethod
    def _is_valid_context_turn(cls, row: sqlite3.Row) -> bool:
        if row["role"] != "assistant":
            return True

        content = str(row["content"] or "").strip().casefold()
        if any(marker in content for marker in cls._FAILED_REPLY_MARKERS):
            return False

        try:
            metadata = json.loads(row["metadata"] or "{}")
        except (TypeError, ValueError):
            metadata = {}

        if not isinstance(metadata, dict):
            return True

        provider = str(metadata.get("provider", "")).strip().casefold()
        if provider in {"unavailable", "error", "failed"}:
            return False
        if metadata.get("success") is False:
            return False
        if str(metadata.get("status", "")).strip().casefold() in {"error", "failed", "unavailable"}:
            return False
        return True

    def recent(self, limit: int = 12) -> list[dict[str, str]]:
        if self._connection is None or limit <= 0:
            return []
        with self._lock:
            rows = self._connection.execute(
                "SELECT role, content, metadata FROM conversation_turns "
                "ORDER BY sequence DESC LIMIT ?",
                (min(int(limit), self._max_turns),),
            ).fetchall()
        valid_rows = [row for row in reversed(rows) if self._is_valid_context_turn(row)]
        return [{"role": row["role"], "content": row["content"]} for row in valid_rows][-int(limit):]

    def close(self) -> None:
        if self._connection is not None:
            with self._lock:
                self._connection.close()
                self._connection = None
