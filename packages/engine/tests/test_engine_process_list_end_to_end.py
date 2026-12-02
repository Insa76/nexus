from unittest.mock import AsyncMock, MagicMock

import pytest

from context import AssistantContext, UserProfile
from engine.cognitive_capabilities import CognitiveCapabilityRouter
from engine.engine import Engine
from planner.intent import Intent
from processes.capability import ProcessCapability
from processes.cognitive import ProcessCognitiveAccess
from processes.models import ProcessStatus
from processes.resolver import ProcessResolver
from processes.store import ProcessStore


def build_process_access():
    store = ProcessStore()
    capability = ProcessCapability(store=store, resolver=ProcessResolver(store))
    return store, capability, ProcessCognitiveAccess(capability)


def build_context(user_id: str) -> AssistantContext:
    return AssistantContext(
        user=UserProfile(id=user_id, name="Usuario de prueba"),
        organization=None,
        projects=(),
    )


@pytest.mark.asyncio
async def test_processes_list_returns_only_active_context_items_without_runtime_execution():
    store, process_capability, process_access = build_process_access()
    own = process_capability.create(
        name="Proceso visible",
        description="Debe aparecer en la consulta de lectura.",
        user_id="user-1",
    )
    process_capability.create(
        name="Proceso ajeno",
        description="No debe filtrarse al contexto actual.",
        user_id="user-2",
    )

    runtime = MagicMock()
    runtime.tool_registry.describe.return_value = []
    runtime.execute = AsyncMock()
    intent_provider = MagicMock()
    intent_provider.recognize = AsyncMock(
        return_value=Intent(
            action="processes.list",
            confidence=1.0,
            parameters={},
            original_text="consultá los procesos visibles",
        )
    )
    router = CognitiveCapabilityRouter(process_access=process_access)
    engine = Engine(
        runtime,
        intent_provider=intent_provider,
        cognitive_capability_router=router,
        process_capability=process_capability,
        process_cognitive_access=process_access,
        assistant_context=build_context("user-1"),
    )

    result = await engine.execute("consultá los procesos visibles")

    assert result.success is True
    assert result.output == {
        "operation": "processes.list",
        "status": "found",
        "processes": [
            {
                "id": own.id,
                "name": own.name,
                "description": own.description,
                "status": ProcessStatus.PENDING.value,
            }
        ],
        "total": 1,
    }
    assert result.metadata["read_only"] is True
    assert result.metadata["context_scope"] == "active"
    assert own.status is ProcessStatus.PENDING
    assert "Proceso visible" in result.message
    assert "Proceso ajeno" not in result.message
    runtime.execute.assert_not_awaited()
    store.close()


@pytest.mark.asyncio
async def test_processes_list_empty_context_is_a_successful_read():
    store, _, process_access = build_process_access()
    runtime = MagicMock()
    runtime.tool_registry.describe.return_value = []
    runtime.execute = AsyncMock()
    intent_provider = MagicMock()
    intent_provider.recognize = AsyncMock(
        return_value=Intent(
            action="processes.list",
            confidence=1.0,
            parameters={},
            original_text="consultá los procesos",
        )
    )
    engine = Engine(
        runtime,
        intent_provider=intent_provider,
        cognitive_capability_router=CognitiveCapabilityRouter(
            process_access=process_access
        ),
        process_cognitive_access=process_access,
        assistant_context=build_context("user-sin-procesos"),
    )

    result = await engine.execute("consultá los procesos")

    assert result.success is True
    assert result.output["operation"] == "processes.list"
    assert result.output["status"] == "empty"
    assert result.output["processes"] == []
    assert result.output["total"] == 0
    assert "No hay procesos visibles" in result.message
    runtime.execute.assert_not_awaited()
    store.close()
