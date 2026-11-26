from __future__ import annotations
from pathlib import Path
from documents.content import DocumentContent
from shared.sqlite_dataclass_store import SQLiteDataclassStore

class ContentStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(DocumentContent, "document_contents", db_path)
    def add(self, content: DocumentContent) -> DocumentContent: return self._store.add(content)
    def get(self, content_id: str) -> DocumentContent | None: return self._store.get(content_id)
    def list(self) -> list[DocumentContent]: return self._store.list()
    def update(self, content: DocumentContent) -> DocumentContent: return self._store.update(content)
    def remove(self, content_id: str) -> DocumentContent | None: return self._store.remove(content_id)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()