from __future__ import annotations

from pathlib import Path
from tasks.models import Task
from shared.sqlite_dataclass_store import SQLiteDataclassStore


class TaskStore:
    """SQLite-backed task repository; defaults to in-memory for isolated tests."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(Task, "assistant_tasks", db_path)

    def add(self, task: Task) -> Task:
        return self._store.add(task)

    def get(self, task_id: str) -> Task | None:
        return self._store.get(task_id)

    def list(self) -> list[Task]:
        return self._store.list()

    def update(self, task: Task) -> Task:
        return self._store.update(task)

    def remove(self, task_id: str) -> Task | None:
        return self._store.remove(task_id)

    def clear(self) -> None:
        self._store.clear()

    def count(self) -> int:
        return self._store.count()

    def close(self) -> None:
        self._store.close()