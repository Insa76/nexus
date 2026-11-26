
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from memory.episode import Episode
from memory.working_memory import WorkingMemory


class EpisodeMemory:
    """Episodic memory with optional SQLite persistence.

    WorkingMemory remains the short-lived session buffer. When ``db_path`` is
    supplied, verified episodes are also written to a durable SQLite table so
    they survive application restarts. The in-memory mode is retained for
    isolated tests and lightweight callers.
    """

    _ENTRY_TYPE = "episode"

    def __init__(
        self,
        memory: WorkingMemory,
        db_path: str | Path | None = None,
    ) -> None:
        self._memory = memory
        self._lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None
        self._is_durable = db_path is not None and str(db_path) != ":memory:"

        if self._is_durable:
            path = Path(db_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            connection_path = str(path)
        else:
            connection_path = ":memory:" if db_path is not None else None

        if connection_path is not None:
            self._connection = sqlite3.connect(
                connection_path,
                timeout=10.0,
                check_same_thread=False,
            )
            self._connection.row_factory = sqlite3.Row

            if connection_path != ":memory:":
                self._connection.execute("PRAGMA journal_mode=WAL")

            self._connection.execute(
                """CREATE TABLE IF NOT EXISTS episodic_memory (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    action TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    payload TEXT NOT NULL
                )"""
            )

            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_episodic_action "
                "ON episodic_memory(action, sequence DESC)"
            )
            self._connection.commit()

    def add(self, episode: Episode) -> Episode:
        """Persist an episode and add it to the current session buffer."""
        if self._connection is not None:
            payload = json.dumps(
                episode.model_dump(mode="json"),
                ensure_ascii=False,
                separators=(",", ":"),
            )

            with self._lock, self._connection:
                self._connection.execute(
                    "INSERT INTO episodic_memory"
                    "(timestamp, action, success, payload) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        episode.timestamp.isoformat(),
                        episode.action,
                        int(episode.success),
                        payload,
                    ),
                )

        self._memory.add(
            self._ENTRY_TYPE,
            episode.model_dump(mode="json"),
        )

        return episode

    def recent(self, limit: int = 10) -> list[Episode]:
        """Return recent episodes in chronological order (oldest first)."""
        if limit <= 0:
            return []

        if self._connection is not None:
            with self._lock:
                rows = self._connection.execute(
                    "SELECT payload FROM episodic_memory "
                    "ORDER BY sequence DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()

            return [
                Episode.model_validate(json.loads(row["payload"]))
                for row in reversed(rows)
            ]

        entries = self._memory.find(self._ENTRY_TYPE)[-limit:]

        return [
            Episode.model_validate(entry.data)
            for entry in entries
        ]

    def last(self) -> Episode | None:
        episodes = self.recent(limit=1)
        return episodes[0] if episodes else None

    def previous(self) -> Episode | None:
        if self._connection is not None:
            with self._lock:
                row = self._connection.execute(
                    "SELECT payload FROM episodic_memory "
                    "ORDER BY sequence DESC LIMIT 1 OFFSET 1"
                ).fetchone()

            return (
                Episode.model_validate(json.loads(row["payload"]))
                if row
                else None
            )

        entries = self._memory.find(self._ENTRY_TYPE)

        if len(entries) < 2:
            return None

        return Episode.model_validate(entries[-2].data)

    def find_by_action(
        self,
        action: str,
        limit: int = 1,
    ) -> list[Episode]:
        """Find successful episodes for an action, newest first."""
        normalized_action = (
            action.strip()
            if isinstance(action, str)
            else ""
        )

        if not normalized_action or limit <= 0:
            return []

        if self._connection is not None:
            with self._lock:
                rows = self._connection.execute(
                    """SELECT payload FROM episodic_memory
                       WHERE action=? AND success=1
                       ORDER BY sequence DESC LIMIT ?""",
                    (normalized_action, int(limit)),
                ).fetchall()

            return [
                Episode.model_validate(json.loads(row["payload"]))
                for row in rows
            ]

        matches: list[Episode] = []

        for entry in reversed(
            self._memory.find(self._ENTRY_TYPE)
        ):
            try:
                episode = Episode.model_validate(entry.data)
            except Exception:
                continue

            if (
                episode.success
                and episode.action == normalized_action
            ):
                matches.append(episode)

                if len(matches) >= limit:
                    break

        return matches

    def find_latest_by_action(
        self,
        action: str,
    ) -> Episode | None:
        matches = self.find_by_action(action, limit=1)
        return matches[0] if matches else None

    def find_parameter(
        self,
        action: str,
        parameter: str,
    ) -> Any | None:
        if not parameter:
            return None

        episode = self.find_latest_by_action(action)

        if (
            episode is None
            or not isinstance(episode.parameters, dict)
        ):
            return None

        return episode.parameters.get(parameter)

    def count(self) -> int:
        if self._connection is not None:
            with self._lock:
                row = self._connection.execute(
                    "SELECT COUNT(*) AS total "
                    "FROM episodic_memory"
                ).fetchone()

            return int(row["total"])

        return len(self._memory.find(self._ENTRY_TYPE))

    def clear(self) -> None:
        """Clear episodic records only; leave other working-memory entries intact."""
        if self._connection is not None:
            with self._lock, self._connection:
                self._connection.execute(
                    "DELETE FROM episodic_memory"
                )
                self._connection.execute(
                    "DELETE FROM sqlite_sequence "
                    "WHERE name='episodic_memory'"
                )

        episode_ids = {
            entry.id
            for entry in self._memory.find(self._ENTRY_TYPE)
        }

        self._memory._entries = [
            entry
            for entry in self._memory.all()
            if entry.id not in episode_ids
        ]

    @property
    def is_persistent(self) -> bool:
        return self._is_durable

    def close(self) -> None:
        if self._connection is not None:
            with self._lock:
                self._connection.close()
                self._connection = None
