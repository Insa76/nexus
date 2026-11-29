from __future__ import annotations

import json
import threading
from io import BytesIO
from types import SimpleNamespace

import server


def _handler(payload: dict):
    handler = object.__new__(server.NexusHandler)
    body = json.dumps(payload).encode("utf-8")
    handler.path = "/api/confirm"
    handler.command = "POST"
    handler.headers = {"Content-Length": str(len(body))}
    handler.rfile = BytesIO(body)
    handler._reject_untrusted_request = lambda: False
    handler.response = None
    handler._send_json = lambda data, status=200: setattr(handler, "response", (data, status))
    return handler


def test_confirmation_endpoint_calls_engine_with_explicit_approval(monkeypatch):
    calls = []

    class FakeEngine:
        def confirm_cognitive_operation(self, token: str, *, approved: bool):
            calls.append((token, approved))
            return SimpleNamespace(
                success=True,
                message="Operación confirmada.",
                output={"status": "completed"},
                metadata={"confirmed": True},
            )

    monkeypatch.setattr(server, "engine", FakeEngine())
    monkeypatch.setattr(server, "engine_lock", threading.RLock())
    handler = _handler({"token": "one-time-token", "approved": True})

    server.NexusHandler.do_POST(handler)

    assert calls == [("one-time-token", True)]
    assert handler.response[1] == 200
    assert handler.response[0]["metadata"]["confirmed"] is True


def test_confirmation_endpoint_rejects_non_boolean_approval(monkeypatch):
    class FakeEngine:
        def confirm_cognitive_operation(self, token: str, *, approved: bool):
            raise AssertionError("No debe invocarse el motor con approved no booleano")

    monkeypatch.setattr(server, "engine", FakeEngine())
    monkeypatch.setattr(server, "engine_lock", threading.RLock())
    handler = _handler({"token": "one-time-token", "approved": "yes"})

    server.NexusHandler.do_POST(handler)

    assert handler.response[1] == 400
    assert "approved" in handler.response[0]["message"]
