from context import AssistantContext, OrganizationProfile
from engine.cognitive_capabilities import CognitiveCapabilityRouter
from tasks import Task, TaskCapability, TaskCognitiveAccess, TaskResolver, TaskStore


def test_router_exposes_and_invokes_task_operations() -> None:
    store = TaskStore()
    organization = OrganizationProfile.create("Acme")
    task = Task.create("Preparar informe", organization_id=organization.id)
    store.add(task)
    access = TaskCognitiveAccess(TaskCapability(store, TaskResolver(store)))
    router = CognitiveCapabilityRouter(task_access=access)

    assert {item.action for item in router.available_operations()} == {
        "tasks.create", "tasks.find_relevant", "tasks.get", "tasks.list",
        "tasks.update", "tasks.transition",
    }
    context = AssistantContext(organization=organization)
    invocation = router.select(action="tasks.find_relevant")
    assert invocation is not None
    result = router.invoke(invocation, context={}, assistant_context=context)
    assert [item.id for item in result.tasks] == [task.id]
    summary = router.summarize_operation_result(result, operation="tasks.find_relevant")
    assert summary["result_count"] == 1
    store.close()

def test_router_creates_task_without_assistant_context():
    store = TaskStore()
    access = TaskCognitiveAccess(TaskCapability(store, TaskResolver(store)))
    router = CognitiveCapabilityRouter(task_access=access)
    invocation = router.select(action="tasks.create", parameters={"title": "Validar memoria"})
    assert invocation is not None
    task = router.invoke(invocation, context={}, assistant_context=None)
    assert task.title == "Validar memoria"
    assert task.id
    store.close()


def test_task_get_returns_exact_persisted_task():
    store = TaskStore()
    task = Task.create("Validar persistencia", priority="high")
    store.add(task)
    access = TaskCognitiveAccess(TaskCapability(store, TaskResolver(store)))
    router = CognitiveCapabilityRouter(task_access=access)
    invocation = router.select(action="tasks.get", parameters={"task_id": task.id})
    assert invocation is not None
    result = router.invoke(invocation, context={}, assistant_context=AssistantContext())
    assert result == task
    store.close()


def test_create_list_and_get_share_the_same_local_store_with_empty_context():
    store = TaskStore()
    access = TaskCognitiveAccess(TaskCapability(store, TaskResolver(store)))
    router = CognitiveCapabilityRouter(task_access=access)
    empty_context = AssistantContext()

    create_call = router.select(
        action="tasks.create",
        parameters={"title": "Validar persistencia NEXUS6 V2", "priority": "high"},
    )
    assert create_call is not None
    created = router.invoke(create_call, context={}, assistant_context=empty_context)

    list_call = router.select(action="tasks.list")
    assert list_call is not None
    listed = router.invoke(list_call, context={}, assistant_context=empty_context)
    assert [item.id for item in listed] == [created.id]

    get_call = router.select(action="tasks.get", parameters={"task_id": created.id})
    assert get_call is not None
    fetched = router.invoke(get_call, context={}, assistant_context=empty_context)
    assert fetched == created
    store.close()


def test_local_unscoped_task_survives_store_reopen_and_is_visible_with_active_context(tmp_path):
    from context import UserProfile

    db_path = tmp_path / "assistant.db"
    original = Task.create("Validar persistencia NEXUS6 V2", priority="high")
    first_store = TaskStore(db_path)
    first_access = TaskCognitiveAccess(TaskCapability(first_store, TaskResolver(first_store)))
    assert first_access.create(
        title=original.title,
        priority=original.priority,
    ).id
    persisted_id = first_store.list()[0].id
    first_store.close()

    reopened_store = TaskStore(db_path)
    reopened_access = TaskCognitiveAccess(TaskCapability(reopened_store, TaskResolver(reopened_store)))
    active_context = AssistantContext(user=UserProfile.create("Perfil local activo"))

    assert [task.id for task in reopened_access.list(context=active_context)] == [persisted_id]
    assert reopened_access.get(persisted_id, context=active_context) is not None
    reopened_store.close()
