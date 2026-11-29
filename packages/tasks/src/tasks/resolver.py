from __future__ import annotations

from context import AssistantContext, project_ids_for_context

from tasks.models import Task
from tasks.store import TaskStore


class TaskResolver:
    """Resolves tasks relevant to an assistant context."""

    def __init__(self, store: TaskStore) -> None:
        self._store = store

    def resolve(self, context: AssistantContext) -> list[Task]:
        tasks = self._store.list()

        user = context.user
        organization = context.organization
        project_ids = project_ids_for_context(context)

        resolved: list[Task] = []

        for task in tasks:
            # Los recursos ligados a un proyecto solo son visibles
            # dentro del proyecto activo; no heredan visibilidad global
            # por coincidir también el usuario o la organización.
            if task.project_id is not None:
                if task.project_id in project_ids:
                    resolved.append(task)
                continue

            if user is not None and task.user_id == user.id:
                resolved.append(task)
                continue

            if (
                organization is not None
                and task.organization_id == organization.id
            ):
                resolved.append(task)
                continue


        return resolved
