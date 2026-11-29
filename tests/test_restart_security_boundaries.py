from __future__ import annotations

import time

import server


def test_browser_session_is_invalid_after_server_process_state_is_lost(monkeypatch):
    token = "session-token-for-restart-test"
    monkeypatch.setattr(server, "_BROWSER_SESSIONS", {token: time.time() + 60})
    handler = object.__new__(server.NexusHandler)
    handler.headers = {"Cookie": f"{server.BROWSER_SESSION_COOKIE}={token}"}

    assert handler._has_valid_browser_session() is True

    # A server restart recreates this process-local registry empty. The old
    # HttpOnly cookie must not authenticate against the new process.
    monkeypatch.setattr(server, "_BROWSER_SESSIONS", {})
    assert handler._has_valid_browser_session() is False
