from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from context import AssistantContext, project_ids_for_context
from tasks.lifecycle import transition_task
from tasks.models import Task, TaskStatus
from tasks.resolver import TaskResolver
from tasks.store import TaskStore


@dataclass(slots=True)
class TaskCapability:
    """Assistant-facing contract for task lifecycle and retrieval."""

    store: TaskStore
    resolver: TaskResolver

    @staticmethod
    def _text(value: str, field: str, maximum: int, *, required: bool = True) -> str | None:
        if value is None and not required:
            return None
        if not isinstance(value, str):
            raise ValueError(f"El campo '{field}' debe ser texto.")
        cleaned = value.strip()
        if required and not cleaned:
            raise ValueError(f"El campo '{field}' es obligatorio.")
        if len(cleaned) > maximum:
            raise ValueError(f"El campo '{field}' supera {maximum} caracteres.")
        return cleaned or None

    def create(
        self, *, title: str, description: str | None = None,
        priority: str = "normal", user_id: str | None = None,
        organization_id: str | None = None, project_id: str | None = None,
        due_at: datetime | None = None,
    ) -> Task:
        title = self._text(title, "title", 200)
        description = self._text(description, "description", 4000, required=False)
        if priority not in {"low", "normal", "high", "urgent"}:
            raise ValueError("La prioridad debe ser low, normal, high o urgent.")
        return self.store.add(Task.create(
            title=title, description=description, priority=priority,
            user_id=user_id, organization_id=organization_id,
            project_id=project_id, due_at=due_at,
        ))

    def create_for_context(
        self, *, title: str, context: AssistantContext,
        description: str | None = None, priority: str = "normal",
        due_at: datetime | None = None,
    ) -> Task:
        active_project_id = context.metadata.get("active_project_id")
        allowed_projects = project_ids_for_context(context)
        if active_project_id is not None and active_project_id not in allowed_projects:
            raise ValueError("El proyecto activo no pertenece al contexto actual.")
        return self.create(
            title=title, description=description, priority=priority,
            user_id=context.user.id if context.user else None,
            organization_id=context.organization.id if context.organization else None,
            project_id=active_project_id, due_at=due_at,
        )

    def get(self, task_id: str) -> Task | None:
        return self.store.get(task_id)

    def get_for_context(self, task_reference: str, *, context: AssistantContext) -> Task | None:
        visible = self.resolver.resolve(context)
        by_id = next((task for task in visible if task.id == task_reference), None)
        if by_id is not None:
            return by_id
        normalized = task_reference.strip().casefold()
        matches = [task for task in visible if task.title.strip().casefold() == normalized]
        return matches[0] if normalized and len(matches) == 1 else None

    def list(self) -> list[Task]:
        return self.store.list()

    def relevant(self, *, context: AssistantContext) -> list[Task]:
        return self.resolver.resolve(context)

    def local_relevant(self) -> list[Task]:
        """Returns only unscoped tasks for the single-user local desktop profile."""
        return [task for task in self.store.list() if task.user_id is None and task.organization_id is None and task.project_id is None]

    def update(self, task: Task) -> Task:
        return self.store.update(task)

    def update_for_context(
        self, task_reference: str, *, context: AssistantContext,
        title: str | None = None, description: str | None = None,
        priority: str | None = None,
    ) -> Task | None:
        task = self.get_for_context(task_reference, context=context)
        if task is None:
            return None
        changes: dict[str, object] = {}
        if title is not None:
            changes["title"] = self._text(title, "title", 200)
        if description is not None:
            changes["description"] = self._text(description, "description", 4000, required=False)
        if priority is not None:
            if priority not in {"low", "normal", "high", "urgent"}:
                raise ValueError("La prioridad debe ser low, normal, high o urgent.")
            changes["priority"] = priority
        if not changes:
            raise ValueError("No se indicó ningún campo para actualizar.")
        return self.store.update(replace(task, **changes))

    def transition(self, task_id: str, status: TaskStatus) -> Task:
        task = self.store.get(task_id)
        if task is None:
            raise KeyError(f"Task not found: {task_id}")
        return self.store.update(transition_task(task, status))

    def transition_for_context(
        self, task_reference: str, target: TaskStatus, *, context: AssistantContext,
    ) -> Task | None:
        task = self.get_for_context(task_reference, context=context)
        if task is None:
            return None
        return self.store.update(transition_task(task, target))

    def remove(self, task_id: str) -> Task | None:
        return self.store.remove(task_id)
