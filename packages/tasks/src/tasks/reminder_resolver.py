from __future__ import annotations

from context import AssistantContext, project_ids_for_context

from tasks.reminders import Reminder
from tasks.reminder_store import ReminderStore


class ReminderResolver:
    """Resolves reminders relevant to an assistant context."""

    def __init__(self, store: ReminderStore) -> None:
        self._store = store

    def local_relevant(self) -> list[Reminder]:
        """Return unscoped reminders owned by the local desktop profile."""
        return [
            reminder
            for reminder in self._store.list()
            if reminder.user_id is None
            and reminder.organization_id is None
            and reminder.project_id is None
        ]

    def resolve(self, context: AssistantContext) -> list[Reminder]:
        reminders = self._store.list()

        user = context.user
        organization = context.organization
        project_ids = project_ids_for_context(context)

        resolved: list[Reminder] = []

        for reminder in reminders:
            # Los recursos ligados a un proyecto solo son visibles
            # dentro del proyecto activo; no heredan visibilidad global
            # por coincidir también el usuario o la organización.
            if reminder.project_id is not None:
                if reminder.project_id in project_ids:
                    resolved.append(reminder)
                continue

            if user is not None and reminder.user_id == user.id:
                resolved.append(reminder)
                continue

            if (
                organization is not None
                and reminder.organization_id == organization.id
            ):
                resolved.append(reminder)
                continue

        return resolved
