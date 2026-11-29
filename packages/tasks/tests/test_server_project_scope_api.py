from __future__ import annotations

from types import SimpleNamespace

import server
from documents import Document
from context import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from tasks import Task


class FakeStore:
    def __init__(self, items=()):
        self.items = {item.id: item for item in items}
        self.removed = []

    def list(self):
        return list(self.items.values())

    def get(self, item_id):
        return self.items.get(item_id)

    def remove(self, item_id):
        self.removed.append(item_id)
        return self.items.pop(item_id, None)


def _context():
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    project_a = ProjectContext.create("A", organization.id)
    project_b = ProjectContext.create("B", organization.id)
    context = AssistantContext(
        user=user,
        organization=organization,
        projects=(project_a, project_b),
        metadata={"active_project_id": project_a.id},
    )
    return context, project_a, project_b


def _handler(path: str):
    handler = object.__new__(server.NexusHandler)
    handler.path = path
    handler.command = "GET"
    handler.response = None
    handler._reject_untrusted_request = lambda: False
    handler._send_json = lambda data, status=200: setattr(handler, "response", (data, status))
    handler._json_safe = lambda value: value
    return handler


def test_rest_collection_hides_resources_from_other_projects(monkeypatch):
    context, project_a, project_b = _context()
    visible = Task.create("Visible", user_id=context.user.id, organization_id=context.organization.id, project_id=project_a.id)
    hidden = Task.create("Hidden", user_id=context.user.id, organization_id=context.organization.id, project_id=project_b.id)
    store = FakeStore((visible, hidden))
    monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=context, task_store=store))

    handler = _handler("/api/tasks")
    server.NexusHandler.do_GET(handler)

    payload, status = handler.response
    assert status == 200
    assert payload["count"] == 1
    assert [item.id for item in payload["items"]] == [visible.id]


def test_rest_update_hides_resource_from_other_projects(monkeypatch):
    context, _project_a, project_b = _context()
    hidden = Task.create("Hidden", user_id=context.user.id, organization_id=context.organization.id, project_id=project_b.id)
    store = FakeStore((hidden,))
    empty_store = FakeStore()
    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        task_store=store,
        process_store=empty_store,
        rule_store=empty_store,
        document_services=SimpleNamespace(document_store=empty_store),
        context_store=SimpleNamespace(
            get_user=lambda _id: None,
            get_organization=lambda _id: None,
            get_project=lambda _id: None,
            update_user=lambda _value: None,
            update_organization=lambda _value: None,
            update_project=lambda _value: None,
        ),
    ))
    handler = _handler(f"/api/tasks/{hidden.id}")
    server.NexusHandler.do_PUT(handler)

    assert handler.response[1] == 404
    assert store.get(hidden.id) is hidden


def test_rest_delete_hides_resource_from_other_projects(monkeypatch):
    context, _project_a, project_b = _context()
    hidden = Task.create("Hidden", user_id=context.user.id, organization_id=context.organization.id, project_id=project_b.id)
    store = FakeStore((hidden,))
    empty_store = FakeStore()
    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        task_store=store,
        process_store=empty_store,
        rule_store=empty_store,
        document_services=SimpleNamespace(document_service=empty_store, document_store=empty_store),
        context_store=SimpleNamespace(
            remove_user=lambda _id: None,
            remove_organization=lambda _id: None,
            remove_project=lambda _id: None,
        ),
    ))
    handler = _handler(f"/api/tasks/{hidden.id}")

    handled = server.NexusHandler._delete_assistant_resource(handler, handler.path)

    assert handled is True
    assert handler.response[1] == 404
    assert store.removed == []
    assert store.get(hidden.id) is hidden


def test_rest_creation_rejects_project_outside_active_scope(monkeypatch):
    context, _project_a, project_b = _context()
    store = FakeStore()
    monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=context, task_store=store))
    handler = _handler("/api/tasks")
    handler._read_json_payload = lambda: {
        "title": "No debe crearse",
        "project_id": project_b.id,
    }

    handled = server.NexusHandler._create_assistant_resource(handler, "/api/tasks")

    assert handled is True
    assert handler.response[1] == 404
    assert store.list() == []


def test_document_ingest_hides_documents_from_other_projects(monkeypatch):
    context, _project_a, project_b = _context()
    hidden = Document.create(
        "Hidden.txt", "text/plain", "manual",
        user_id=context.user.id,
        organization_id=context.organization.id,
        project_id=project_b.id,
    )

    class DocumentStore(FakeStore):
        def __init__(self, items=()):
            super().__init__(items)
            self.ingest_calls = 0

    document_store = DocumentStore((hidden,))

    class DocumentService:
        def ingest_with_validation(self, document):
            document_store.ingest_calls += 1
            raise AssertionError("No debe ingerirse un documento de otro proyecto")

    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        document_services=SimpleNamespace(
            document_store=document_store,
            document_service=DocumentService(),
        ),
    ))
    handler = _handler(f"/api/documents/{hidden.id}/ingest")

    handled = server.NexusHandler._ingest_document(handler, handler.path)

    assert handled is True
    assert handler.response[1] == 404
    assert document_store.ingest_calls == 0


def test_rest_update_rejects_changes_to_resource_scope(monkeypatch):
    context, project_a, _project_b = _context()
    visible = Task.create(
        "Visible",
        user_id=context.user.id,
        organization_id=context.organization.id,
        project_id=project_a.id,
    )
    store = FakeStore((visible,))
    empty_store = FakeStore()
    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        task_store=store,
        process_store=empty_store,
        rule_store=empty_store,
        document_services=SimpleNamespace(document_store=empty_store),
        context_store=SimpleNamespace(
            get_user=lambda _id: None,
            get_organization=lambda _id: None,
            get_project=lambda _id: None,
            update_user=lambda _value: None,
            update_organization=lambda _value: None,
            update_project=lambda _value: None,
        ),
    ))
    handler = _handler(f"/api/tasks/{visible.id}")
    handler.command = "PUT"
    handler.headers = {"Content-Length": "1"}
    handler._read_json_payload = lambda: {"project_id": "foreign-project"}

    server.NexusHandler.do_PUT(handler)

    assert handler.response[1] == 400
    assert store.get(visible.id) is visible


def test_rest_collection_includes_local_tasks_when_cognitive_profile_allows(monkeypatch):
    context, _project_a, _project_b = _context()
    local_task = Task.create("Local task")
    store = FakeStore((local_task,))
    task_access = SimpleNamespace(
        visible_tasks_for_context=lambda received_context: (local_task,)
        if received_context is context else (),
    )
    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        task_store=store,
        task_cognitive_access=task_access,
    ))

    handler = _handler("/api/tasks")
    server.NexusHandler.do_GET(handler)

    payload, status = handler.response
    assert status == 200
    assert payload["count"] == 1
    assert payload["items"] == [local_task]
    assert server.NexusHandler._resource_is_visible_in_active_context(local_task)


def test_rest_collection_reads_and_filters_under_engine_lock(monkeypatch):
    context, project_a, _project_b = _context()
    visible = Task.create("Visible", project_id=project_a.id)
    lock = __import__("threading").Lock()

    class LockCheckingStore(FakeStore):
        def list(self):
            assert lock.locked(), "La lectura y el filtrado deben ser atómicos con el cambio de contexto"
            return super().list()

    store = LockCheckingStore((visible,))
    monkeypatch.setattr(server, "engine_lock", lock)
    monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=context, task_store=store))

    handler = _handler("/api/tasks")
    server.NexusHandler.do_GET(handler)

    assert handler.response[1] == 200
    assert handler.response[0]["items"] == [visible]


def test_rest_creation_validates_scope_and_persists_under_engine_lock(monkeypatch):
    context, _project_a, _project_b = _context()
    lock = __import__("threading").Lock()

    class LockCheckingStore(FakeStore):
        def add(self, item):
            assert lock.locked(), "La validación de scope y la escritura deben ser atómicas"
            self.items[item.id] = item
            return item

    store = LockCheckingStore()
    monkeypatch.setattr(server, "engine_lock", lock)
    monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=context, task_store=store))
    handler = _handler("/api/tasks")
    handler._read_json_payload = lambda: {"title": "Scoped task"}

    assert server.NexusHandler._create_assistant_resource(handler, "/api/tasks") is True
    assert handler.response[1] == 201
    assert len(store.list()) == 1


def test_rest_delete_checks_visibility_and_removes_under_engine_lock(monkeypatch):
    context, project_a, _project_b = _context()
    visible = Task.create("Visible", project_id=project_a.id)
    lock = __import__("threading").Lock()

    class LockCheckingStore(FakeStore):
        def get(self, item_id):
            assert lock.locked(), "La lectura de autorización debe estar serializada"
            return super().get(item_id)

        def remove(self, item_id):
            assert lock.locked(), "La eliminación debe permanecer en la misma sección crítica"
            return super().remove(item_id)

    store = LockCheckingStore((visible,))
    empty_store = FakeStore()
    monkeypatch.setattr(server, "engine_lock", lock)
    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        task_store=store,
        process_store=empty_store,
        rule_store=empty_store,
        document_services=SimpleNamespace(document_store=empty_store, document_service=empty_store),
        context_store=SimpleNamespace(remove_user=lambda _id: None, remove_organization=lambda _id: None, remove_project=lambda _id: None),
    ))
    handler = _handler(f"/api/tasks/{visible.id}")

    assert server.NexusHandler._delete_assistant_resource(handler, handler.path) is True
    assert handler.response[1] == 200
    assert store.items == {}


def test_rest_update_checks_and_writes_under_engine_lock(monkeypatch):
    import threading

    context, project_a, _project_b = _context()
    visible = Task.create("Visible", project_id=project_a.id)
    lock = threading.Lock()

    class LockCheckingStore(FakeStore):
        def get(self, item_id):
            assert lock.locked(), "La lectura de autorización debe estar serializada"
            return super().get(item_id)

        def update(self, item):
            assert lock.locked(), "La actualización debe permanecer en la misma sección crítica"
            self.items[item.id] = item
            return item

    store = LockCheckingStore((visible,))
    empty_store = FakeStore()
    monkeypatch.setattr(server, "engine_lock", lock)
    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        task_store=store,
        process_store=empty_store,
        rule_store=empty_store,
        document_services=SimpleNamespace(document_store=empty_store),
        context_store=SimpleNamespace(
            get_user=lambda _id: None,
            get_organization=lambda _id: None,
            get_project=lambda _id: None,
            update_user=lambda _value: None,
            update_organization=lambda _value: None,
            update_project=lambda _value: None,
        ),
    ))
    handler = _handler(f"/api/tasks/{visible.id}")
    handler.command = "PUT"
    handler.headers = {"Content-Length": "1"}
    handler._read_json_payload = lambda: {"description": "Updated"}

    server.NexusHandler.do_PUT(handler)

    assert handler.response[1] == 200
    assert store.items[visible.id].description == "Updated"


def test_document_ingest_runs_under_engine_lock(monkeypatch):
    import threading

    context, project_a, _project_b = _context()
    document = Document.create(
        "Visible.txt", "text/plain", "manual",
        user_id=context.user.id,
        organization_id=context.organization.id,
        project_id=project_a.id,
        artifact_id="local-artifact",
    )
    lock = threading.Lock()

    class LockCheckingDocumentStore(FakeStore):
        def get(self, item_id):
            assert lock.locked(), "La autorización de ingestión debe estar serializada"
            return super().get(item_id)

    document_store = LockCheckingDocumentStore((document,))

    class DocumentService:
        def ingest_with_validation(self, received):
            assert lock.locked(), "La ingestión no puede separarse de su comprobación de scope"
            return SimpleNamespace(document=received, content="content", type_matches=True)

    monkeypatch.setattr(server, "engine_lock", lock)
    monkeypatch.setattr(server, "engine", SimpleNamespace(
        assistant_context=context,
        document_services=SimpleNamespace(
            document_store=document_store,
            document_service=DocumentService(),
        ),
    ))
    handler = _handler(f"/api/documents/{document.id}/ingest")

    assert server.NexusHandler._ingest_document(handler, handler.path) is True
    assert handler.response[1] == 200
