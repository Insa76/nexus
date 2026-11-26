from __future__ import annotations

from pathlib import Path
from rules.models import Rule
from shared.sqlite_dataclass_store import SQLiteDataclassStore


class RuleStore:
    """SQLite-backed repository for assistant rules."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(Rule, "assistant_rules", db_path)

    def add(self, rule: Rule) -> Rule: return self._store.add(rule)
    def get(self, rule_id: str) -> Rule | None: return self._store.get(rule_id)
    def list(self) -> list[Rule]: return self._store.list()
    def update(self, rule: Rule) -> Rule: return self._store.update(rule)
    def remove(self, rule_id: str) -> Rule | None: return self._store.remove(rule_id)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()