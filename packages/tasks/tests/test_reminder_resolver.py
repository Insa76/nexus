from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from context import (
    AssistantContext,
    OrganizationProfile,
    ProjectContext,
    UserProfile,
)
from tasks.reminder_resolver import ReminderResolver
from tasks.reminder_store import ReminderStore
from tasks.reminders import Reminder


@pytest.fixture
def reminder_store():
    store = ReminderStore(":memory:")
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def scope():
    organization = OrganizationProfile.create("Organización de prueba")
    user = UserProfile.create(
        "Usuario de prueba",
        organization_id=organization.id,
    )
    project_a = ProjectContext.create("Proyecto A", organization.id)
    project_b = ProjectContext.create("Proyecto B", organization.id)

    return organization, user, project_a, project_b


def add_reminder(
    store: ReminderStore,
    *,
    message: str,
    user_id: str | None = None,
    organization_id: str | None = None,
    project_id: str | None = None,
) -> Reminder:
    reminder = Reminder.create(
        message=message,
        trigger_at=datetime.now(timezone.utc) + timedelta(hours=1),
        user_id=user_id,
        organization_id=organization_id,
        project_id=project_id,
    )
    return store.add(reminder)


def reminder_ids(items: list[Reminder]) -> set[str]:
    return {item.id for item in items}


def test_resolve_only_includes_reminders_from_active_project(
    reminder_store: ReminderStore,
    scope,
) -> None:
    organization, user, project_a, project_b = scope
    context = AssistantContext(
        user=user,
        organization=organization,
        projects=(project_a, project_b),
        metadata={"active_project_id": project_a.id},
    )

    active_project = add_reminder(
        reminder_store,
        message="Proyecto activo",
        user_id=user.id,
        organization_id=organization.id,
        project_id=project_a.id,
    )
    other_project_same_scope = add_reminder(
        reminder_store,
        message="Otro proyecto con mismo usuario y organización",
        user_id=user.id,
        organization_id=organization.id,
        project_id=project_b.id,
    )
    other_project_without_profile_scope = add_reminder(
        reminder_store,
        message="Otro proyecto sin usuario ni organización",
        project_id=project_b.id,
    )
    user_level = add_reminder(
        reminder_store,
        message="Recordatorio personal",
        user_id=user.id,
    )
    organization_level = add_reminder(
        reminder_store,
        message="Recordatorio organizacional",
        organization_id=organization.id,
    )
    unrelated = add_reminder(
        reminder_store,
        message="Sin relación con el contexto",
        user_id="otro-usuario",
        organization_id="otra-organizacion",
    )

    resolved = ReminderResolver(reminder_store).resolve(context)

    assert reminder_ids(resolved) == {
        active_project.id,
        user_level.id,
        organization_level.id,
    }
    assert other_project_same_scope.id not in reminder_ids(resolved)
    assert other_project_without_profile_scope.id not in reminder_ids(resolved)
    assert unrelated.id not in reminder_ids(resolved)


def test_explicit_no_active_project_excludes_all_project_reminders_even_if_user_matches(
    reminder_store: ReminderStore,
    scope,
) -> None:
    organization, user, project_a, project_b = scope
    context = AssistantContext(
        user=user,
        organization=organization,
        projects=(project_a, project_b),
        metadata={"active_project_id": None},
    )

    project_reminder = add_reminder(
        reminder_store,
        message="Asociado a proyecto",
        user_id=user.id,
        organization_id=organization.id,
        project_id=project_a.id,
    )
    user_level = add_reminder(
        reminder_store,
        message="Personal sin proyecto",
        user_id=user.id,
    )
    organization_level = add_reminder(
        reminder_store,
        message="Organizacional sin proyecto",
        organization_id=organization.id,
    )

    resolved = ReminderResolver(reminder_store).resolve(context)

    assert reminder_ids(resolved) == {user_level.id, organization_level.id}
    assert project_reminder.id not in reminder_ids(resolved)


def test_legacy_context_without_active_project_key_keeps_all_context_projects_visible(
    reminder_store: ReminderStore,
    scope,
) -> None:
    organization, user, project_a, project_b = scope
    context = AssistantContext(
        user=user,
        organization=organization,
        projects=(project_a, project_b),
        metadata={},
    )

    project_a_reminder = add_reminder(
        reminder_store,
        message="Proyecto A",
        project_id=project_a.id,
    )
    project_b_reminder = add_reminder(
        reminder_store,
        message="Proyecto B",
        project_id=project_b.id,
    )

    resolved = ReminderResolver(reminder_store).resolve(context)

    assert reminder_ids(resolved) == {
        project_a_reminder.id,
        project_b_reminder.id,
    }


def test_invalid_active_project_fails_closed_for_project_reminders(
    reminder_store: ReminderStore,
    scope,
) -> None:
    organization, user, project_a, project_b = scope
    context = AssistantContext(
        user=user,
        organization=organization,
        projects=(project_a, project_b),
        metadata={"active_project_id": "project-does-not-exist"},
    )

    project_reminder = add_reminder(
        reminder_store,
        message="Proyecto con scope inválido",
        user_id=user.id,
        organization_id=organization.id,
        project_id=project_a.id,
    )
    user_level = add_reminder(
        reminder_store,
        message="Personal sin proyecto",
        user_id=user.id,
    )

    resolved = ReminderResolver(reminder_store).resolve(context)

    assert reminder_ids(resolved) == {user_level.id}
    assert project_reminder.id not in reminder_ids(resolved)


def test_local_relevant_returns_only_unscoped_reminders(
    reminder_store: ReminderStore,
) -> None:
    local = add_reminder(reminder_store, message="Recordatorio local")
    scoped = add_reminder(
        reminder_store,
        message="Recordatorio de otro usuario",
        user_id="otro-usuario",
    )

    resolved = ReminderResolver(reminder_store).local_relevant()

    assert reminder_ids(resolved) == {local.id}
    assert scoped.id not in reminder_ids(resolved)
