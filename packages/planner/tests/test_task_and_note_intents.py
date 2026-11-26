from planner.intent_recognizer import IntentRecognizer


def test_recognizes_task_creation():
    intent = IntentRecognizer().recognize("Creá una tarea para revisar el portable")
    assert intent.action == "tasks.create"
    assert intent.parameters["title"] == "revisar el portable"


def test_recognizes_natural_memory_note():
    text = "Recordá que estoy probando la versión portable de NEXUS6"
    intent = IntentRecognizer().recognize(text)
    assert intent.action == "system.remember_fact"
    assert "portable" in intent.parameters["predicate"]
    assert intent.parameters["value"] == "estoy probando la versión portable de NEXUS6"


def test_recognizes_document_creation_with_explicit_content():
    intent = IntentRecognizer().recognize("Creá un documento llamado prueba.md con contenido: Hola NEXUS")
    assert intent.action == "documents.write_file"
    assert intent.parameters["name"] == "prueba.md"
    assert intent.parameters["content"] == "Hola NEXUS"


def test_recognizes_task_lookup_by_uuid():
    task_id = "85fad7bc-f46b-4f49-b756-bd10e38325b5"
    intent = IntentRecognizer().recognize(
        f"Mostrame la tarea con ID {task_id} y confirmame título, prioridad y vencimiento"
    )
    assert intent.action == "tasks.get"
    assert intent.parameters["task_id"] == task_id
