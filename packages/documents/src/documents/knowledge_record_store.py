from __future__ import annotations
from pathlib import Path
from documents.knowledge import DocumentKnowledge
from documents.knowledge_record import DocumentKnowledgeRecord
from shared.sqlite_dataclass_store import SQLiteDataclassStore

class DocumentKnowledgeRecordStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(DocumentKnowledgeRecord, "document_knowledge_records", db_path)
    def add(self, record: DocumentKnowledgeRecord) -> DocumentKnowledgeRecord: return self._store.add(record)
    def get(self, record_id: str) -> DocumentKnowledgeRecord | None: return self._store.get(record_id)
    def list(self) -> list[DocumentKnowledgeRecord]: return self._store.list()
    def list_for_document(self, document_id: str) -> list[DocumentKnowledgeRecord]: return [r for r in self.list() if r.document_id == document_id]
    def list_for_content_version(self, content_version_id: str) -> list[DocumentKnowledgeRecord]: return [r for r in self.list() if r.content_version_id == content_version_id]
    def find(self, *, document_id: str, content_version_id: str, knowledge: DocumentKnowledge) -> DocumentKnowledgeRecord | None:
        return next((r for r in self.list() if r.document_id == document_id and r.content_version_id == content_version_id and r.knowledge == knowledge), None)
    def remove_for_content_version(self, content_version_id: str) -> int:
        items = self.list_for_content_version(content_version_id)
        for item in items: self._store.remove(item.id)
        return len(items)
    def remove_for_document(self, document_id: str) -> int:
        items = self.list_for_document(document_id)
        for item in items: self._store.remove(item.id)
        return len(items)
    def remove(self, record_id: str) -> DocumentKnowledgeRecord | None: return self._store.remove(record_id)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()
