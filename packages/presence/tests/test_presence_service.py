from datetime import datetime, timedelta
from types import SimpleNamespace

from presence.presence_service import PresenceService


class FakeMemory:
    def __init__(self, entries):
        self._entries = entries

    def all(self):
        return list(self._entries)


def make_entry(index, entry_type, data):
    return SimpleNamespace(
        id=f"entry-{index}",
        type=entry_type,
        data=data,
        timestamp=datetime(2026, 11, 6, 12, 0, 0) + timedelta(seconds=index),
    )


def make_request_cycle(
    *,
    text="hola",
    action="system.unknown",
    requires_execution=False,
    result=None,
    verification=None,
):
    entries = [
        make_entry(1, "user_request", {"text": text}),
        make_entry(2, "cognitive_context", {"recent_interactions": []}),
        make_entry(
            3,
            "intent",
            {
                "action": action,
                "confidence": 0.0 if action == "system.unknown" else 0.95,
                "original_text": text,
            },
        ),
        make_entry(
            4,
            "decision",
            {
                "selected_action": action if requires_execution else None,
                "requires_execution": requires_execution,
                "reason": "test decision",
            },
        ),
    ]

    if result is not None:
        entries.append(make_entry(5, "execution_result", result))

    if verification is not None:
        entries.append(make_entry(6, "verification", verification))

    return entries


def test_successful_conversational_response_is_completed_and_visible():
    message = "¡Hola! Soy NEXUS. ¿En qué puedo ayudarte?"
    memory = FakeMemory(
        make_request_cycle(
            result={
                "success": True,
                "message": message,
                "output": {},
            },
        )
    )

    snapshot = PresenceService(memory).snapshot()

    assert snapshot["state"] == "completed"
    assert snapshot["execution"]["status"] == "completed"
    assert snapshot["execution"]["message"] == message
    assert snapshot["verification"]["status"] == "not_required"


def test_failed_unknown_request_is_not_reported_as_confirmation():
    memory = FakeMemory(
        make_request_cycle(
            text="hacé algo desconocido",
            result={
                "success": False,
                "message": "NEXUS no pudo determinar qué acción realizar.",
                "output": {},
            },
        )
    )

    snapshot = PresenceService(memory).snapshot()

    assert snapshot["state"] == "failed"
    assert snapshot["execution"]["status"] == "failed"
    assert snapshot["verification"]["status"] == "not_required"


def test_new_request_does_not_reuse_previous_execution_result():
    entries = make_request_cycle(
        result={
            "success": True,
            "message": "Respuesta anterior",
            "output": {},
        },
    )
    entries.extend(
        [
            make_entry(10, "user_request", {"text": "abrí una aplicación"}),
            make_entry(
                11,
                "cognitive_context",
                {"recent_interactions": []},
            ),
            make_entry(
                12,
                "intent",
                {
                    "action": "system.unknown",
                    "confidence": 0.0,
                    "original_text": "abrí una aplicación",
                },
            ),
            make_entry(
                13,
                "decision",
                {
                    "selected_action": None,
                    "requires_execution": False,
                    "reason": "awaiting clarification",
                },
            ),
        ]
    )

    snapshot = PresenceService(FakeMemory(entries)).snapshot()

    assert snapshot["request"]["text"] == "abrí una aplicación"
    assert snapshot["execution"] is None
    assert snapshot["state"] == "needs_confirmation"


def test_executable_request_waits_for_execution_result():
    memory = FakeMemory(
        make_request_cycle(
            text="abrí Chrome",
            action="system.open_app",
            requires_execution=True,
        )
    )

    snapshot = PresenceService(memory).snapshot()

    assert snapshot["state"] == "executing"
    assert snapshot["verification"] is None


def test_successful_execution_waits_for_verification():
    memory = FakeMemory(
        make_request_cycle(
            text="abrí Chrome",
            action="system.open_app",
            requires_execution=True,
            result={
                "success": True,
                "message": "Chrome abierto.",
                "output": {"application": "Chrome"},
            },
        )
    )

    snapshot = PresenceService(memory).snapshot()

    assert snapshot["state"] == "verifying"
    assert snapshot["execution"]["message"] == "Chrome abierto."


def test_verified_execution_is_completed():
    memory = FakeMemory(
        make_request_cycle(
            text="abrí Chrome",
            action="system.open_app",
            requires_execution=True,
            result={
                "success": True,
                "message": "Chrome abierto.",
                "output": {"application": "Chrome"},
            },
            verification={
                "verified": True,
                "confidence": 1.0,
                "reason": "La aplicación está abierta.",
            },
        )
    )

    snapshot = PresenceService(memory).snapshot()

    assert snapshot["state"] == "completed"
    assert snapshot["verification"]["status"] == "verified"
