from __future__ import annotations

import json
import threading
from io import BytesIO
from types import SimpleNamespace

import server
from context import ContextStore, OrganizationProfile, ProjectContext, UserProfile


def _handler(payload: dict):
    handler = object.__new__(server.NexusHandler)
    body = json.dumps(payload).encode("utf-8")
    handler.headers = {"Content-Length": str(len(body))}
    handler.rfile = BytesIO(body)
    handler.response = None
    handler._send_json = lambda data, status=200: setattr(handler, "response", (data, status))
    return handler


def test_context_activation_persists_active_project(monkeypatch, tmp_path):
    store = ContextStore(tmp_path / "assistant.db")
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    project = ProjectContext.create("Proyecto", organization.id)
    store.add_organization(organization)
    store.add_user(user)
    store.add_project(project)

    class FakeEngine:
        assistant_context = None

        def set_assistant_context(self, context):
            self.assistant_context = context

    fake_engine = FakeEngine()
    fake_engine.context_store = store
    monkeypatch.setattr(server, "engine", fake_engine)
    monkeypatch.setattr(server, "engine_lock", threading.RLock())
    handler = _handler({"user_id": user.id, "organization_id": organization.id, "project_id": project.id})

    server.NexusHandler._activate_context(handler)

    assert handler.response[1] == 200
    assert store.get_active_project_id() == project.id
    assert fake_engine.assistant_context.metadata["active_project_id"] == project.id
    store.close()


def test_context_activation_rejects_project_from_another_organization(monkeypatch, tmp_path):
    store = ContextStore(tmp_path / "assistant.db")
    organization_a = OrganizationProfile.create("Org A")
    organization_b = OrganizationProfile.create("Org B")
    project_b = ProjectContext.create("Proyecto B", organization_b.id)
    store.add_organization(organization_a)
    store.add_organization(organization_b)
    store.add_project(project_b)

    class FakeEngine:
        assistant_context = None

        def set_assistant_context(self, context):
            self.assistant_context = context

    fake_engine = FakeEngine()
    fake_engine.context_store = store
    monkeypatch.setattr(server, "engine", fake_engine)
    monkeypatch.setattr(server, "engine_lock", threading.RLock())
    handler = _handler({"user_id": None, "organization_id": organization_a.id, "project_id": project_b.id})

    server.NexusHandler._activate_context(handler)

    assert handler.response[1] == 400
    assert fake_engine.assistant_context is None
    store.close()


def test_context_activation_holds_lock_across_persist_and_engine_swap(monkeypatch, tmp_path):
    store = ContextStore(tmp_path / "assistant.db")
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    store.add_organization(organization)
    store.add_user(user)

    class TrackingLock:
        def __init__(self):
            self.lock = threading.RLock()
            self.held = False

        def __enter__(self):
            self.lock.acquire()
            self.held = True
            return self

        def __exit__(self, *_args):
            self.held = False
            self.lock.release()

    lock = TrackingLock()

    class CheckedStore(ContextStore):
        def set_active_context(self, **kwargs):
            assert lock.held, "La selección debe persistirse bajo engine_lock"
            return super().set_active_context(**kwargs)

    checked_store = CheckedStore.__new__(CheckedStore)
    checked_store.__dict__ = store.__dict__

    class FakeEngine:
        assistant_context = None
        context_store = checked_store

        def set_assistant_context(self, context):
            assert lock.held, "El Engine debe actualizarse bajo engine_lock"
            self.assistant_context = context

    monkeypatch.setattr(server, "engine", FakeEngine())
    monkeypatch.setattr(server, "engine_lock", lock)
    handler = _handler({"user_id": user.id, "organization_id": organization.id})

    server.NexusHandler._activate_context(handler)

    assert handler.response[1] == 200
    assert server.engine.assistant_context.user.id == user.id
    store.close()


def test_deleting_active_project_refreshes_engine_context(monkeypatch, tmp_path):
    store = ContextStore(tmp_path / "assistant.db")
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    project = ProjectContext.create("Proyecto", organization.id)
    store.add_organization(organization)
    store.add_user(user)
    store.add_project(project)
    store.set_active_context(user_id=user.id, organization_id=organization.id, project_id=project.id)

    class FakeEngine:
        assistant_context = store.build_active_context()
        context_store = store

        def set_assistant_context(self, context):
            self.assistant_context = context

    monkeypatch.setattr(server, "engine", FakeEngine())
    monkeypatch.setattr(server, "engine_lock", threading.RLock())
    handler = object.__new__(server.NexusHandler)
    handler.response = None
    handler._send_json = lambda data, status=200: setattr(handler, "response", (data, status))

    assert server.NexusHandler._delete_assistant_resource(handler, f"/api/context/projects/{project.id}")
    assert handler.response[1] == 200
    assert store.get_active_project_id() is None
    assert server.engine.assistant_context.metadata["active_project_id"] is None
    assert server.engine.assistant_context.project(project.id) is None
    store.close()


def test_build_active_context_reconciles_deleted_user_and_organization(tmp_path):
    store = ContextStore(tmp_path / "assistant.db")
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    project = ProjectContext.create("Proyecto", organization.id)
    store.add_organization(organization)
    store.add_user(user)
    store.add_project(project)
    store.set_active_context(user_id=user.id, organization_id=organization.id, project_id=project.id)

    store.remove_user(user.id)
    after_user_delete = store.build_active_context()
    assert after_user_delete.user is None
    assert after_user_delete.organization.id == organization.id
    assert after_user_delete.metadata["active_project_id"] == project.id

    store.remove_organization(organization.id)
    after_organization_delete = store.build_active_context()
    assert after_organization_delete.organization is None
    assert after_organization_delete.projects == ()
    assert after_organization_delete.metadata["active_project_id"] is None
    assert store.get_active_context() == (None, None)
    assert store.get_active_project_id() is None
    store.close()


def test_updating_active_project_outside_active_organization_clears_project(monkeypatch, tmp_path):
    from types import SimpleNamespace

    store = ContextStore(tmp_path / "assistant.db")
    organization_a = OrganizationProfile.create("Org A")
    organization_b = OrganizationProfile.create("Org B")
    user = UserProfile.create("User", organization_id=organization_a.id)
    project = ProjectContext.create("Proyecto", organization_a.id)
    store.add_organization(organization_a)
    store.add_organization(organization_b)
    store.add_user(user)
    store.add_project(project)
    store.set_active_context(user_id=user.id, organization_id=organization_a.id, project_id=project.id)

    class FakeEngine:
        context_store = store
        assistant_context = store.build_active_context()
        task_store = object()
        process_store = object()
        rule_store = object()
        document_services = SimpleNamespace(document_store=object())

        def set_assistant_context(self, context):
            self.assistant_context = context

    monkeypatch.setattr(server, "engine", FakeEngine())
    monkeypatch.setattr(server, "engine_lock", threading.RLock())
    handler = object.__new__(server.NexusHandler)
    handler.path = f"/api/context/projects/{project.id}"
    handler._reject_untrusted_request = lambda: False
    handler._send_json = lambda data, status=200: setattr(handler, "response", (data, status))
    handler._read_json_payload = lambda: {"organization_id": organization_b.id}

    server.NexusHandler.do_PUT(handler)

    assert handler.response[1] == 200
    assert store.get_active_project_id() is None
    assert server.engine.assistant_context.metadata["active_project_id"] is None
    assert server.engine.assistant_context.project(project.id) is None
    store.close()


def test_context_activation_allows_explicit_organization_different_from_user_home_org(monkeypatch, tmp_path):
    store = ContextStore(tmp_path / "assistant.db")
    organization_a = OrganizationProfile.create("Org A")
    organization_b = OrganizationProfile.create("Org B")
    user = UserProfile.create("User", organization_id=organization_a.id)
    project_a = ProjectContext.create("Proyecto A", organization_a.id)
    project_b = ProjectContext.create("Proyecto B", organization_b.id)
    for item in (organization_a, organization_b):
        store.add_organization(item)
    store.add_user(user)
    for item in (project_a, project_b):
        store.add_project(item)

    class FakeEngine:
        assistant_context = None
        default_actor_id = "local-console"
        default_actor_type = "system"

        def set_assistant_context(self, context):
            self.assistant_context = context

    fake_engine = FakeEngine()
    fake_engine.context_store = store
    actor_before = (fake_engine.default_actor_id, fake_engine.default_actor_type)
    monkeypatch.setattr(server, "engine", fake_engine)
    monkeypatch.setattr(server, "engine_lock", threading.RLock())
    handler = _handler({
        "user_id": user.id,
        "organization_id": organization_b.id,
        "project_id": project_b.id,
    })

    server.NexusHandler._activate_context(handler)

    assert handler.response[1] == 200
    context = fake_engine.assistant_context
    assert context.user.id == user.id
    assert context.user.organization_id == organization_a.id
    assert context.organization.id == organization_b.id
    assert {project.id for project in context.projects} == {project_b.id}
    assert context.metadata["active_project_id"] == project_b.id
    assert (fake_engine.default_actor_id, fake_engine.default_actor_type) == actor_before
    assert "no concede permisos" in handler.response[0]["security_note"]
    store.close()
