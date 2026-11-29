from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from context import AssistantContext
from tasks.capability import TaskCapability
from tasks.models import Task, TaskStatus


@dataclass(frozen=True, slots=True)
class TaskCognitiveResult:
    tasks: tuple[Task, ...]
    metadata: dict[str, Any]


class TaskCognitiveAccess:
    """Cognitive Core access to tasks, preserving the local single-user profile."""

    def __init__(self, capability: TaskCapability, *, profile_mode: str = "local_single_user") -> None:
        if profile_mode not in {"local_single_user", "multi_user"}:
            raise ValueError(f"Unsupported NEXUS profile mode: {profile_mode}")
        self._capability = capability
        self._profile_mode = profile_mode

    def visible_tasks_for_context(self, context: object | None) -> tuple[Task, ...]:
        """Return tasks visible to cognitive execution for the given context.

        REST uses this same policy so local single-user tasks are not hidden
        from the Console while remaining available to the assistant.
        """
        return tuple(self._visible_tasks(context))

    def _visible_tasks(self, context: object | None) -> list[Task]:
        has_scope = bool(
            getattr(context, "user", None)
            or getattr(context, "organization", None)
            or getattr(context, "projects", ())
        )
        if context is None or not has_scope:
            return self._capability.local_relevant()

        scoped = self._capability.relevant(context=context)
        if self._profile_mode == "multi_user":
            return scoped

        local = self._capability.local_relevant()
        visible_by_id = {task.id: task for task in scoped}
        visible_by_id.update({task.id: task for task in local})
        return list(visible_by_id.values())

    def create(
        self, *, title: str, description: str | None = None,
        priority: str = "normal", user_id: str | None = None,
        organization_id: str | None = None, project_id: str | None = None,
        due_at: datetime | None = None,
    ) -> Task:
        return self._capability.create(
            title=title, description=description, priority=priority,
            user_id=user_id, organization_id=organization_id,
            project_id=project_id, due_at=due_at,
        )

    def create_for_context(
        self, *, context: AssistantContext, title: str,
        description: str | None = None, priority: str = "normal",
        due_at: datetime | None = None,
    ) -> Task:
        return self._capability.create_for_context(
            context=context, title=title, description=description,
            priority=priority, due_at=due_at,
        )

    def update(
        self, task_reference: str, *, context: AssistantContext,
        title: str | None = None, description: str | None = None,
        priority: str | None = None,
    ) -> Task | None:
        return self._capability.update_for_context(
            task_reference, context=context, title=title,
            description=description, priority=priority,
        )

    def transition(
        self, task_reference: str, target: TaskStatus, *, context: AssistantContext,
    ) -> Task | None:
        return self._capability.transition_for_context(
            task_reference, target, context=context,
        )

    def find_relevant(self, *, context: object | None) -> TaskCognitiveResult:
        tasks = self._visible_tasks(context)
        return TaskCognitiveResult(tuple(tasks), {"operation": "tasks.find_relevant", "count": len(tasks)})

    def get(self, task_id: str, *, context: object | None) -> Task | None:
        visible = self._visible_tasks(context)
        by_id = next((task for task in visible if task.id == task_id), None)
        if by_id is not None:
            return by_id
        normalized = task_id.strip().casefold()
        matches = [task for task in visible if task.title.strip().casefold() == normalized]
        return matches[0] if normalized and len(matches) == 1 else None

    def list(self, *, context: object | None) -> tuple[Task, ...]:
        return tuple(self._visible_tasks(context))
