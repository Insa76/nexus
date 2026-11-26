from __future__ import annotations
from pathlib import Path
from documents.ingestion_record import DocumentIngestionRecord
from shared.sqlite_dataclass_store import SQLiteDataclassStore

class DocumentIngestionRecordStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(DocumentIngestionRecord, "document_ingestion_records", db_path)
    def add(self, record: DocumentIngestionRecord) -> DocumentIngestionRecord: return self._store.add(record)
    def get(self, record_id: str) -> DocumentIngestionRecord | None: return self._store.get(record_id)
    def list(self) -> list[DocumentIngestionRecord]: return self._store.list()
    def list_for_document(self, document_id: str) -> list[DocumentIngestionRecord]: return [r for r in self.list() if r.document_id == document_id]
    def remove(self, record_id: str) -> DocumentIngestionRecord | None: return self._store.remove(record_id)
    def remove_for_document(self, document_id: str) -> int:
        items = self.list_for_document(document_id)
        for item in items: self._store.remove(item.id)
        return len(items)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()