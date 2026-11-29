import asyncio

from bootstrap.bootstrap import build_engine
from context import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from planner.intent import Intent
from processes.models import ProcessStatus
from rules.models import RuleStatus
from tasks import TaskStore, TaskStatus


class FixedIntentProvider:
    def __init__(self, action: str, parameters: dict):
        self.action = action
        self.parameters = parameters

    async def recognize(self, text, capabilities=None, context=None):
        return Intent(
            action=self.action,
            confidence=1.0,
            parameters=self.parameters,
            original_text=text,
        )


def _context():
    organization = OrganizationProfile.create("NEXUS Test Org")
    user = UserProfile.create("Test User", organization_id=organization.id)
    project = ProjectContext.create("NEXUS Test Project", organization.id)
    return AssistantContext(
        user=user,
        organization=organization,
        projects=(project,),
        metadata={"active_project_id": project.id},
    )


def _build_engine(monkeypatch, tmp_path, action, parameters):
    for key, filename in (
        ("NEXUS_ASSISTANT_DB_PATH", "assistant.sqlite3"),
        ("NEXUS_SECURITY_DB_PATH", "security.sqlite3"),
        ("NEXUS_SEMANTIC_MEMORY_DB_PATH", "semantic.sqlite3"),
        ("NEXUS_EXECUTIONS_DB_PATH", "executions.sqlite3"),
    ):
        monkeypatch.setenv(key, str(tmp_path / filename))
    engine = build_engine(assistant_context=_context())
    engine._intent_provider = FixedIntentProvider(action, parameters)
    return engine


def test_task_create_is_queued_until_explicit_confirmation(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "tasks.create", {"title": "Prepare V1 release", "priority": "high"})
    proposal = asyncio.run(engine.execute("Crear tarea para preparar V1"))

    assert proposal.success is True
    assert proposal.metadata["confirmation_required"] is True
    assert engine.task_store.count() == 0

    confirmed = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved=True)
    assert confirmed.success is True
    tasks = engine.task_store.list()
    assert len(tasks) == 1
    assert tasks[0].title == "Prepare V1 release"
    assert tasks[0].project_id == engine.assistant_context.projects[0].id


def test_rejected_proposal_does_not_write(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "rules.create", {"name": "Regla rechazada"})
    proposal = asyncio.run(engine.execute("Crear regla"))
    rejected = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved=False)

    assert rejected.success is True
    assert rejected.output["status"] == "cancelled"
    assert engine.rule_store.count() == 0


def test_proposal_is_invalidated_when_context_changes(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "tasks.create", {"title": "Tarea de contexto"})
    proposal = asyncio.run(engine.execute("Crear tarea"))
    other = _context()
    engine.set_assistant_context(other)

    result = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved=True)
    assert result.success is False
    assert result.output["status"] == "scope_changed"
    assert engine.task_store.count() == 0


def test_confirmation_rechecks_authorization(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "processes.create", {"name": "Proceso protegido"})
    proposal = asyncio.run(engine.execute("Crear proceso"))

    def deny(_invocation):
        raise PermissionError("denegado en revalidación")

    engine.cognitive_capability_router.authorize_invocation = deny
    result = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved=True)
    assert result.success is False
    assert result.output["status"] == "unauthorized"
    assert engine.process_store.count() == 0


def test_invalid_task_proposal_does_not_issue_token(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "tasks.create", {"title": "   "})
    result = asyncio.run(engine.execute("Crear tarea sin título"))

    assert result.success is False
    assert result.output["status"] == "invalid_parameters"
    assert result.metadata.get("confirmation_token") is None
    assert engine._pending_cognitive_operations == {}


def test_confirmation_token_is_single_use(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "tasks.create", {"title": "Una sola vez"})
    proposal = asyncio.run(engine.execute("Crear tarea"))
    token = proposal.metadata["confirmation_token"]

    first = engine.confirm_cognitive_operation(token, approved=True)
    second = engine.confirm_cognitive_operation(token, approved=True)

    assert first.success is True
    assert second.success is False
    assert second.output["status"] == "not_found"
    assert engine.task_store.count() == 1


def test_confirmation_requires_boolean_approval(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "tasks.create", {"title": "Aprobación estricta"})
    proposal = asyncio.run(engine.execute("Crear tarea"))
    result = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved="yes")

    assert result.success is False
    assert result.output["status"] == "invalid_approval"
    assert engine.task_store.count() == 0


def test_task_update_and_transition_require_confirmation(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "tasks.update", {
        "task_reference": "Tarea base", "priority": "urgent",
    })
    task = engine.task_cognitive_access.create_for_context(
        context=engine.assistant_context, title="Tarea base",
    )
    proposal = asyncio.run(engine.execute("Cambiar prioridad"))
    assert proposal.metadata["confirmation_required"] is True
    assert engine.task_store.get(task.id).priority == "normal"
    updated = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved=True)
    assert updated.success is True
    assert engine.task_store.get(task.id).priority == "urgent"

    engine._intent_provider = FixedIntentProvider(
        "tasks.transition", {"task_reference": "Tarea base", "target_status": "in_progress"},
    )
    transition = asyncio.run(engine.execute("Iniciar tarea"))
    assert transition.metadata["confirmation_required"] is True
    assert engine.task_store.get(task.id).status.value == "pending"
    completed = engine.confirm_cognitive_operation(transition.metadata["confirmation_token"], approved=True)
    assert completed.success is True
    assert engine.task_store.get(task.id).status == TaskStatus.IN_PROGRESS


def test_process_create_and_transition_require_confirmation(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "processes.create", {"name": "Onboarding"})
    proposal = asyncio.run(engine.execute("Crear proceso de onboarding"))
    assert proposal.metadata["confirmation_required"] is True
    assert engine.process_store.count() == 0

    created = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved=True)
    assert created.success is True
    process = engine.process_store.list()[0]
    assert process.project_id == engine.assistant_context.projects[0].id

    engine._intent_provider = FixedIntentProvider(
        "processes.transition", {"process_reference": process.name, "target_status": "in_progress"},
    )
    transition = asyncio.run(engine.execute("Iniciar proceso onboarding"))
    assert transition.metadata["confirmation_required"] is True
    assert engine.process_store.get(process.id).status == ProcessStatus.PENDING
    updated = engine.confirm_cognitive_operation(transition.metadata["confirmation_token"], approved=True)
    assert updated.success is True
    assert engine.process_store.get(process.id).status == ProcessStatus.IN_PROGRESS


def test_rule_create_update_and_deactivate_require_confirmation(monkeypatch, tmp_path):
    engine = _build_engine(monkeypatch, tmp_path, "rules.create", {"name": "Aprobación previa"})
    proposal = asyncio.run(engine.execute("Crear regla"))
    assert proposal.metadata["confirmation_required"] is True
    created = engine.confirm_cognitive_operation(proposal.metadata["confirmation_token"], approved=True)
    assert created.success is True
    rule = engine.rule_store.list()[0]
    assert rule.status == RuleStatus.ACTIVE

    engine._intent_provider = FixedIntentProvider(
        "rules.update", {"rule_reference": rule.name, "description": "Descripción corregida"},
    )
    update = asyncio.run(engine.execute("Actualizar regla"))
    assert update.metadata["confirmation_required"] is True
    updated = engine.confirm_cognitive_operation(update.metadata["confirmation_token"], approved=True)
    assert updated.success is True
    assert engine.rule_store.get(rule.id).description == "Descripción corregida"

    engine._intent_provider = FixedIntentProvider(
        "rules.set_status", {"rule_reference": rule.name, "target_status": "inactive"},
    )
    deactivate = asyncio.run(engine.execute("Desactivar regla"))
    assert deactivate.metadata["confirmation_required"] is True
    done = engine.confirm_cognitive_operation(deactivate.metadata["confirmation_token"], approved=True)
    assert done.success is True
    assert engine.rule_store.get(rule.id).status == RuleStatus.INACTIVE
