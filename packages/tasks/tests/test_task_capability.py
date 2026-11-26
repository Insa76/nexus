from context import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from tasks import Task, TaskCapability, TaskCognitiveAccess, TaskResolver, TaskStore, TaskStatus


def test_task_capability_resolves_only_active_context_and_transitions() -> None:
    store = TaskStore()
    organization = OrganizationProfile.create("Acme")
    user = UserProfile.create("Ana", organization_id=organization.id)
    project = ProjectContext.create("Proyecto", organization.id)
    context = AssistantContext(user=user, organization=organization, projects=(project,))
    relevant = Task.create("Relevante", organization_id=organization.id)
    unrelated = Task.create("Ajena", organization_id="other")
    store.add(relevant)
    store.add(unrelated)
    capability = TaskCapability(store, TaskResolver(store))
    access = TaskCognitiveAccess(capability)

    result = access.find_relevant(context=context)
    assert [task.id for task in result.tasks] == [relevant.id]
    updated = capability.transition(relevant.id, TaskStatus.IN_PROGRESS)
    assert updated.status is TaskStatus.IN_PROGRESS
    assert access.get(relevant.id, context=context) == updated
    store.close()

def test_local_context_can_resolve_unscoped_tasks_only():
    store = TaskStore()
    local = Task.create("Local")
    foreign = Task.create("Otra organización", organization_id="foreign")
    store.add(local)
    store.add(foreign)
    capability = TaskCapability(store, TaskResolver(store))
    from context import AssistantContext
    assert [task.id for task in capability.local_relevant()] == [local.id]
    store.close()


def test_resolver_keeps_unscoped_local_tasks_visible_with_empty_assistant_context():
    store = TaskStore()
    task = Task.create("Validar persistencia NEXUS6 V2", priority="high")
    store.add(task)
    capability = TaskCapability(store, TaskResolver(store))
    access = TaskCognitiveAccess(capability)

    # Bootstrap may provide an empty context object rather than None.
    empty_context = AssistantContext()
    assert [item.id for item in access.list(context=empty_context)] == [task.id]
    assert access.get(task.id, context=empty_context) == task
    store.close()


def test_active_context_keeps_unscoped_local_tasks_visible_without_exposing_foreign_tasks():
    store = TaskStore()
    organization = OrganizationProfile.create("Organización activa")
    user = UserProfile.create("Usuario activo", organization_id=organization.id)
    context = AssistantContext(user=user, organization=organization)

    local_task = Task.create("Tarea local anterior", priority="high")
    scoped_task = Task.create("Tarea de la organización", organization_id=organization.id)
    foreign_task = Task.create("Tarea ajena", organization_id="otra-organizacion")
    for task in (local_task, scoped_task, foreign_task):
        store.add(task)

    access = TaskCognitiveAccess(TaskCapability(store, TaskResolver(store)))
    visible = access.list(context=context)

    assert {task.id for task in visible} == {local_task.id, scoped_task.id}
    assert access.get(local_task.id, context=context) == local_task
    assert access.get(foreign_task.id, context=context) is None
    store.close()


def test_multi_user_mode_does_not_merge_unscoped_local_tasks_into_active_context():
    store = TaskStore()
    organization = OrganizationProfile.create("Tenant activo")
    user = UserProfile.create("Usuario", organization_id=organization.id)
    context = AssistantContext(user=user, organization=organization)
    unscoped = Task.create("Registro local sin propietario")
    scoped = Task.create("Registro del tenant", organization_id=organization.id)
    store.add(unscoped)
    store.add(scoped)
    access = TaskCognitiveAccess(
        TaskCapability(store, TaskResolver(store)),
        profile_mode="multi_user",
    )
    assert [item.id for item in access.list(context=context)] == [scoped.id]
    assert access.get(unscoped.id, context=context) is None
    store.close()
