from __future__ import annotations

from types import SimpleNamespace

import server


def test_status_exposes_context_and_reminder_release_features(monkeypatch):
    monkeypatch.setattr(server, "engine", SimpleNamespace(memory=SimpleNamespace(count=lambda: 0)))
    handler = object.__new__(server.NexusHandler)
    handler.path = "/api/status"
    handler._reject_untrusted_request = lambda: False
    handler._send_json = lambda data, status=200: setattr(handler, "response", (data, status))

    server.NexusHandler.do_GET(handler)

    payload, status = handler.response
    assert status == 200
    assert payload["status"] == "online"
    assert {
        "assistant_context_onboarding",
        "contextual_resource_creation",
        "reminder_scope_api",
    }.issubset(set(payload["runtime_features"]))
