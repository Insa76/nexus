from pathlib import Path
from unittest.mock import MagicMock

from documents.cognitive import DocumentCognitiveAccess
from documents.file_writer import LocalDocumentWriter, WrittenFile
from engine.cognitive_capabilities import (
    CognitiveCapabilityInvocation,
    CognitiveCapabilityRouter,
)


def test_document_write_file_is_exposed_invoked_and_physically_verified(tmp_path):
    document_access = DocumentCognitiveAccess(
        capability=MagicMock(),
        writer=LocalDocumentWriter(tmp_path / "Documents" / "NEXUS"),
    )
    router = CognitiveCapabilityRouter(document_access=document_access)

    operation = router.find_operation(action="documents.write_file")
    assert operation is not None

    invocation = CognitiveCapabilityInvocation(
        capability="documents",
        operation="write_file",
        parameters={
            "name": "prueba_nexus6.txt",
            "content": "NEXUS6: prueba de escritura y persistencia completada. Fecha: 12 de noviembre de 2026",
        },
    )
    result = router.invoke(invocation, context={})

    expected_path = tmp_path / "Documents" / "NEXUS" / "prueba_nexus6.txt"
    assert isinstance(result, WrittenFile)
    assert result.path == str(expected_path.resolve())
    assert expected_path.is_file()
    assert expected_path.read_text(encoding="utf-8") == invocation.parameters["content"]
    assert result.size_bytes == expected_path.stat().st_size


def test_exact_natural_language_request_reaches_real_file_writer(tmp_path):
    from planner.intent_recognizer import IntentRecognizer

    request = (
        'Creá un documento de texto llamado prueba_nexus6.txt con el siguiente contenido: '
        '"NEXUS6: prueba de escritura y persistencia completada. Fecha: 12 de noviembre de 2026". '
        'Guardalo en tu carpeta de documentos y confirmame la ruta absoluta donde quedó guardado.'
    )
    intent = IntentRecognizer().recognize(request)
    assert intent.action == "documents.write_file"
    assert intent.parameters == {
        "name": "prueba_nexus6.txt",
        "content": "NEXUS6: prueba de escritura y persistencia completada. Fecha: 12 de noviembre de 2026",
    }

    access = DocumentCognitiveAccess(
        capability=MagicMock(),
        writer=LocalDocumentWriter(tmp_path / "Documents" / "NEXUS"),
    )
    router = CognitiveCapabilityRouter(document_access=access)
    invocation = router.select(action=intent.action, parameters=intent.parameters)
    assert invocation is not None
    result = router.invoke(invocation, context={})

    file_path = Path(result.path)
    assert file_path.is_file()
    assert file_path.name == "prueba_nexus6.txt"
    assert file_path.read_text(encoding="utf-8") == intent.parameters["content"]
