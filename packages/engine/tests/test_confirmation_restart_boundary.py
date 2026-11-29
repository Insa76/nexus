from __future__ import annotations

import asyncio

from bootstrap.bootstrap import build_engine
from context import AssistantContext, OrganizationProfile, ProjectContext, UserProfile
from planner.intent import Intent


class FixedIntentProvider:
    async def recognize(self, text, capabilities=None, context=None):
        return Intent(
            action="tasks.create",
            confidence=1.0,
            parameters={"title": "No ejecutar tras reinicio"},
            original_text=text,
        )


def _context() -> AssistantContext:
    organization = OrganizationProfile.create("Restart Test Org")
    user = UserProfile.create("Restart Test User", organization_id=organization.id)
    project = ProjectContext.create("Restart Test Project", organization.id)
    return AssistantContext(
        user=user,
        organization=organization,
        projects=(project,),
        metadata={"active_project_id": project.id},
    )


def _build_engine(monkeypatch, tmp_path):
    for key, filename in (
        ("NEXUS_ASSISTANT_DB_PATH", "assistant.sqlite3"),
        ("NEXUS_SECURITY_DB_PATH", "security.sqlite3"),
        ("NEXUS_SEMANTIC_MEMORY_DB_PATH", "semantic.sqlite3"),
        ("NEXUS_EXECUTIONS_DB_PATH", "executions.sqlite3"),
    ):
        monkeypatch.setenv(key, str(tmp_path / filename))
    engine = build_engine(assistant_context=_context())
    engine._intent_provider = FixedIntentProvider()
    return engine


def test_pending_confirmation_token_is_invalid_after_engine_restart(monkeypatch, tmp_path):
    first_engine = _build_engine(monkeypatch, tmp_path)
    proposal = asyncio.run(first_engine.execute("Crear tarea"))

    assert proposal.success is True
    assert proposal.metadata["confirmation_required"] is True
    token = proposal.metadata["confirmation_token"]
    assert first_engine.task_store.count() == 0

    # A fresh Engine instance models a process restart. Pending approvals are
    # deliberately ephemeral; restart must never replay an unconfirmed write.
    restarted_engine = _build_engine(monkeypatch, tmp_path)
    result = restarted_engine.confirm_cognitive_operation(token, approved=True)

    assert result.success is False
    assert result.output["status"] == "not_found"
    assert restarted_engine.task_store.count() == 0
