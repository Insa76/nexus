from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from planner.execution_context import ExecutionContext


class SQLiteExecutionStore:
    """Persistencia SQLite de ejecuciones y checkpoints de NEXUS.

    Una ejecución que estaba RUNNING al reiniciar se marca INTERRUPTED.
    Nunca se reanuda automáticamente: una acción en curso puede haber
    producido un efecto externo antes de que el proceso se cerrara.
    """

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._lock = threading.RLock()
        raw_path = str(db_path)
        if raw_path != ":memory:":
            path = Path(raw_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            raw_path = str(path)
        self._connection = sqlite3.connect(
            raw_path, timeout=10.0, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        if raw_path != ":memory:":
            self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._initialize_schema()

    def _initialize_schema(self) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """CREATE TABLE IF NOT EXISTS executions (
                    objective_id TEXT PRIMARY KEY,
                    request_text TEXT,
                    status TEXT NOT NULL,
                    success INTEGER,
                    error TEXT,
                    snapshot TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_executions_status ON executions(status)"
            )

    @staticmethod
    def _json_safe(value: Any) -> Any:
        """Convert runtime values into a durable JSON representation.

        Runtime artifacts may contain live objects (for example PIL images)
        that must remain available to later plan steps but cannot be embedded
        directly in a JSON checkpoint. Persist their descriptive metadata,
        never an opaque Python repr or a failing Pydantic JSON dump.
        """
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, Enum):
            return SQLiteExecutionStore._json_safe(value.value)
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, dict):
            return {
                str(key): SQLiteExecutionStore._json_safe(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple, set, frozenset)):
            return [SQLiteExecutionStore._json_safe(item) for item in value]

        # Pillow images are live, in-memory artifacts. The image itself stays
        # in ExecutionContext for downstream actions; checkpoints retain only
        # enough metadata to explain what was produced after a restart.
        value_type = type(value)
        if value_type.__module__.startswith("PIL.") and value_type.__name__ in {
            "Image", "PngImageFile", "JpegImageFile", "BmpImageFile",
            "GifImageFile", "WebPImageFile", "TiffImageFile",
        }:
            size = getattr(value, "size", None)
            return {
                "__nexus_artifact__": "image",
                "format": getattr(value, "format", None),
                "width": size[0] if size else None,
                "height": size[1] if size else None,
                "mode": getattr(value, "mode", None),
            }

        # Pydantic models and dataclasses are converted in Python mode first,
        # then recursively normalized so nested runtime artifacts are safe.
        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            try:
                return SQLiteExecutionStore._json_safe(model_dump(mode="python"))
            except TypeError:
                return SQLiteExecutionStore._json_safe(model_dump())
        if hasattr(value, "__dataclass_fields__"):
            from dataclasses import asdict
            return SQLiteExecutionStore._json_safe(asdict(value))

        # Array-like values should not be expanded into huge JSON payloads.
        shape = getattr(value, "shape", None)
        dtype = getattr(value, "dtype", None)
        if shape is not None and dtype is not None:
            return {
                "__nexus_artifact__": "array",
                "shape": list(shape),
                "dtype": str(dtype),
            }

        return {
            "__nexus_value__": value_type.__name__,
            "repr": str(value),
        }

    @staticmethod
    def _snapshot(context: ExecutionContext) -> str:
        payload = SQLiteExecutionStore._json_safe(
            context.model_dump(mode="python")
        )
        return json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )

    def begin(self, context: ExecutionContext) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        snapshot = self._snapshot(context)
        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO executions
                   (objective_id, request_text, status, success, error,
                    snapshot, created_at, updated_at)
                   VALUES (?, ?, 'running', NULL, NULL, ?, ?, ?)
                   ON CONFLICT(objective_id) DO UPDATE SET
                    request_text=excluded.request_text,
                    status='running', success=NULL, error=NULL,
                    snapshot=excluded.snapshot, updated_at=excluded.updated_at""",
                (context.objective.id, context.request_text, snapshot, now, now),
            )
        return self.get(context.objective.id) or {}

    def checkpoint(self, context: ExecutionContext) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """UPDATE executions SET snapshot=?, updated_at=?
                   WHERE objective_id=?""",
                (self._snapshot(context), now, context.objective.id),
            )
            if cursor.rowcount == 0:
                self.begin(context)
        return self.get(context.objective.id) or {}

    def finish(self, context: ExecutionContext, *, success: bool) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        status = "completed" if success else "failed"
        error = "\n".join(context.errors) or None
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """UPDATE executions SET status=?, success=?, error=?,
                   snapshot=?, updated_at=? WHERE objective_id=?""",
                (status, int(success), error, self._snapshot(context), now,
                 context.objective.id),
            )
            if cursor.rowcount == 0:
                self.begin(context)
                self._connection.execute(
                    """UPDATE executions SET status=?, success=?, error=?,
                       snapshot=?, updated_at=? WHERE objective_id=?""",
                    (status, int(success), error, self._snapshot(context), now,
                     context.objective.id),
                )
        return self.get(context.objective.id) or {}

    def get(self, objective_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM executions WHERE objective_id=?", (objective_id,)
            ).fetchone()
        return self._row_to_dict(row)

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM executions ORDER BY updated_at DESC LIMIT ?",
                (bounded,),
            ).fetchall()
        return [self._row_to_dict(row) for row in rows if row is not None]

    def recover_interrupted(self) -> int:
        now = datetime.now(timezone.utc).isoformat()
        message = (
            "La ejecución se interrumpió mientras una acción estaba en curso. "
            "Verificá el efecto antes de volver a ejecutar esta acción."
        )
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """UPDATE executions SET status='interrupted', error=?, updated_at=?
                   WHERE status='running'""",
                (message, now),
            )
            return int(cursor.rowcount)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        snapshot = json.loads(row["snapshot"])
        steps = snapshot.get("plan", {}).get("steps", [])
        return {
            "objective_id": row["objective_id"],
            "request_text": row["request_text"],
            "status": row["status"],
            "success": None if row["success"] is None else bool(row["success"]),
            "error": row["error"],
            "snapshot": snapshot,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "completed_steps": sum(1 for step in steps if step.get("status") == "completed"),
            "total_steps": len(steps),
        }

    def close(self) -> None:
        with self._lock:
            self._connection.close()