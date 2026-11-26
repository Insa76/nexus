
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from documents.capability import DocumentCapability
from documents.models import Document
from documents.query import DocumentQueryResult
from documents.file_writer import LocalDocumentWriter, WrittenFile


@dataclass(frozen=True, slots=True)
class DocumentCognitiveResult:
    """
    Resultado de una operación cognitiva sobre Documents.

    Representa información que el Cognitive Core puede utilizar
    para razonar sobre documentos sin conocer stores ni detalles
    internos del subsistema Documents.
    """

    query: DocumentQueryResult
    documents: tuple[Document, ...]
    metadata: dict[str, Any]


class DocumentCognitiveAccess:
    """
    Punto de acceso cognitivo a Documents.

    Esta capa traduce una necesidad cognitiva del Assistant
    en una operación sobre DocumentCapability.

    No conoce stores.
    No ejecuta acciones del Runtime.
    No interpreta lenguaje natural.
    """

    def __init__(
        self,
        capability: DocumentCapability,
        writer: LocalDocumentWriter | None = None,
    ) -> None:
        self._capability = capability
        self._writer = writer or LocalDocumentWriter()

    def write_file(self, *, name: str, content: str, overwrite: bool = False) -> WrittenFile:
        return self._writer.write(name=name, content=content, overwrite=overwrite)

    def find_relevant(
        self,
        *,
        context: object,
        name: str | None = None,
        mime_type: str | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> DocumentCognitiveResult:
        query = self._capability.query(
            context=context,
            name=name,
            mime_type=mime_type,
            offset=offset,
            limit=limit,
        )

        # La consulta ya contiene los filtros, el orden y la
        # paginación aplicados. No recuperar otra colección
        # independiente que pueda contradecir ese resultado.
        documents = query.documents

        return DocumentCognitiveResult(
            query=query,
            documents=documents,
            metadata={
                "operation": "find_relevant",
                "name": name,
                "mime_type": mime_type,
                "offset": offset,
                "limit": limit,
                "count": len(documents),
                "total": query.total,
                "has_more": query.has_more,
            },
        )
