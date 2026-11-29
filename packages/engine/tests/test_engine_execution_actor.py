from unittest.mock import AsyncMock, MagicMock

import pytest

from context import AssistantContext, OrganizationProfile, UserProfile
from engine.engine import Engine
from memory.conversation_memory import ConversationMemory
from planner.intent import Intent
from planner.plan import ExecutionPlan, PlanStep
from runtime.execution_result import ExecutionResult


@pytest.mark.asyncio
async def test_configured_security_actor_takes_precedence_over_profile_user(tmp_path):
    profile_user = UserProfile.create(
        name="Usuario contextual",
        organization_id="org-smoke",
    )
    assistant_context = AssistantContext(user=profile_user)

    runtime = MagicMock()
    runtime.tool_registry.describe.return_value = []
    runtime.tool_registry.resolve.return_value = MagicMock()
    runtime.execute = AsyncMock(
        return_value=ExecutionResult(
            success=True,
            message="Acción completada.",
            output={"time": "12:00"},
            metadata={},
        ),
    )

    intent_provider = MagicMock()
    intent_provider.recognize = AsyncMock(
        return_value=Intent(
            action="system.get_time",
            confidence=1.0,
            parameters={},
            original_text="¿Qué hora es?",
        ),
    )

    engine = Engine(
        runtime=runtime,
        intent_provider=intent_provider,
        assistant_context=assistant_context,
        default_actor_id="local-console",
        default_actor_type="system",
        conversation_memory=ConversationMemory(tmp_path / "conversation.db"),
    )

    decision = MagicMock()
    decision.decision_id = "decision-security-actor-test"
    decision.selected_action = "system.get_time"
    decision.confidence = 1.0
    decision.reason = "Acción local permitida."
    decision.requires_execution = True
    decision.alternatives = []
    decision.metadata = {}
    decision.is_executable = True
    engine.decision_engine.decide = MagicMock(return_value=decision)

    def create_plan(objective, intent):
        return ExecutionPlan(
            objective_id=objective.id,
            steps=[
                PlanStep(
                    id="step-security-actor-test",
                    name="Obtener hora",
                    description="Consulta determinista de hora.",
                    action="system.get_time",
                )
            ],
        )

    engine._planner.create_plan = MagicMock(side_effect=create_plan)

    await engine.execute("¿Qué hora es?")

    runtime.execute.assert_awaited_once()
    execution_context = runtime.execute.await_args.args[0]
    assert execution_context.actor_id == "local-console"
    assert execution_context.actor_type == "system"

    engine.conversation_memory.close()


def test_context_switch_does_not_change_configured_security_actor(tmp_path):
    organization_a = OrganizationProfile.create("Org A")
    organization_b = OrganizationProfile.create("Org B")
    user_a = UserProfile.create("Usuario A", organization_id=organization_a.id)
    user_b = UserProfile.create("Usuario B", organization_id=organization_b.id)

    runtime = MagicMock()
    runtime.tool_registry.describe.return_value = []
    runtime.tool_registry.resolve.return_value = MagicMock()
    intent_provider = MagicMock()
    engine = Engine(
        runtime=runtime,
        intent_provider=intent_provider,
        assistant_context=AssistantContext(user=user_a, organization=organization_a),
        default_actor_id="local-console",
        default_actor_type="system",
        conversation_memory=ConversationMemory(tmp_path / "conversation.db"),
    )

    engine.set_assistant_context(
        AssistantContext(user=user_b, organization=organization_b)
    )

    assert engine.assistant_context.user.id == user_b.id
    assert engine.assistant_context.organization.id == organization_b.id
    assert engine._default_actor_id == "local-console"
    assert engine._default_actor_type == "system"
    engine.conversation_memory.close()
