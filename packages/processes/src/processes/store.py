from __future__ import annotations

from pathlib import Path
from processes.models import Process
from shared.sqlite_dataclass_store import SQLiteDataclassStore


class ProcessStore:
    """SQLite-backed repository for assistant processes."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(Process, "assistant_processes", db_path)

    def add(self, process: Process) -> Process: return self._store.add(process)
    def get(self, process_id: str) -> Process | None: return self._store.get(process_id)
    def list(self) -> list[Process]: return self._store.list()
    def update(self, process: Process) -> Process: return self._store.update(process)
    def remove(self, process_id: str) -> Process | None: return self._store.remove(process_id)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()