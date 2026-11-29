from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from tasks.capability import TaskCapability
from tasks.models import Task


@dataclass(frozen=True, slots=True)
class TaskCognitiveResult:
    tasks: tuple[Task, ...]
    metadata: dict[str, Any]


class TaskCognitiveAccess:
    """Cognitive Core access to task information, without store coupling."""
    def __init__(self, capability: TaskCapability, *, profile_mode: str = "local_single_user") -> None:
        if profile_mode not in {"local_single_user", "multi_user"}:
            raise ValueError(f"Unsupported NEXUS profile mode: {profile_mode}")
        self._capability = capability
        self._profile_mode = profile_mode

    def _visible_tasks(self, context: object | None) -> list[Task]:
        # The local desktop may hold an empty AssistantContext instance. Treat
        # that exactly like the absence of a context, otherwise unscoped local
        # tasks disappear merely because the context object exists.
        has_scope = bool(
            getattr(context, "user", None)
            or getattr(context, "organization", None)
            or getattr(context, "projects", ())
        )
        if context is None or not has_scope:
            return self._capability.local_relevant()

        scoped = self._capability.relevant(context=context)
        if self._profile_mode == "multi_user":
            # En el futuro multiusuario, los registros sin propietario nunca
            # se mezclan con el contexto activo: quedan aislados por defecto.
            return scoped

        # En V1 personal se conservan visibles los registros locales previos
        # aun cuando el usuario tenga un contexto de trabajo seleccionado.
        local = self._capability.local_relevant()
        visible_by_id = {task.id: task for task in scoped}
        visible_by_id.update({task.id: task for task in local})
        return list(visible_by_id.values())

    def create(self, *, title: str, description: str | None = None, priority: str = "normal", user_id: str | None = None, organization_id: str | None = None, project_id: str | None = None, due_at=None) -> Task:
        return self._capability.create(title=title, description=description, priority=priority, user_id=user_id, organization_id=organization_id, project_id=project_id, due_at=due_at)

    def find_relevant(self, *, context: object | None) -> TaskCognitiveResult:
        tasks = self._visible_tasks(context)
        return TaskCognitiveResult(tuple(tasks), {"operation": "tasks.find_relevant", "count": len(tasks)})

    def get(self, task_id: str, *, context: object | None) -> Task | None:
        # Resolve by ID from the persistent store, then enforce the same
        # visibility rules as list(). This avoids silently treating an
        # existing task as missing merely because it was unscoped locally.
        task = self._capability.get(task_id)
        if task is None:
            return None
        visible = self._visible_tasks(context)
        return task if any(item.id == task_id for item in visible) else None

    def list(self, *, context: object | None) -> tuple[Task, ...]:
        tasks = self._visible_tasks(context)
        return tuple(tasks)