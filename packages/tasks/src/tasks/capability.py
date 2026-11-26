from __future__ import annotations

from dataclasses import dataclass
from context import AssistantContext
from tasks.lifecycle import transition_task
from tasks.models import Task, TaskStatus
from tasks.resolver import TaskResolver
from tasks.store import TaskStore


@dataclass(slots=True)
class TaskCapability:
    """Assistant-facing contract for task lifecycle and retrieval."""
    store: TaskStore
    resolver: TaskResolver

    def create(self, *, title: str, description: str | None = None, priority: str = "normal", user_id: str | None = None, organization_id: str | None = None, project_id: str | None = None, due_at=None) -> Task:
        return self.store.add(Task.create(title, description, priority, user_id, organization_id, project_id, due_at))

    def get(self, task_id: str) -> Task | None:
        return self.store.get(task_id)

    def list(self) -> list[Task]:
        return self.store.list()

    def relevant(self, *, context: AssistantContext) -> list[Task]:
        return self.resolver.resolve(context)

    def local_relevant(self) -> list[Task]:
        """Returns only unscoped tasks for the single-user local desktop profile."""
        return [task for task in self.store.list() if task.user_id is None and task.organization_id is None and task.project_id is None]

    def update(self, task: Task) -> Task:
        return self.store.update(task)

    def transition(self, task_id: str, status: TaskStatus) -> Task:
        task = self.store.get(task_id)
        if task is None:
            raise KeyError(f"Task not found: {task_id}")
        return self.store.update(transition_task(task, status))

    def remove(self, task_id: str) -> Task | None:
        return self.store.remove(task_id)