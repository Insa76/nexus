from unittest.mock import MagicMock

import pytest

from engine.engine import Engine
from planner.hybrid_intent_provider import HybridIntentProvider
from planner.intent import Intent
from planner.intent_recognizer import IntentRecognizer
from planner.rule_intent_provider import RuleIntentProvider
from presence.presence_service import PresenceService
from runtime.runtime import Runtime


class OllamaMustNotBeCalled:
    async def recognize(self, text, capabilities=None, context=None) -> Intent:
        raise AssertionError(
            "Las preguntas sobre identidad/capacidades deben resolverse "
            "antes de invocar Ollama."
        )


@pytest.mark.asyncio
async def test_engine_answers_about_nexus_without_requesting_confirmation() -> None:
    runtime = MagicMock(spec=Runtime)
    runtime.tool_registry = MagicMock()
    runtime.tool_registry.describe.return_value = []
    runtime.tool_registry.resolve = MagicMock()

    intent_provider = HybridIntentProvider(
        rule_provider=RuleIntentProvider(IntentRecognizer()),
        ollama_provider=OllamaMustNotBeCalled(),  # type: ignore[arg-type]
    )
    engine = Engine(runtime=runtime, intent_provider=intent_provider)

    result = await engine.execute("Hola, ¿quién sos y qué podés hacer?")

    assert result.success is True
    assert "Soy NEXUS" in result.message
    assert "tareas, procesos, reglas y documentos" in result.message
    assert result.metadata["response"] == result.message

    snapshot = PresenceService(engine.memory).snapshot()
    assert snapshot["state"] == "completed"
    assert snapshot["intent"]["name"] == "system.about_nexus"
    assert snapshot["execution"]["message"] == result.message
    assert snapshot["verification"]["status"] == "not_required"

@pytest.mark.asyncio
async def test_engine_preserves_explicit_output_instruction_after_greeting(tmp_path) -> None:
    from memory.conversation_memory import ConversationMemory
    from planner.conversation_provider import ConversationProvider

    runtime = MagicMock(spec=Runtime)
    runtime.tool_registry = MagicMock()
    runtime.tool_registry.describe.return_value = []
    runtime.tool_registry.resolve = MagicMock()

    intent_provider = HybridIntentProvider(
        rule_provider=RuleIntentProvider(IntentRecognizer()),
        ollama_provider=OllamaMustNotBeCalled(),  # type: ignore[arg-type]
    )
    engine = Engine(
        runtime=runtime,
        intent_provider=intent_provider,
        conversation_provider=ConversationProvider(),
        conversation_memory=ConversationMemory(tmp_path / "conversation.db"),
    )

    result = await engine.execute(
        "Hola Nexus. Respondé únicamente: conexión de prueba correcta."
    )

    assert result.success is True
    assert result.message == "conexión de prueba correcta."
    assert result.output["response"] == "conexión de prueba correcta."
    assert result.metadata["action"] == "conversation.respond"
    assert result.metadata["provider"] == "deterministic"
    assert result.metadata["tools_enabled"] is False
    snapshot = PresenceService(engine.memory).snapshot()
    assert snapshot["intent"]["name"] == "conversation.respond"
    assert snapshot["intent"]["confidence"] == 1.0
    assert "solicitud fue reconocida como conversacional" in snapshot["decision"]["reason"]
    runtime.execute.assert_not_called()

    engine.conversation_memory.close()
