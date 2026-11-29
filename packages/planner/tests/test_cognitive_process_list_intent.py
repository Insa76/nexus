from __future__ import annotations

import pytest

from planner.hybrid_intent_provider import HybridIntentProvider
from planner.intent import Intent
from planner.intent_recognizer import IntentRecognizer
from planner.rule_intent_provider import RuleIntentProvider


@pytest.mark.parametrize(
    "text",
    [
        "Consultá el dominio cognitivo Processes y devolvé los procesos visibles en el contexto activo.",
        "Listá los procesos disponibles en el contexto activo.",
        "Mostrame los procesos registrados en NEXUS.",
        "Devolvé los procesos visibles en el contexto del proyecto.",
        "processes.list",
    ],
)
def test_recognizes_cognitive_process_listing_as_read_only_domain_operation(text: str) -> None:
    intent = IntentRecognizer().recognize(text)

    assert intent.action == "processes.list"
    assert intent.confidence == 1.0
    assert intent.parameters == {}
    assert intent.original_text == text
    assert intent.is_compound is False


@pytest.mark.parametrize(
    ("text", "expected_action"),
    [
        ("Mostrame los procesos activos", "system.process_list"),
        ("Qué aplicaciones están abiertas", "system.process_list"),
        ("Listá las tareas pendientes", "tasks.list"),
    ],
)
def test_keeps_existing_process_and_task_intents_unchanged(
    text: str,
    expected_action: str,
) -> None:
    intent = IntentRecognizer().recognize(text)
    assert intent.action == expected_action


class OllamaMustNotBeCalled:
    async def recognize(self, text, capabilities=None, context=None) -> Intent:
        raise AssertionError("Ollama no debe invocarse para una lectura cognitiva reconocida por reglas")


@pytest.mark.asyncio
async def test_hybrid_routes_cognitive_process_listing_without_ollama() -> None:
    provider = HybridIntentProvider(
        rule_provider=RuleIntentProvider(IntentRecognizer()),
        ollama_provider=OllamaMustNotBeCalled(),  # type: ignore[arg-type]
    )

    text = "Consultá el dominio cognitivo Processes y devolvé los procesos visibles en el contexto activo."
    intent = await provider.recognize(text)

    assert intent.action == "processes.list"
    assert intent.confidence == 1.0
    assert intent.parameters == {}
    assert intent.original_text == text
    assert intent.is_compound is False


def test_does_not_misclassify_a_conceptual_question_about_the_processes_domain() -> None:
    intent = IntentRecognizer().recognize("¿Qué es el dominio cognitivo Processes?")
    assert intent.action == "system.unknown"


def test_process_listing_remains_compound_when_followed_by_a_different_action() -> None:
    intent = IntentRecognizer().recognize(
        "Listá los procesos disponibles en el contexto activo y después creá una tarea para revisar la consola"
    )

    assert intent.is_compound is True
    assert [part.action for part in intent.sub_intents] == [
        "processes.list",
        "tasks.create",
    ]
