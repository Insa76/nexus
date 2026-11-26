from __future__ import annotations
from pathlib import Path
from documents.content_version import DocumentContentVersion
from shared.sqlite_dataclass_store import SQLiteDataclassStore

class DocumentContentVersionStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(DocumentContentVersion, "document_content_versions", db_path)
    def add(self, version: DocumentContentVersion) -> DocumentContentVersion: return self._store.add(version)
    def get(self, version_id: str) -> DocumentContentVersion | None: return self._store.get(version_id)
    def list(self) -> list[DocumentContentVersion]: return self._store.list()
    def list_for_document(self, document_id: str) -> list[DocumentContentVersion]: return [v for v in self.list() if v.document_id == document_id]
    def get_latest_for_document(self, document_id: str) -> DocumentContentVersion | None:
        versions = self.list_for_document(document_id)
        return max(versions, key=lambda item: item.version) if versions else None
    def get_next_version(self, document_id: str) -> int:
        latest = self.get_latest_for_document(document_id)
        return latest.version + 1 if latest else 1
    def remove(self, version_id: str) -> DocumentContentVersion | None: return self._store.remove(version_id)
    def remove_for_document(self, document_id: str) -> int:
        items = self.list_for_document(document_id)
        for item in items: self._store.remove(item.id)
        return len(items)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()