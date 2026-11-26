from __future__ import annotations

from documents.artifact_reader import ArtifactReader
from documents.artifacts import DocumentArtifact
from documents.content import DocumentContent
from documents.ingestion import IngestionResult


class TextIngestor:
    def __init__(self, reader: ArtifactReader, content_type: str = "text/plain") -> None:
        if content_type not in {"text/plain", "text/markdown"}:
            raise ValueError(f"Unsupported text content type: {content_type}")
        self._reader = reader
        self._content_type = content_type

    def ingest(self, artifact: DocumentArtifact) -> IngestionResult:
        text = self._reader.read(artifact)

        content = DocumentContent.create(
            text=text,
            content_type=self._content_type,
        )

        return IngestionResult(
            artifact=artifact,
            content=content,
        )
