from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import http.cookiejar
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8765
BASE_URL = f"http://{HOST}:{PORT}"
CONSOLE_ORIGIN = "http://127.0.0.1:5173"
COOKIE_JAR = http.cookiejar.CookieJar()
HTTP = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(COOKIE_JAR))
JSON_ENDPOINTS = (
    "/api/status",
    "/api/tasks",
    "/api/documents",
    "/api/memory/episodes",
    "/api/memory/semantic",
)
HTML_ENDPOINTS = ("/", "/assistant")


def request(path: str, timeout: float = 3.0) -> tuple[int, str, bytes]:
    req = urllib.request.Request(
        BASE_URL + path,
        headers={"Accept": "application/json, text/html"},
    )
    with HTTP.open(req, timeout=timeout) as response:
        return response.status, response.headers.get("Content-Type", ""), response.read()



def open_sse(path: str, event_name: str):
    req = urllib.request.Request(
        BASE_URL + path,
        headers={"Accept": "text/event-stream"},
    )
    response = HTTP.open(req, timeout=4.0)
    content_type = response.headers.get("Content-Type", "")
    if response.status != 200 or "text/event-stream" not in content_type:
        response.close()
        raise RuntimeError(
            f"{path}: respuesta SSE inesperada HTTP {response.status}, {content_type}."
        )
    lines: list[str] = []
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        line = response.readline().decode("utf-8", errors="replace")
        if not line:
            break
        lines.append(line)
        if line.strip() == "":
            break
    if f"event: {event_name}" not in "".join(lines):
        response.close()
        raise RuntimeError(f"{path}: no se recibió el evento inicial {event_name!r}.")
    print(f"OK 200 {path} (SSE conectado)")
    return response


def verify_sse(path: str, event_name: str) -> None:
    response = open_sse(path, event_name)
    response.close()

def main() -> int:
    root = Path(__file__).resolve().parents[1]
    with socket.socket() as probe:
        if probe.connect_ex((HOST, PORT)) == 0:
            print(
                f"ERROR: el puerto {PORT} ya está ocupado. Cerrá la instancia de NEXUS "
                "antes de ejecutar la prueba de integración.",
                file=sys.stderr,
            )
            return 2

    with tempfile.TemporaryDirectory(prefix="nexus-smoke-") as data_home:
        env = os.environ.copy()
        env["HOME"] = data_home
        env["USERPROFILE"] = data_home
        env["NEXUS_SMOKE_TEST"] = "1"
        # El smoke test inicia Python directamente (no a través de Electron),
        # por lo que debe establecer el mismo entorno UTF-8 del runtime desktop.
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        log_path = Path(data_home) / "server.log"
        process: subprocess.Popen[bytes] | None = None
        active_sse_responses = []

        try:
            with log_path.open("wb") as log_file:
                creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                process = subprocess.Popen(
                    [sys.executable, "-u", "server.py"],
                    cwd=root,
                    env=env,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    creationflags=creationflags,
                )
                # La consola obtiene una cookie HttpOnly mediante el mismo
                # bootstrap local que ejecuta el navegador. El smoke test no
                # debe saltarse la autenticación ni usar un Bearer inventado.
                bootstrap = urllib.request.Request(
                    BASE_URL + "/api/browser/session",
                    data=b"",
                    headers={"Origin": CONSOLE_ORIGIN},
                    method="POST",
                )
                bootstrap_deadline = time.monotonic() + 35
                bootstrap_error: Exception | None = None
                while time.monotonic() < bootstrap_deadline:
                    try:
                        with HTTP.open(bootstrap, timeout=2.0) as response:
                            if response.status != 200:
                                raise RuntimeError(
                                    f"/api/browser/session devolvió HTTP {response.status}."
                                )
                            json.loads(response.read().decode("utf-8"))
                        break
                    except urllib.error.HTTPError:
                        raise
                    except urllib.error.URLError as exc:
                        bootstrap_error = exc
                        if process.poll() is not None:
                            raise RuntimeError(
                                f"El servidor terminó antes del bootstrap (código {process.returncode})."
                            ) from exc
                        time.sleep(0.5)
                else:
                    raise RuntimeError(
                        f"Tiempo agotado esperando el bootstrap del navegador: {bootstrap_error}"
                    )
                if not any(cookie.name == "nexus_browser_session" for cookie in COOKIE_JAR):
                    raise RuntimeError("El bootstrap no entregó la cookie de sesión del navegador.")
                print("OK 200 /api/browser/session — cookie HttpOnly recibida")

                deadline = time.monotonic() + 35
                last_error: Exception | None = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            f"El servidor terminó durante el inicio (código {process.returncode})."
                        )
                    try:
                        status, content_type, body = request("/api/status", timeout=1.0)
                        if status != 200:
                            raise RuntimeError(f"/api/status devolvió HTTP {status}.")
                        payload = json.loads(body.decode("utf-8"))
                        if payload.get("status") != "online":
                            raise RuntimeError(f"Estado inesperado del runtime: {payload!r}")
                        if payload.get("runtime_build") != "nexus6-v1-20261113-secure-r3":
                            raise RuntimeError(f"Identidad de build inesperada: {payload!r}")
                        if Path(str(payload.get("runtime_root", ""))).resolve() != root.resolve():
                            raise RuntimeError(f"La raíz informada por el runtime no coincide: {payload!r}")
                        print(f"OK {status} /api/status — runtime identificado")
                        break
                    except Exception as exc:  # startup retry; final error includes server log
                        last_error = exc
                        time.sleep(0.5)
                else:
                    raise RuntimeError(f"Tiempo agotado esperando el servidor: {last_error}")

                for path in JSON_ENDPOINTS[1:]:
                    status, content_type, body = request(path)
                    if status != 200 or "application/json" not in content_type:
                        raise RuntimeError(
                            f"{path}: respuesta inesperada HTTP {status}, {content_type}."
                        )
                    json.loads(body.decode("utf-8"))
                    print(f"OK {status} {path}")

                for path in HTML_ENDPOINTS:
                    status, content_type, body = request(path)
                    if status != 200 or "text/html" not in content_type:
                        raise RuntimeError(
                            f"{path}: respuesta inesperada HTTP {status}, {content_type}."
                        )
                    if b"<html" not in body.lower():
                        raise RuntimeError(f"{path}: el contenido no parece HTML.")
                    print(f"OK {status} {path}")

                verify_sse("/api/voice/events", "connected")
                verify_sse("/api/presence/events", "connected")
                # Keep both streams open while the runtime shuts down. This
                # proves the HTTP server drains active handlers before SQLite
                # stores are closed, rather than relying on daemon-thread exit.
                active_sse_responses.append(open_sse("/api/voice/events", "connected"))
                active_sse_responses.append(open_sse("/api/presence/events", "connected"))
        except Exception as exc:
            details = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            print(f"ERROR: {exc}\n--- LOG DEL SERVIDOR ---\n{details[-8000:]}", file=sys.stderr)
            return 1
        finally:
            if process is not None and process.poll() is None:
                # No usar terminate(): en Windows equivale a TerminateProcess
                # y omite el finally del servidor, dejando SQLite bloqueada.
                # CTRL+BREAK (Windows) y SIGTERM (Unix) activan el apagado
                # controlado implementado en server.py.
                try:
                    if os.name == "nt":
                        process.send_signal(signal.CTRL_BREAK_EVENT)
                    else:
                        process.send_signal(signal.SIGTERM)
                except (AttributeError, OSError, ValueError):
                    process.terminate()

                try:
                    process.wait(timeout=35)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    raise RuntimeError("El runtime no completó el apagado con streams SSE activos.")

            for response in active_sse_responses:
                try:
                    if response.read(1) != b"":
                        raise RuntimeError("Un stream SSE siguió enviando datos después del apagado.")
                finally:
                    response.close()

    print("NEXUS RUNTIME SMOKE TEST: OK (incluye apagado con SSE activos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
