from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace

import server
from context import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from tasks import Reminder, ReminderStore


class FakeScheduler:
    def __init__(self) -> None:
        self.scheduled: list[str] = []
        self.cancelled: list[str] = []

    def schedule(self, reminder) -> None:
        self.scheduled.append(reminder.id)

    def cancel(self, reminder_id: str) -> bool:
        self.cancelled.append(reminder_id)
        return True


def _scope():
    organization = OrganizationProfile.create("Organización")
    user = UserProfile.create("Usuario", organization_id=organization.id)
    active_project = ProjectContext.create("Proyecto activo", organization.id)
    other_project = ProjectContext.create("Otro proyecto", organization.id)
    context = AssistantContext(
        user=user,
        organization=organization,
        projects=(active_project, other_project),
        metadata={"active_project_id": active_project.id},
    )
    return context, active_project, other_project


def _handler(path: str):
    handler = object.__new__(server.NexusHandler)
    handler.path = path
    handler.command = "GET"
    handler.response = None
    handler._reject_untrusted_request = lambda: False
    handler._send_json = lambda data, status=200: setattr(handler, "response", (data, status))
    handler._json_safe = lambda value: value
    return handler


def _add(store: ReminderStore, message: str, **scope) -> Reminder:
    reminder = Reminder.create(
        message,
        datetime.now(timezone.utc) + timedelta(hours=1),
        **scope,
    )
    return store.add(reminder)


def test_reminder_collection_obeys_active_context_and_preserves_local_items(monkeypatch):
    context, active_project, other_project = _scope()
    store = ReminderStore(":memory:")
    try:
        local = _add(store, "Recordatorio local")
        active = _add(
            store,
            "Recordatorio del proyecto activo",
            user_id=context.user.id,
            organization_id=context.organization.id,
            project_id=active_project.id,
        )
        hidden_project = _add(
            store,
            "Recordatorio de otro proyecto",
            project_id=other_project.id,
        )
        hidden_user = _add(store, "Recordatorio de otro usuario", user_id="otro-usuario")
        scheduler = FakeScheduler()
        monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=context))
        monkeypatch.setattr(server, "assistant_services", SimpleNamespace(reminder_store=store))

        handler = _handler("/api/reminders")
        server.NexusHandler.do_GET(handler)

        payload, status = handler.response
        assert status == 200
        assert payload["count"] == 2
        assert payload["total"] == 4
        assert {item["id"] for item in payload["items"]} == {local.id, active.id}
        assert hidden_project.id not in {item["id"] for item in payload["items"]}
        assert hidden_user.id not in {item["id"] for item in payload["items"]}
        assert scheduler.cancelled == []
    finally:
        store.close()


def test_reminder_creation_inherits_active_context(monkeypatch):
    context, active_project, _other_project = _scope()
    store = ReminderStore(":memory:")
    scheduler = FakeScheduler()
    try:
        monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=context))
        monkeypatch.setattr(server, "assistant_services", SimpleNamespace(
            reminder_store=store,
            reminder_scheduler=scheduler,
        ))
        payload = {
            "message": "Revisar entrega",
            "trigger_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
        }
        body = json.dumps(payload).encode("utf-8")
        handler = _handler("/api/reminders")
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = BytesIO(body)

        server.NexusHandler._handle_reminder_create(handler)

        response, status = handler.response
        assert status == 201
        reminder = store.get(response["reminder"]["id"])
        assert reminder is not None
        assert reminder.user_id == context.user.id
        assert reminder.organization_id == context.organization.id
        assert reminder.project_id == active_project.id
        assert scheduler.scheduled == [reminder.id]
    finally:
        store.close()


def test_reminder_creation_rejects_invalid_active_project(monkeypatch):
    context, _active_project, _other_project = _scope()
    context = AssistantContext(
        user=context.user,
        organization=context.organization,
        projects=context.projects,
        metadata={"active_project_id": "deleted-project"},
    )
    store = ReminderStore(":memory:")
    scheduler = FakeScheduler()
    try:
        monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=context))
        monkeypatch.setattr(server, "assistant_services", SimpleNamespace(
            reminder_store=store,
            reminder_scheduler=scheduler,
        ))
        payload = {
            "message": "No debe programarse",
            "trigger_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
        }
        body = json.dumps(payload).encode("utf-8")
        handler = _handler("/api/reminders")
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = BytesIO(body)

        server.NexusHandler._handle_reminder_create(handler)

        response, status = handler.response
        assert status == 409
        assert response["success"] is False
        assert store.count() == 0
        assert scheduler.scheduled == []
    finally:
        store.close()


def test_reminder_delete_cannot_cancel_item_outside_active_context(monkeypatch):
    context, _active_project, other_project = _scope()
    store = ReminderStore(":memory:")
    try:
        hidden = _add(store, "Recordatorio privado", project_id=other_project.id)
        scheduler = FakeScheduler()
        context_store = SimpleNamespace(
            remove_user=lambda _id: None,
            remove_organization=lambda _id: None,
            remove_project=lambda _id: None,
        )
        monkeypatch.setattr(server, "engine", SimpleNamespace(
            assistant_context=context,
            context_store=context_store,
            task_store=SimpleNamespace(),
            process_store=SimpleNamespace(),
            rule_store=SimpleNamespace(),
            document_services=SimpleNamespace(document_service=SimpleNamespace()),
        ))
        monkeypatch.setattr(server, "assistant_services", SimpleNamespace(
            reminder_store=store,
            reminder_scheduler=scheduler,
        ))

        handler = _handler(f"/api/reminders/{hidden.id}")
        handler.command = "DELETE"
        server.NexusHandler.do_DELETE(handler)

        payload, status = handler.response
        assert status == 404
        assert payload["success"] is False
        assert scheduler.cancelled == []
        assert store.get(hidden.id) == hidden
    finally:
        store.close()


def test_unscoped_reminders_remain_available_without_context(monkeypatch):
    store = ReminderStore(":memory:")
    try:
        local = _add(store, "Recordatorio local")
        scoped = _add(store, "Recordatorio ajeno", user_id="otro-usuario")
        monkeypatch.setattr(server, "engine", SimpleNamespace(assistant_context=AssistantContext()))
        monkeypatch.setattr(server, "assistant_services", SimpleNamespace(reminder_store=store))

        handler = _handler("/api/reminders")
        server.NexusHandler.do_GET(handler)

        payload, status = handler.response
        assert status == 200
        assert {item["id"] for item in payload["items"]} == {local.id}
        assert scoped.id not in {item["id"] for item in payload["items"]}
    finally:
        store.close()
