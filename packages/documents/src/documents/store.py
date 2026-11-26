from __future__ import annotations

from pathlib import Path
from documents.models import Document
from shared.sqlite_dataclass_store import SQLiteDataclassStore


class DocumentStore:
    """Persistent repository for document metadata."""
    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(Document, "documents", db_path)
    def add(self, document: Document) -> Document: return self._store.add(document)
    def get(self, document_id: str) -> Document | None: return self._store.get(document_id)
    def list(self) -> list[Document]: return self._store.list()
    def list_for_user(self, user_id: str) -> list[Document]: return [d for d in self.list() if d.user_id == user_id]
    def list_for_organization(self, organization_id: str) -> list[Document]: return [d for d in self.list() if d.organization_id == organization_id]
    def list_for_project(self, project_id: str) -> list[Document]: return [d for d in self.list() if d.project_id == project_id]
    def list_for_context(self, *, user_id: str | None = None, organization_id: str | None = None, project_id: str | None = None) -> list[Document]:
        if user_id is None and organization_id is None and project_id is None:
            raise ValueError("At least one document context filter is required")
        return [d for d in self.list() if (user_id is None or d.user_id == user_id) and (organization_id is None or d.organization_id == organization_id) and (project_id is None or d.project_id == project_id)]
    def update(self, document: Document) -> Document: return self._store.update(document)
    def remove(self, document_id: str) -> Document | None: return self._store.remove(document_id)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()