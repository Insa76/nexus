from __future__ import annotations
from pathlib import Path
from documents.artifacts import DocumentArtifact
from shared.sqlite_dataclass_store import SQLiteDataclassStore

class ArtifactStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self._store = SQLiteDataclassStore(DocumentArtifact, "document_artifacts", db_path)
    def add(self, artifact: DocumentArtifact) -> DocumentArtifact: return self._store.add(artifact)
    def get(self, artifact_id: str) -> DocumentArtifact | None: return self._store.get(artifact_id)
    def list(self) -> list[DocumentArtifact]: return self._store.list()
    def update(self, artifact: DocumentArtifact) -> DocumentArtifact: return self._store.update(artifact)
    def remove(self, artifact_id: str) -> DocumentArtifact | None: return self._store.remove(artifact_id)
    def clear(self) -> None: self._store.clear()
    def count(self) -> int: return self._store.count()
    def close(self) -> None: self._store.close()