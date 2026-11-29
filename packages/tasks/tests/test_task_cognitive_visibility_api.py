from __future__ import annotations

from types import SimpleNamespace

from context import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from tasks import Task
from tasks.cognitive import TaskCognitiveAccess


class FakeTaskCapability:
    def __init__(self, scoped, local):
        self._scoped = list(scoped)
        self._local = list(local)

    def relevant(self, *, context):
        return list(self._scoped)

    def local_relevant(self):
        return list(self._local)


def test_visible_tasks_for_context_preserves_local_single_user_policy():
    organization = OrganizationProfile.create("Org")
    user = UserProfile.create("User", organization_id=organization.id)
    project = ProjectContext.create("Project", organization.id)
    context = AssistantContext(user=user, organization=organization, projects=(project,))
    scoped_task = Task.create("Scoped", project_id=project.id)
    local_task = Task.create("Local")
    capability = FakeTaskCapability((scoped_task,), (local_task,))

    local_access = TaskCognitiveAccess(capability, profile_mode="local_single_user")
    multi_user_access = TaskCognitiveAccess(capability, profile_mode="multi_user")

    assert set(local_access.visible_tasks_for_context(context)) == {scoped_task, local_task}
    assert multi_user_access.visible_tasks_for_context(context) == (scoped_task,)
