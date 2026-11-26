from __future__ import annotations

import time
from http.cookies import SimpleCookie

import server


def _handler(*, path: str, command: str = "GET", origin: str | None = "http://127.0.0.1:5173", cookie: str = ""):
    handler = object.__new__(server.NexusHandler)
    handler.path = path
    handler.command = command
    handler.headers = {
        "Host": "127.0.0.1:8765",
        "Origin": origin or "",
        "Cookie": cookie,
        "Authorization": "",
    }
    handler.rejected = None
    handler._send_json = lambda payload, status=200: setattr(handler, "rejected", (payload, status))
    return handler


def test_browser_session_cookie_is_accepted_for_api_requests():
    token = "test-browser-session-token"
    with server._BROWSER_SESSIONS_LOCK:
        server._BROWSER_SESSIONS[token] = time.time() + 60
    try:
        handler = _handler(path="/api/tasks", cookie=f"{server.BROWSER_SESSION_COOKIE}={token}")
        assert handler._reject_untrusted_request() is False
    finally:
        with server._BROWSER_SESSIONS_LOCK:
            server._BROWSER_SESSIONS.pop(token, None)


def test_expired_browser_session_is_rejected():
    token = "expired-browser-session-token"
    with server._BROWSER_SESSIONS_LOCK:
        server._BROWSER_SESSIONS[token] = time.time() - 1
    handler = _handler(path="/api/tasks", cookie=f"{server.BROWSER_SESSION_COOKIE}={token}")
    assert handler._reject_untrusted_request() is True
    assert handler.rejected[1] == 401


def test_browser_session_bootstrap_requires_an_allowed_explicit_origin():
    handler = _handler(path="/api/browser/session", command="POST", origin=None)
    assert handler._reject_untrusted_request() is True
    assert handler.rejected[1] == 403


def test_browser_session_bootstrap_is_allowed_for_local_console_origin():
    handler = _handler(path="/api/browser/session", command="POST")
    assert handler._reject_untrusted_request() is False


def _capture_browser_session_cookie(origin: str) -> tuple[str, int]:
    from io import BytesIO

    class ResponseHarness:
        def __init__(self):
            self.headers = {"Origin": origin}
            self.sent_headers = {}
            self.status = None
            self.wfile = BytesIO()

        def send_response(self, status):
            self.status = status

        def send_header(self, key, value):
            self.sent_headers[key] = value

        def _write_cors_headers(self):
            self.sent_headers["Access-Control-Allow-Credentials"] = "true"

        def end_headers(self):
            pass


    harness = ResponseHarness()
    # NexusHandler reads request headers through self.headers; provide the
    # request header collection separately from the response header capture.
    server.NexusHandler._create_browser_session(harness)
    return harness.sent_headers["Set-Cookie"], harness.status


def test_browser_session_cookie_is_httponly_lax_and_not_secure_on_local_http():
    cookie_header, status = _capture_browser_session_cookie("http://127.0.0.1:5173")
    assert "HttpOnly" in cookie_header
    assert "SameSite=Lax" in cookie_header
    assert "Secure" not in cookie_header
    assert "Max-Age=43200" in cookie_header
    assert status == 200


def test_browser_session_cookie_is_httponly_secure_on_https():
    cookie_header, status = _capture_browser_session_cookie("https://127.0.0.1:5173")
    assert "HttpOnly" in cookie_header
    assert "SameSite=None" in cookie_header
    assert "Secure" in cookie_header
    assert "Max-Age=43200" in cookie_header
    assert status == 200
