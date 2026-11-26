from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from types import UnionType
from typing import Any, TypeVar, Union, get_args, get_origin, get_type_hints

T = TypeVar("T")


def _encode(value: Any) -> Any:
    if isinstance(value, datetime):
        return {"__type__": "datetime", "value": value.isoformat()}
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return {field.name: _encode(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {str(key): _encode(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_encode(item) for item in value]
    return value


def _decode(value: Any, annotation: Any) -> Any:
    if value is None or annotation is Any:
        return value
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin in (UnionType, Union):
        for candidate in args:
            if candidate is type(None):
                continue
            try:
                return _decode(value, candidate)
            except (TypeError, ValueError, KeyError):
                continue
        return value
    if origin in (list,):
        subtype = args[0] if args else Any
        return [_decode(item, subtype) for item in value]
    if origin in (tuple,):
        subtype = args[0] if args else Any
        if len(args) > 1 and args[1] is not Ellipsis:
            return tuple(_decode(item, args[index]) for index, item in enumerate(value))
        return tuple(_decode(item, subtype) for item in value)
    if origin is dict:
        key_type, value_type = args if args else (Any, Any)
        return {_decode(key, key_type): _decode(item, value_type) for key, item in value.items()}
    if annotation is datetime:
        if isinstance(value, dict) and value.get("__type__") == "datetime":
            value = value["value"]
        return datetime.fromisoformat(value)
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return annotation(value)
    if isinstance(annotation, type) and is_dataclass(annotation):
        hints = get_type_hints(annotation)
        return annotation(**{
            field.name: _decode(value[field.name], hints.get(field.name, Any))
            for field in fields(annotation)
            if field.name in value
        })
    return value


class SQLiteDataclassStore:
    """Small typed SQLite repository for immutable dataclass domain models."""

    def __init__(self, model_type: type[T], table: str, db_path: str | Path | None = None) -> None:
        if not table.replace("_", "").isalnum():
            raise ValueError("Invalid SQLite table name")
        raw_path = str(db_path) if db_path is not None else ":memory:"
        if raw_path != ":memory:":
            path = Path(raw_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            raw_path = str(path)
        self._model_type = model_type
        self._table = table
        self._lock = threading.RLock()
        self._cache: dict[str, T] = {}
        self._connection = sqlite3.connect(raw_path, timeout=10, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        if raw_path != ":memory:":
            self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute(
            f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, payload TEXT NOT NULL, created_order INTEGER NOT NULL)"
        )
        self._connection.commit()

    def add(self, item: T) -> T:
        payload = json.dumps(_encode(item), ensure_ascii=False, separators=(",", ":"))
        with self._lock, self._connection:
            self._cache[getattr(item, "id")] = item
            self._connection.execute(
                f"INSERT INTO {self._table}(id,payload,created_order) VALUES(?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                (getattr(item, "id"), payload, time.time_ns()),
            )
        return item

    def get(self, item_id: str) -> T | None:
        with self._lock:
            if item_id in self._cache:
                return self._cache[item_id]
            row = self._connection.execute(f"SELECT payload FROM {self._table} WHERE id=?", (item_id,)).fetchone()
        return _decode(json.loads(row["payload"]), self._model_type) if row else None

    def list(self) -> list[T]:
        with self._lock:
            rows = self._connection.execute(f"SELECT id,payload FROM {self._table} ORDER BY created_order,rowid").fetchall()
            result = []
            for row in rows:
                item_id = row["id"]
                item = self._cache.get(item_id)
                if item is None:
                    item = _decode(json.loads(row["payload"]), self._model_type)
                    self._cache[item_id] = item
                result.append(item)
            return result

    def update(self, item: T) -> T:
        if self.get(getattr(item, "id")) is None:
            raise KeyError(f"{self._model_type.__name__} not found: {getattr(item, 'id')}")
        return self.add(item)

    def remove(self, item_id: str) -> T | None:
        item = self.get(item_id)
        if item is not None:
            with self._lock, self._connection:
                self._connection.execute(f"DELETE FROM {self._table} WHERE id=?", (item_id,))
                self._cache.pop(item_id, None)
        return item

    def clear(self) -> None:
        with self._lock, self._connection:
            self._connection.execute(f"DELETE FROM {self._table}")
            self._cache.clear()

    def count(self) -> int:
        with self._lock:
            row = self._connection.execute(f"SELECT COUNT(*) AS total FROM {self._table}").fetchone()
        return int(row["total"])

    def close(self) -> None:
        with self._lock:
            self._connection.close()