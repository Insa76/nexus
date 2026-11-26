from planner.intent_recognizer import IntentRecognizer


def test_full_user_task_command_extracts_clean_title_priority_and_due():
    intent = IntentRecognizer().recognize('Creá una tarea llamada "Validar persistencia NEXUS6", con prioridad alta y vencimiento para mañana. Confirmame cuando esté guardada.')
    assert intent.action == 'tasks.create'
    assert intent.parameters == {'title': 'Validar persistencia NEXUS6', 'priority': 'high', 'due_relative': 'tomorrow'}


def test_full_user_task_list_command_routes_to_real_store():
    intent = IntentRecognizer().recognize('Mostrame las tareas pendientes y decime cuál acabamos de crear.')
    assert intent.action == 'tasks.list'


def test_full_user_document_command_extracts_exact_file_and_content():
    intent = IntentRecognizer().recognize('Creá un documento de texto llamado prueba_nexus6.txt con el contenido: "NEXUS6: prueba de escritura y persistencia completada". Guardalo en tu carpeta de documentos y confirmame la ruta exacta.')
    assert intent.action == 'documents.write_file'
    assert intent.parameters == {'name': 'prueba_nexus6.txt', 'content': 'NEXUS6: prueba de escritura y persistencia completada'}


def test_task_lookup_by_id_routes_to_exact_store_lookup():
    task_id = "85fad7bc-f46b-4f49-b756-bd10e38325b5"
    intent = IntentRecognizer().recognize(
        f"Mostrame todas mis tareas pendientes. Buscá específicamente la tarea con ID {task_id} y confirmame su título, prioridad y vencimiento."
    )
    assert intent.action == "tasks.get"
    assert intent.parameters == {"task_id": task_id}


def test_exact_user_document_command_with_siguiente_contenido_and_save_location():
    text = ('Creá un documento de texto llamado prueba_nexus6.txt con el siguiente contenido: '
            '"NEXUS6: prueba de escritura y persistencia completada. Fecha: 12 de noviembre de 2026". '
            'Guardalo en tu carpeta de documentos y confirmame la ruta absoluta donde quedó guardado.')
    intent = IntentRecognizer().recognize(text)
    assert intent.action == "documents.write_file"
    assert intent.parameters == {
        "name": "prueba_nexus6.txt",
        "content": "NEXUS6: prueba de escritura y persistencia completada. Fecha: 12 de noviembre de 2026",
    }


def test_document_command_removes_documents_folder_from_filename_when_before_content():
    request = (
        'Creá un documento llamado cierre_seguridad_nexus6.txt en la carpeta de documentos de NEXUS, '
        'con el siguiente contenido: NEXUS6 V1: autenticación, permisos y aislamiento de datos validados '
        'el 13 de noviembre de 2026.'
    )
    intent = IntentRecognizer().recognize(request)
    assert intent.action == "documents.write_file"
    assert intent.parameters == {
        "name": "cierre_seguridad_nexus6.txt",
        "content": "NEXUS6 V1: autenticación, permisos y aislamiento de datos validados el 13 de noviembre de 2026.",
    }


def test_document_command_does_not_append_location_to_txt_filename():
    request = (
        'Creá un documento llamado cierre_seguridad_nexus6.txt en la carpeta de documentos de NEXUS, '
        'con el siguiente contenido: NEXUS6 V1: autenticación, permisos y aislamiento de datos validados '
        'el 13 de noviembre de 2026.'
    )
    intent = IntentRecognizer().recognize(request)
    assert intent.action == "documents.write_file"
    assert intent.parameters["name"] == "cierre_seguridad_nexus6.txt"
    assert intent.parameters["content"].startswith("NEXUS6 V1:")


def test_document_command_accepts_personal_folder_wording_without_polluting_name():
    request = (
        'Creá un documento de texto llamado prueba_cierre.txt en tu carpeta de documentos, '
        'con el siguiente contenido: "Prueba NEXUS6". Confirmame la ruta.'
    )
    intent = IntentRecognizer().recognize(request)
    assert intent.action == "documents.write_file"
    assert intent.parameters == {"name": "prueba_cierre.txt", "content": "Prueba NEXUS6"}
