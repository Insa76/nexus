from __future__ import annotations

# Windows puede iniciar Python desde Explorer/PowerShell con CP1252. El runtime
# emite mensajes con caracteres Unicode; nunca debe abortar por la codificación
# de la consola. Forzamos UTF-8 con reemplazo como defensa local del proceso.
import sys
for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    _reconfigure = getattr(_stream, "reconfigure", None)
    if callable(_reconfigure):
        _reconfigure(encoding="utf-8", errors="replace")

import asyncio
import hmac
import json
import mimetypes
import os
import queue
import shutil
import signal
import subprocess
import threading
import secrets
import time
from functools import wraps
from http.cookies import SimpleCookie
from dataclasses import fields, is_dataclass, replace
from enum import Enum
from datetime import date, datetime, timezone
from urllib.parse import unquote, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from bootstrap.bootstrap import build_assistant_runtime
from tasks import Reminder, ReminderResolver, ReminderStatus, Task, TaskStatus
from processes.models import Process, ProcessStatus
from rules.models import Rule, RuleStatus
from documents.models import Document
from documents.artifacts import DocumentArtifact
from documents.sources import DocumentSource
from context.models import UserProfile, OrganizationProfile, ProjectContext
from context.project_scope import project_ids_for_context
from tasks.reminder_lifecycle import InvalidReminderTransition
from tasks.lifecycle import transition_task, InvalidTaskTransition
from presence.presence_service import PresenceService
from presence.presence_event import PresenceEvent
from nexus_http_security import (
    cors_origin_for,
    is_allowed_browser_origin,
    is_allowed_host,
    MAX_REQUEST_BODY_BYTES,
    ALLOWED_CORS_METHODS,
)


HOST = "127.0.0.1"
PORT = 8765
RUNTIME_BUILD_ID = "nexus6-v1-20261201-updater-isolation-r1"
RUNTIME_FEATURES = (
    "assistant_context_onboarding",
    "contextual_resource_creation",
    "reminder_scope_api",
)
API_TOKEN = os.environ.get("NEXUS_API_TOKEN", "").strip()

BASE_DIR = Path(__file__).resolve().parent
CONSOLE_DIST_DIR = Path(os.environ.get(
    "NEXUS_CONSOLE_DIST",
    str(BASE_DIR / "apps" / "console" / "dist"),
)).expanduser().resolve()

# El Engine mantiene WorkingMemory en memoria.
# Serializamos las ejecuciones para evitar que
# dos solicitudes modifiquen la memoria simultáneamente.
engine_lock = threading.RLock()
assistant_loop: asyncio.AbstractEventLoop | None = None
http_server: ThreadingHTTPServer | None = None

# Reconocimiento de voz local compartido por la consola web.
voice_lock = threading.RLock()
voice_process: subprocess.Popen[str] | None = None
voice_clients: set[queue.Queue[dict[str, Any]]] = set()
http_shutdown_event = threading.Event()


def _engine_locked(method):
    """Serialize a REST operation with active-context transitions."""
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with engine_lock:
            return method(self, *args, **kwargs)
    return wrapper

# Sesiones efímeras para la consola web en navegador. El secreto permanece
# en una cookie HttpOnly y nunca se expone al JavaScript de la interfaz.
BROWSER_SESSION_COOKIE = "nexus_browser_session"
BROWSER_SESSION_TTL_SECONDS = 12 * 60 * 60
_BROWSER_SESSIONS: dict[str, float] = {}
_BROWSER_SESSIONS_LOCK = threading.RLock()


def publish_voice_event(event: dict[str, Any]) -> None:
    """Distribuye eventos del reconocedor a los clientes SSE conectados."""
    with voice_lock:
        for client in list(voice_clients):
            try:
                client.put_nowait(event)
            except queue.Full:
                try:
                    client.get_nowait()
                    client.put_nowait(event)
                except (queue.Empty, queue.Full):
                    pass


def read_voice_stdout(process: subprocess.Popen[str]) -> None:
    """Lee eventos JSON emitidos por electron/voice_listener.py."""
    global voice_process
    try:
        if process.stdout is not None:
            for raw_line in process.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    print(f"[NEXUS VOICE] Salida no JSON: {line[:300]}")
                    continue
                if isinstance(event, dict):
                    publish_voice_event(event)
    except Exception as exc:
        publish_voice_event({"type": "error", "message": f"Error leyendo el reconocimiento de voz: {exc}"})
    finally:
        return_code = process.wait()
        with voice_lock:
            if voice_process is process:
                voice_process = None
        publish_voice_event({
            "type": "stopped",
            "message": "Reconocimiento de voz detenido." if return_code == 0 else f"El proceso de voz finalizó con código {return_code}.",
        })


def read_voice_stderr(process: subprocess.Popen[str]) -> None:
    if process.stderr is None:
        return
    for line in process.stderr:
        message = line.strip()
        if message:
            print(f"[NEXUS VOICE] {message}")


def start_voice_process() -> tuple[bool, str]:
    """Inicia Vosk local. La transcripción nunca se ejecuta automáticamente."""
    global voice_process
    with voice_lock:
        if voice_process is not None and voice_process.poll() is None:
            return False, "El reconocimiento de voz ya está activo."

        script_path = BASE_DIR / "electron" / "voice_listener.py"
        if not script_path.is_file():
            return False, f"No se encontró el reconocedor local: {script_path}"

        uv_executable = shutil.which("uv")
        if not uv_executable:
            return False, "No se encontró uv en PATH. Iniciá NEXUS desde el entorno habitual."

        try:
            process = subprocess.Popen(
                [uv_executable, "run", "--with", "vosk", "--with", "sounddevice", "python", "-u", str(script_path)],
                cwd=str(BASE_DIR),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **({"creationflags": subprocess.CREATE_NO_WINDOW} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}),
            )
        except Exception as exc:
            return False, f"No se pudo iniciar el reconocimiento de voz: {exc}"

        voice_process = process
        publish_voice_event({"type": "status", "state": "starting", "message": "Iniciando reconocimiento de voz local..."})
        threading.Thread(target=read_voice_stdout, args=(process,), name="nexus-web-voice-stdout", daemon=True).start()
        threading.Thread(target=read_voice_stderr, args=(process,), name="nexus-web-voice-stderr", daemon=True).start()
        return True, "Reconocimiento de voz local iniciado."


def stop_voice_process() -> tuple[bool, str]:
    with voice_lock:
        process = voice_process
        if process is None or process.poll() is not None:
            return True, "El reconocimiento de voz no está activo."
        try:
            if process.stdin is not None:
                process.stdin.write("stop\n")
                process.stdin.flush()
            return True, "Deteniendo el reconocimiento de voz..."
        except (BrokenPipeError, OSError) as exc:
            return False, f"No se pudo detener el reconocimiento de voz: {exc}"


def shutdown_voice_process() -> None:
    """Cierra el reconocedor web al apagar el servidor, sin dejar procesos huérfanos."""
    global voice_process

    with voice_lock:
        process = voice_process

    if process is None:
        return

    if process.poll() is None:
        try:
            if process.stdin is not None:
                process.stdin.write("stop\n")
                process.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            # Si el reconocedor está bloqueado durante la carga del modelo,
            # no debe impedir que el servidor termine.
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass

    with voice_lock:
        if voice_process is process:
            voice_process = None


print()
print("=" * 60)
print("                 NEXUS DEV CONSOLE")
print("=" * 60)

engine, assistant_services, assistant_lifecycle = (
    build_assistant_runtime()
)
presence = PresenceService(engine.memory)

print("✓ NEXUS Engine iniciado")
print("✓ WorkingMemory activa")
print("✓ PresenceService activo")
print(f"✓ Servidor: http://{HOST}:{PORT}")
print("=" * 60)
print()


class NexusHandler(BaseHTTPRequestHandler):
    # HTTP/1.1 keeps EventSource streams persistent and supports reconnects.
    protocol_version = "HTTP/1.1"


    # =========================================================
    # JSON SAFE
    # =========================================================

    def _json_safe(
        self,
        value: Any,
    ) -> Any:
        """
        Convierte estructuras internas de NEXUS
        en valores compatibles con JSON.

        Esta conversión ocurre únicamente
        en la frontera HTTP.
        """

        if value is None:
            return None

        if isinstance(
            value,
            (
                str,
                int,
                float,
                bool,
            ),
        ):
            return value

        if isinstance(value, Enum):
            return value.value

        if isinstance(value, (datetime, date)):
            return value.isoformat()

        if is_dataclass(value):
            return {
                item.name: self._json_safe(getattr(value, item.name))
                for item in fields(value)
            }

        if isinstance(value, bytes):
            return {
                "type": "bytes",
                "size": len(value),
            }

        # PIL.Image.Image
        if (
            hasattr(value, "size")
            and hasattr(value, "mode")
            and value.__class__.__module__.startswith(
                "PIL"
            )
        ):
            width, height = value.size

            return {
                "type": "image",
                "width": width,
                "height": height,
                "mode": value.mode,
            }

        if isinstance(value, dict):
            return {
                str(key): self._json_safe(item)
                for key, item in value.items()
            }

        if isinstance(
            value,
            (list, tuple, set),
        ):
            return [
                self._json_safe(item)
                for item in value
            ]

        # Objetos Pydantic u otros objetos
        # con model_dump().
        model_dump = getattr(
            value,
            "model_dump",
            None,
        )

        if callable(model_dump):
            try:
                return self._json_safe(
                    model_dump()
                )
            except Exception:
                pass

        # Último recurso.
        return {
            "type": "object",
            "class": value.__class__.__name__,
            "repr": repr(value),
        }

    def _reminder_to_dict(
        self,
        reminder: Reminder,
    ) -> dict[str, Any]:
        return {
            "id": reminder.id,
            "message": reminder.message,
            "trigger_at": reminder.trigger_at.isoformat(),
            "status": reminder.status.value,
            "task_id": reminder.task_id,
            "user_id": reminder.user_id,
            "organization_id": reminder.organization_id,
            "project_id": reminder.project_id,
            "created_at": reminder.created_at.isoformat(),
        }

    # =========================================================
    # HTTP HELPERS
    # =========================================================

    def _write_cors_headers(self) -> None:
        origin = cors_origin_for(self.headers.get("Origin"))
        if origin is None:
            return
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header(
            "Access-Control-Allow-Methods",
            ", ".join(ALLOWED_CORS_METHODS),
        )

    def _reject_untrusted_request(self) -> bool:
        """Reject untrusted browser origins and non-loopback Host headers."""
        if not is_allowed_host(self.headers.get("Host")):
            self._send_json(
                {"success": False, "message": "Host no permitido."},
                status=403,
            )
            return True

        origin = self.headers.get("Origin")
        if not is_allowed_browser_origin(origin):
            self._send_json(
                {"success": False, "message": "Origen web no permitido."},
                status=403,
            )
            return True

        # El navegador obtiene una sesión HttpOnly mediante un POST de mismo
        # origen local autorizado. El endpoint de bootstrap no ejecuta acciones
        # y exige Origin explícito; todas las demás rutas siguen autenticadas.
        request_path = urlsplit(self.path).path
        if request_path == "/api/browser/session" and self.command == "POST":
            if not origin or cors_origin_for(origin) is None:
                self._send_json(
                    {"success": False, "message": "Se requiere un origen local autorizado para vincular el navegador."},
                    status=403,
                )
                return True
            return False

        # Todas las rutas API requieren Bearer de Electron o una cookie de
        # sesión HttpOnly creada por el bootstrap local. No se aceptan tokens
        # en query strings ni secretos accesibles desde JavaScript.
        if request_path.startswith("/api/") and self.command != "OPTIONS":
            supplied = self.headers.get("Authorization", "")
            expected = f"Bearer {API_TOKEN}" if API_TOKEN else ""
            bearer_ok = bool(expected) and hmac.compare_digest(supplied, expected)
            cookie_ok = self._has_valid_browser_session()
            if not (bearer_ok or cookie_ok):
                self._send_json(
                    {"success": False, "message": "Autenticación requerida. Abrí la consola local para vincular este navegador."},
                    status=401,
                )
                return True
        return False

    def _has_valid_browser_session(self) -> bool:
        raw_cookie = self.headers.get("Cookie", "")
        cookie = SimpleCookie()
        try:
            cookie.load(raw_cookie)
            morsel = cookie.get(BROWSER_SESSION_COOKIE)
            supplied = morsel.value if morsel else ""
        except Exception:
            supplied = ""
        if not supplied:
            return False
        now = time.time()
        with _BROWSER_SESSIONS_LOCK:
            expired = [key for key, expires in _BROWSER_SESSIONS.items() if expires <= now]
            for key in expired:
                _BROWSER_SESSIONS.pop(key, None)
            expires = _BROWSER_SESSIONS.get(supplied)
            return expires is not None and expires > now

    def _create_browser_session(self) -> None:
        session_token = secrets.token_urlsafe(32)
        with _BROWSER_SESSIONS_LOCK:
            now = time.time()
            for key, expires in list(_BROWSER_SESSIONS.items()):
                if expires <= now:
                    _BROWSER_SESSIONS.pop(key, None)
            _BROWSER_SESSIONS[session_token] = now + BROWSER_SESSION_TTL_SECONDS

        payload = json.dumps({"success": True, "message": "Navegador vinculado a esta instalación local."}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        origin = self.headers.get("Origin", "")
        secure_origin = urlsplit(origin).scheme.lower() == "https"
        same_site = "None" if secure_origin else "Lax"
        secure_attribute = "; Secure" if secure_origin else ""
        self.send_header(
            "Set-Cookie",
            f"{BROWSER_SESSION_COOKIE}={session_token}; Max-Age={BROWSER_SESSION_TTL_SECONDS}; Path=/; HttpOnly; SameSite={same_site}{secure_attribute}",
        )
        self._write_cors_headers()
        self.end_headers()
        self.wfile.write(payload)

    def _send_json(
        self,
        data: dict,
        status: int = 200,
    ) -> None:

        safe_data = self._json_safe(data)

        payload = json.dumps(
            safe_data,
            ensure_ascii=False,
        ).encode("utf-8")

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8",
        )

        self.send_header(
            "Content-Length",
            str(len(payload)),
        )

        self._write_cors_headers()

        self.end_headers()

        self.wfile.write(payload)

    def _send_html(
        self,
        content: bytes,
    ) -> None:

        self.send_response(200)

        self.send_header(
            "Content-Type",
            "text/html; charset=utf-8",
        )

        self.send_header(
            "Content-Length",
            str(len(content)),
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' http://127.0.0.1:8765 http://localhost:8765 ws://127.0.0.1:5173 ws://localhost:5173; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")

        self.end_headers()

        self.wfile.write(content)

    def _send_static_file(self, file_path: Path) -> None:
        content = file_path.read_bytes()
        content_type, _ = mimetypes.guess_type(str(file_path))
        if content_type is None:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json", "image/svg+xml"}:
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' http://127.0.0.1:8765 http://localhost:8765 ws://127.0.0.1:5173 ws://localhost:5173; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    # =========================================================
    # MEMORY / TRACE HELPERS
    # =========================================================

    def _entry_to_dict(
        self,
        entry,
    ) -> dict:

        return {
            "id": entry.id,
            "timestamp": entry.timestamp.isoformat(),
            "type": entry.type,
            "data": entry.data,
        }

    def _build_trace(
        self,
        entries: list,
    ) -> dict:
        """Build a complete cognitive trace from one execution cycle."""

        trace = {
            "request": None,
            "context": None,
            "intent": None,
            "decision": None,
            "objective": None,
            "plan": None,
            "plan_final": None,
            "capability": None,
            "capability_result": None,
            "result": None,
            "verification": None,
            "verification_failure": None,
            "error": None,
        }

        event_to_trace_key = {
            "user_request": "request",
            "cognitive_context": "context",
            "intent": "intent",
            "decision": "decision",
            "objective": "objective",
            "plan": "plan",
            "plan_final": "plan_final",
            "cognitive_capability": "capability",
            "cognitive_capability_result": "capability_result",
            "execution_result": "result",
            "verification": "verification",
            "verification_failure": "verification_failure",
            "error": "error",
        }

        for entry in entries:
            key = event_to_trace_key.get(entry.type)
            if key is not None:
                trace[key] = entry.data

        return trace

    # =========================================================
    # PRESENCE EVENT STREAM (SSE)
    # =========================================================

    def _send_sse_headers(self) -> None:
        self.send_response(200)

        self.send_header(
            "Content-Type",
            "text/event-stream; charset=utf-8",
        )

        self.send_header(
            "Cache-Control",
            "no-cache",
        )

        self.send_header(
            "Connection",
            "keep-alive",
        )

        self._write_cors_headers()

        self.end_headers()

    def _write_sse(
        self,
        event: str,
        data: Any,
    ) -> None:
        payload = json.dumps(
            self._json_safe(data),
            ensure_ascii=False,
        )

        message = (
            f"event: {event}\n"
            f"data: {payload}\n\n"
        ).encode("utf-8")

        self.wfile.write(message)
        self.wfile.flush()

    def _handle_presence_events(self) -> None:
        event_queue: queue.Queue[PresenceEvent] = queue.Queue()
        closed = threading.Event()

        def listener(event: PresenceEvent) -> None:
            if not closed.is_set():
                event_queue.put(event)

        unsubscribe = engine.presence_events.subscribe(listener)

        try:
            self._send_sse_headers()

            # Confirma que el canal está conectado.
            self._write_sse(
                "connected",
                {
                    "state": "connected",
                    "message": "Presence Event Stream conectado.",
                },
            )

            while not http_shutdown_event.is_set():
                try:
                    event = event_queue.get(timeout=1.0)

                    self._write_sse(
                        "presence",
                        event.to_dict(),
                    )

                except queue.Empty:
                    if http_shutdown_event.is_set():
                        print("[NEXUS] Cerrando SSE de presencia por apagado.", flush=True)
                        break
                    # Keep-alive para mantener abierta
                    # la conexión SSE.
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()

        except OSError:
            # El navegador puede cerrar EventSource al navegar, recargar o
            # apagar la interfaz. No es un error del motor ni requiere traceback.
            pass
        finally:
            # No reutilizar la conexión HTTP después de terminar el stream SSE.
            self.close_connection = True
            closed.set()
            unsubscribe()

    # =========================================================
    # LOCAL VOICE EVENT STREAM (SSE)
    # =========================================================

    def _handle_voice_events(self) -> None:
        event_queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)

        with voice_lock:
            voice_clients.add(event_queue)

        try:
            self._send_sse_headers()

            self._write_sse(
                "connected",
                {
                    "state": "connected",
                    "message": "Canal de reconocimiento de voz conectado.",
                },
            )

            while not http_shutdown_event.is_set():
                try:
                    event = event_queue.get(timeout=1.0)
                    self._write_sse("voice", event)

                except queue.Empty:
                    if http_shutdown_event.is_set():
                        print("[NEXUS] Cerrando SSE de voz por apagado.", flush=True)
                        break
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()

        except OSError:
            # La desconexión del cliente SSE es un cierre normal del canal.
            pass
        finally:
            # No reutilizar la conexión HTTP después de terminar el stream SSE.
            self.close_connection = True
            with voice_lock:
                voice_clients.discard(event_queue)

    # =========================================================
    # OPTIONS
    # =========================================================

    def do_OPTIONS(self) -> None:
        if self._reject_untrusted_request():
            return

        self.send_response(204)
        self._write_cors_headers()
        self.end_headers()

    # =========================================================
    # GET
    # =========================================================

    def do_GET(self) -> None:

        if self._reject_untrusted_request():
            return

        # -----------------------------------------------------
        # LOCAL VOICE EVENT STREAM
        # -----------------------------------------------------

        if urlsplit(self.path).path == "/api/voice/events":
            self._handle_voice_events()
            return

        # -----------------------------------------------------
        # REMINDERS
        # -----------------------------------------------------

        if urlsplit(self.path).path == "/api/reminders":
            with engine_lock:
                store = assistant_services.reminder_store
                context = getattr(engine, "assistant_context", None)
                resolver = ReminderResolver(store)
                visible = resolver.resolve(context) if context is not None else []
                visible_ids = {item.id for item in visible}
                # The desktop installation is a local single-user profile.
                # Preserve legacy unscoped reminders while applying context
                # isolation to user-, organization- and project-bound items.
                visible_ids.update(item.id for item in resolver.local_relevant())
                reminders = [
                    item for item in store.list()
                    if item.id in visible_ids
                ]
                serialized = [
                    self._reminder_to_dict(reminder)
                    for reminder in reminders
                ]
                response = {
                    "success": True,
                    "items": serialized,
                    "reminders": serialized,
                    "count": len(serialized),
                    "total": store.count(),
                }
            self._send_json(response)
            return

        # -----------------------------------------------------
        # PRESENCE EVENT STREAM
        # -----------------------------------------------------

        if self.path == "/api/presence/events":
            self._handle_presence_events()
            return

        # -----------------------------------------------------
        # Console HTML legacy
        # -----------------------------------------------------

        request_path = unquote(urlsplit(self.path).path)
        if request_path in {"/", "/index.html", "/assistant"}:
            if CONSOLE_DIST_DIR.is_dir() and (CONSOLE_DIST_DIR / "index.html").is_file():
                self._send_static_file(CONSOLE_DIST_DIR / "index.html")
            else:
                self._send_html((BASE_DIR / "index.html").read_bytes())
            return

        if request_path.startswith("/assets/") and CONSOLE_DIST_DIR.is_dir():
            candidate = (CONSOLE_DIST_DIR / request_path.lstrip("/")).resolve()
            try:
                candidate.relative_to(CONSOLE_DIST_DIR)
            except ValueError:
                self.send_error(403)
                return
            if candidate.is_file():
                self._send_static_file(candidate)
                return
            self.send_error(404)
            return

        if request_path in {"/favicon.svg", "/icons.svg"} and CONSOLE_DIST_DIR.is_dir():
            candidate = (CONSOLE_DIST_DIR / request_path.lstrip("/")).resolve()
            try:
                candidate.relative_to(CONSOLE_DIST_DIR)
            except ValueError:
                self.send_error(403)
                return
            if candidate.is_file():
                self._send_static_file(candidate)
                return

        # -----------------------------------------------------
        # STATUS
        # -----------------------------------------------------

        if self.path == "/api/status":

            self._send_json(
                {
                    "status": "online",
                    "runtime_build": RUNTIME_BUILD_ID,
                    "runtime_features": list(RUNTIME_FEATURES),
                    "runtime_root": str(BASE_DIR),
                    "memory": engine.memory.count(),
                }
            )

            return

        # -----------------------------------------------------
        # PRESENCE
        # -----------------------------------------------------

        if self.path == "/api/presence":

            snapshot = presence.snapshot()

            self._send_json(
                snapshot
            )

            return

        # -----------------------------------------------------
        # MEMORY
        # -----------------------------------------------------

        if self.path == "/api/memory":

            entries = [
                self._entry_to_dict(entry)
                for entry in engine.memory.all()
            ]

            self._send_json(
                {
                    "entries": entries,
                    "count": len(entries),
                    "episodic_count": engine.episode_memory.count(),
                    "semantic_count": engine.semantic_memory.count(),
                }
            )

            return

        if urlsplit(self.path).path == "/api/memory/episodes":
            episodes = engine.episode_memory.recent(limit=200)
            self._send_json({
                "success": True,
                "items": self._json_safe(episodes),
                "count": len(episodes),
                "total": engine.episode_memory.count(),
                "storage": "sqlite" if engine.episode_memory.is_persistent else "session",
            })
            return

        if urlsplit(self.path).path == "/api/memory/semantic":
            facts = engine.semantic_memory.all()
            self._send_json({
                "success": True,
                "items": self._json_safe(facts),
                "count": len(facts),
            })
            return

        if urlsplit(self.path).path == "/api/context/active":
            with engine_lock:
                selection = engine.context_store.get_active_context()
                active_project_id = engine.context_store.get_active_project_id()
                active_context = engine.assistant_context.to_dict()
            self._send_json({
                "success": True,
                "user_id": selection[0] if selection else None,
                "organization_id": selection[1] if selection else None,
                "active_project_id": active_project_id,
                "context": active_context,
            })
            return

        resource_getters = {
            "/api/context/users": lambda: engine.context_store.list_users(),
            "/api/context/organizations": lambda: engine.context_store.list_organizations(),
            "/api/context/projects": lambda: engine.context_store.list_projects(),
            "/api/tasks": lambda: engine.task_store.list(),
            "/api/processes": lambda: engine.process_store.list(),
            "/api/rules": lambda: engine.rule_store.list(),
            "/api/documents": lambda: engine.document_services.document_store.list(),
            "/api/executions": lambda: engine.runtime.execution_store.list(),
        }
        resource_path = urlsplit(self.path).path
        getter = resource_getters.get(resource_path)
        if getter is not None:
            # Capture the collection and evaluate its visibility against one
            # stable context. Context activation cannot interleave this read.
            with engine_lock:
                values = getter()
                if resource_path == "/api/tasks":
                    task_access = getattr(engine, "task_cognitive_access", None)
                    visible_tasks = getattr(task_access, "visible_tasks_for_context", None)
                    if callable(visible_tasks):
                        context = getattr(engine, "assistant_context", None)
                        visible_ids = {task.id for task in visible_tasks(context)}
                        values = [item for item in values if item.id in visible_ids]
                    else:
                        values = [item for item in values if self._resource_is_visible_in_active_context(item)]
                elif resource_path in {"/api/processes", "/api/rules", "/api/documents"}:
                    values = [item for item in values if self._resource_is_visible_in_active_context(item)]
                response = {"success": True, "items": self._json_safe(values), "count": len(values)}
            self._send_json(response)
            return

        self.send_error(404)

    # =========================================================
    # ASSISTANT LAYER RESOURCE HELPERS
    # =========================================================

    @staticmethod
    def _resource_is_visible_in_active_context(resource: Any) -> bool:
        """Apply the same project/user/organization boundary to REST resources.

        Project-bound resources are visible only when their project is in the
        explicitly active project scope. Unscoped resources retain the resolver
        policy: they must belong to the active user or organization.
        """
        context = getattr(engine, "assistant_context", None)
        if context is None:
            return False

        if isinstance(resource, Task):
            task_access = getattr(engine, "task_cognitive_access", None)
            visible_tasks = getattr(task_access, "visible_tasks_for_context", None)
            if callable(visible_tasks):
                return any(task.id == resource.id for task in visible_tasks(context))

        project_id = getattr(resource, "project_id", None)
        if project_id is not None:
            return project_id in project_ids_for_context(context)

        user = getattr(context, "user", None)
        organization = getattr(context, "organization", None)
        resource_user_id = getattr(resource, "user_id", None)
        resource_organization_id = getattr(resource, "organization_id", None)
        return bool(
            (user is not None and resource_user_id == user.id)
            or (organization is not None and resource_organization_id == organization.id)
        )

    def _read_json_payload(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            self._send_json({"success": False, "message": "Content-Length inválido."}, status=400)
            return None
        if length <= 0 or length > MAX_REQUEST_BODY_BYTES:
            self._send_json({"success": False, "message": "El cuerpo JSON está vacío o supera 1 MiB."}, status=413 if length > MAX_REQUEST_BODY_BYTES else 400)
            return None
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json({"success": False, "message": "JSON inválido."}, status=400)
            return None
        if not isinstance(payload, dict):
            self._send_json({"success": False, "message": "El cuerpo debe ser un objeto JSON."}, status=400)
            return None
        return payload

    @staticmethod
    def _sync_active_assistant_context_locked() -> Any:
        """Refresh the Engine context from the persisted active selection.

        Caller must hold engine_lock so context mutations, activation and
        cognitive executions observe one serialized context transition.
        """
        context = engine.context_store.build_active_context()
        engine.set_assistant_context(context)
        return context

    def _activate_context(self) -> None:
        payload = self._read_json_payload()
        if payload is None:
            return
        user_id = payload.get("user_id")
        organization_id = payload.get("organization_id")
        project_id = payload.get("project_id")
        if user_id is not None and not isinstance(user_id, str):
            self._send_json({"success": False, "message": "user_id debe ser texto o null."}, status=400)
            return
        if organization_id is not None and not isinstance(organization_id, str):
            self._send_json({"success": False, "message": "organization_id debe ser texto o null."}, status=400)
            return
        if project_id is not None and not isinstance(project_id, str):
            self._send_json({"success": False, "message": "project_id debe ser texto o null."}, status=400)
            return
        try:
            # Validate references, persist the selection and swap the Engine
            # context in one critical section. Concurrent profile mutations or
            # activations cannot invalidate the validated selection in between.
            with engine_lock:
                if user_id and engine.context_store.get_user(user_id) is None:
                    self._send_json({"success": False, "message": "Usuario de contexto no encontrado."}, status=404)
                    return
                if organization_id and engine.context_store.get_organization(organization_id) is None:
                    self._send_json({"success": False, "message": "Organización de contexto no encontrada."}, status=404)
                    return
                engine.context_store.set_active_context(
                    user_id=user_id,
                    organization_id=organization_id,
                    project_id=project_id,
                )
                context = self._sync_active_assistant_context_locked()
            self._send_json({
                "success": True,
                "context": context.to_dict(),
                "security_note": "El contexto activo no concede permisos de ejecución. Las acciones siguen sujetas a Security y a las asignaciones explícitas del actor.",
            })
        except Exception as exc:
            self._send_json({"success": False, "message": str(exc)}, status=400)

    def _create_document_resource(self, payload: dict[str, Any]) -> Document:
        source = str(payload.get("source", "manual")).strip()
        artifact_id = None
        if source and source != "manual":
            parsed = DocumentSource.from_location(source)
            if parsed.scheme != "local":
                raise ValueError("En esta versión solo se admiten archivos locales.")
            local_path = Path(parsed.location).expanduser()
            if not local_path.is_file():
                raise ValueError("El archivo local indicado no existe o no es un archivo.")
            if local_path.stat().st_size > 25 * 1024 * 1024:
                raise ValueError("El archivo supera el límite de 25 MiB para ingestión local.")
            artifact = DocumentArtifact.create(location=source, size=local_path.stat().st_size)
            engine.document_services.artifact_store.add(artifact)
            artifact_id = artifact.id
        document = Document.create(
            name=str(payload.get("name", "")).strip(),
            mime_type=str(payload.get("mime_type", "text/plain")),
            source=source,
            description=payload.get("description"),
            user_id=payload.get("user_id"),
            organization_id=payload.get("organization_id"),
            project_id=payload.get("project_id"),
            artifact_id=artifact_id,
            metadata=payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {},
        )
        return engine.document_services.document_store.add(document)

    @_engine_locked
    def _ingest_document(self, path: str) -> bool:
        prefix = "/api/documents/"
        suffix = "/ingest"
        if not path.startswith(prefix) or not path.endswith(suffix):
            return False
        document_id = path[len(prefix):-len(suffix)].strip("/")
        document = engine.document_services.document_store.get(document_id)
        if document is None or not self._resource_is_visible_in_active_context(document):
            # No revelar si el identificador existe en otro proyecto.
            self._send_json({"success": False, "message": "Documento no encontrado."}, status=404)
            return True
        if document.mime_type not in {"text/plain", "text/markdown"}:
            self._send_json({"success": False, "message": "Formato no soportado. Se admiten text/plain y text/markdown."}, status=415)
            return True
        if not document.artifact_id:
            self._send_json({"success": False, "message": "El documento no tiene un archivo local asociado."}, status=400)
            return True
        try:
            result = engine.document_services.document_service.ingest_with_validation(document)
            self._send_json({"success": True, "document": self._json_safe(result.document), "content": self._json_safe(result.content), "type_matches": result.type_matches})
        except (OSError, UnicodeError, ValueError) as exc:
            self._send_json({"success": False, "message": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"success": False, "message": str(exc)}, status=500)
        return True

    @_engine_locked
    def _create_assistant_resource(self, path: str) -> bool:
        factories = {
            "/api/context/users": lambda p: engine.context_store.add_user(UserProfile.create(
                str(p.get("name", "")).strip(), role=p.get("role"), organization_id=p.get("organization_id"),
                preferences=p.get("preferences") if isinstance(p.get("preferences"), dict) else {},
                responsibilities=tuple(p.get("responsibilities") or ()), priorities=tuple(p.get("priorities") or ()))),
            "/api/context/organizations": lambda p: engine.context_store.add_organization(OrganizationProfile.create(
                str(p.get("name", "")).strip(), industry=p.get("industry"), description=p.get("description"),
                areas=tuple(p.get("areas") or ()), rules=tuple(p.get("rules") or ()), priorities=tuple(p.get("priorities") or ()),
                metadata=p.get("metadata") if isinstance(p.get("metadata"), dict) else {})),
            "/api/context/projects": lambda p: engine.context_store.add_project(ProjectContext.create(
                str(p.get("name", "")).strip(), str(p.get("organization_id", "")).strip(), description=p.get("description"),
                status=str(p.get("status", "active")), responsible_user_ids=tuple(p.get("responsible_user_ids") or ()),
                metadata=p.get("metadata") if isinstance(p.get("metadata"), dict) else {})),
            "/api/tasks": lambda p: engine.task_store.add(Task.create(
                str(p.get("title", "")).strip(), description=p.get("description"), priority=str(p.get("priority", "normal")),
                user_id=p.get("user_id"), organization_id=p.get("organization_id"), project_id=p.get("project_id"),
                due_at=datetime.fromisoformat(p["due_at"]) if p.get("due_at") else None)),
            "/api/processes": lambda p: engine.process_store.add(Process.create(
                str(p.get("name", "")).strip(), description=p.get("description"), user_id=p.get("user_id"),
                organization_id=p.get("organization_id"), project_id=p.get("project_id"))),
            "/api/rules": lambda p: engine.rule_store.add(Rule.create(
                str(p.get("name", "")).strip(), description=p.get("description"), user_id=p.get("user_id"),
                organization_id=p.get("organization_id"), project_id=p.get("project_id"))),
            "/api/documents": lambda p: self._create_document_resource(p),
        }
        factory = factories.get(path)
        if factory is None:
            return False
        payload = self._read_json_payload()
        if payload is None:
            return True
        required = "title" if path == "/api/tasks" else "name"
        if not isinstance(payload.get(required), str) or not payload[required].strip():
            self._send_json({"success": False, "message": f"El campo '{required}' es obligatorio."}, status=400)
            return True
        if path == "/api/context/projects" and not payload.get("organization_id"):
            self._send_json({"success": False, "message": "organization_id es obligatorio para un proyecto."}, status=400)
            return True

        if path in {"/api/tasks", "/api/processes", "/api/rules", "/api/documents"}:
            context = getattr(engine, "assistant_context", None)
            context_user = getattr(context, "user", None)
            context_organization = getattr(context, "organization", None)
            active_user_id = getattr(context_user, "id", None)
            active_organization_id = getattr(context_organization, "id", None)
            context_metadata = getattr(context, "metadata", {}) or {}
            active_project_id = context_metadata.get("active_project_id")
            has_active_context = bool(
                active_user_id or active_organization_id or active_project_id
            )

            # Processes, Rules and Documents require an explicit operational
            # context. Tasks retain the documented local-single-user mode.
            if path != "/api/tasks" and not has_active_context:
                self._send_json({
                    "success": False,
                    "message": "Activá un usuario, organización o proyecto antes de crear este recurso.",
                }, status=409)
                return True

            for field, active_value in (
                ("user_id", active_user_id),
                ("organization_id", active_organization_id),
            ):
                requested_value = payload.get(field)
                if requested_value is not None and requested_value != active_value:
                    self._send_json({
                        "success": False,
                        "message": "El ámbito indicado no coincide con el contexto activo.",
                    }, status=404)
                    return True
                if active_value is not None:
                    payload[field] = active_value

            requested_project_id = payload.get("project_id")
            if requested_project_id is not None:
                visible_project_ids = (
                    project_ids_for_context(context)
                    if context is not None
                    else frozenset()
                )
                if requested_project_id not in visible_project_ids:
                    self._send_json({"success": False, "message": "El proyecto indicado no pertenece al contexto activo."}, status=404)
                    return True
            elif active_project_id is not None:
                payload["project_id"] = active_project_id

        if path in {"/api/tasks", "/api/processes", "/api/rules", "/api/documents"}:
            requested_project_id = payload.get("project_id")
            if requested_project_id is not None:
                context = getattr(engine, "assistant_context", None)
                visible_project_ids = project_ids_for_context(context) if context is not None else frozenset()
                if requested_project_id not in visible_project_ids:
                    self._send_json({"success": False, "message": "El proyecto indicado no pertenece al contexto activo."}, status=404)
                    return True
        try:
            result = factory(payload)
            self._send_json({"success": True, "item": self._json_safe(result)}, status=201)
        except (TypeError, ValueError) as exc:
            self._send_json({"success": False, "message": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"success": False, "message": str(exc)}, status=500)
        return True

    @_engine_locked
    def _delete_assistant_resource(self, path: str) -> bool:
        context_prefixes = {
            "/api/context/users/": engine.context_store.remove_user,
            "/api/context/organizations/": engine.context_store.remove_organization,
            "/api/context/projects/": engine.context_store.remove_project,
        }
        for prefix, remover in context_prefixes.items():
            if path.startswith(prefix):
                item_id = path[len(prefix):].strip()
                if not item_id or "/" in item_id:
                    self._send_json({"success": False, "message": "ID inválido."}, status=400)
                    return True
                with engine_lock:
                    removed = remover(item_id)
                    if removed is not None:
                        self._sync_active_assistant_context_locked()
                if removed is None:
                    self._send_json({"success": False, "message": "Recurso no encontrado."}, status=404)
                else:
                    self._send_json({"success": True, "item": self._json_safe(removed)})
                return True
        prefixes = {
            "/api/tasks/": engine.task_store,
            "/api/processes/": engine.process_store,
            "/api/rules/": engine.rule_store,
            "/api/documents/": engine.document_services.document_service,
        }
        for prefix, store in prefixes.items():
            if path.startswith(prefix):
                item_id = path[len(prefix):].strip()
                if not item_id or "/" in item_id:
                    self._send_json({"success": False, "message": "ID inválido."}, status=400)
                    return True
                current = (
                    engine.document_services.document_store.get(item_id)
                    if prefix == "/api/documents/"
                    else store.get(item_id)
                )
                if current is None or not self._resource_is_visible_in_active_context(current):
                    self._send_json({"success": False, "message": "Recurso no encontrado."}, status=404)
                    return True
                removed = store.remove_document(item_id) if prefix == "/api/documents/" else store.remove(item_id)
                if removed is None:
                    self._send_json({"success": False, "message": "Recurso no encontrado."}, status=404)
                else:
                    self._send_json({"success": True, "item": self._json_safe(removed)})
                return True
        return False

    # =========================================================
    # LEARNING CANDIDATE PROMOTION
    # =========================================================

    def _handle_learning_candidate_promote(self) -> None:
        try:
            content_length = int(
                self.headers.get("Content-Length", "0")
            )
            if content_length <= 0:
                self._send_json(
                    {"success": False, "message": "El cuerpo JSON es obligatorio."},
                    status=400,
                )
                return
            if content_length > MAX_REQUEST_BODY_BYTES:
                self._send_json(
                    {"success": False, "message": "El cuerpo supera el límite de 1 MiB."},
                    status=413,
                )
                return

            body = self.rfile.read(content_length)
            candidate = json.loads(body.decode("utf-8"))

            if not isinstance(candidate, dict):
                self._send_json(
                    {"success": False, "message": "Learning candidate must be an object."},
                    status=400,
                )
                return

            candidate_id = candidate.get("id")
            knowledge = candidate.get("knowledge")
            insight_id = candidate.get("insightId")
            source_cycle_ids = candidate.get("sourceCycleIds")
            evidence_keys = candidate.get("evidenceKeys")

            if not isinstance(candidate_id, str) or not candidate_id.strip():
                self._send_json(
                    {"success": False, "message": "Candidate id is required."},
                    status=400,
                )
                return

            if not isinstance(knowledge, str) or not knowledge.strip():
                self._send_json(
                    {"success": False, "message": "Candidate knowledge is required."},
                    status=400,
                )
                return

            if not isinstance(insight_id, str) or not insight_id.strip():
                self._send_json(
                    {"success": False, "message": "Insight id is required."},
                    status=400,
                )
                return

            if not isinstance(source_cycle_ids, list):
                source_cycle_ids = []

            if not isinstance(evidence_keys, list):
                evidence_keys = []

            memory_key = f"insight:{candidate_id}"

            with engine_lock:
                fact = engine.semantic_memory.learn(
                    memory_key,
                    "cognitive_pattern",
                    knowledge.strip(),
                    confidence=0.85,
                    source="cognitive_insight",
                    metadata={
                        "candidate_id": candidate_id,
                        "insight_id": insight_id,
                        "source_cycle_ids": [str(item) for item in source_cycle_ids],
                        "evidence_keys": [str(item) for item in evidence_keys],
                        "promoted_from": "console_learning_candidate",
                    },
                )

            self._send_json(
                {
                    "success": True,
                    "memory_key": memory_key,
                    "promoted_at": datetime.now().astimezone().isoformat(),
                    "fact": fact,
                }
            )

        except json.JSONDecodeError:
            self._send_json(
                {"success": False, "message": "Invalid JSON."},
                status=400,
            )
        except Exception as exc:
            self._send_json(
                {"success": False, "message": str(exc)},
                status=500,
            )

    # =========================================================
    # REMINDER CREATION
    # =========================================================

    @_engine_locked
    def _handle_reminder_create(self) -> None:
        try:
            content_length = int(
                self.headers.get("Content-Length", "0")
            )
            if content_length <= 0:
                self._send_json({
                    "success": False,
                    "message": "El cuerpo JSON es obligatorio.",
                }, status=400)
                return
            if content_length > MAX_REQUEST_BODY_BYTES:
                self._send_json({
                    "success": False,
                    "message": "El cuerpo supera el límite de 1 MiB.",
                }, status=413)
                return

            body = self.rfile.read(content_length)
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json({
                "success": False,
                "message": "El cuerpo debe contener JSON válido.",
            }, status=400)
            return

        if not isinstance(payload, dict):
            self._send_json({
                "success": False,
                "message": "El cuerpo debe ser un objeto JSON.",
            }, status=400)
            return

        message = payload.get("message")
        trigger_raw = payload.get("trigger_at")

        if not isinstance(message, str) or not message.strip():
            self._send_json({
                "success": False,
                "message": "El campo 'message' es obligatorio.",
            }, status=400)
            return

        if not isinstance(trigger_raw, str):
            self._send_json({
                "success": False,
                "message": "El campo 'trigger_at' es obligatorio.",
            }, status=400)
            return

        try:
            trigger_at = datetime.fromisoformat(
                trigger_raw.replace("Z", "+00:00")
            )
        except ValueError:
            self._send_json({
                "success": False,
                "message": "La fecha debe tener formato ISO 8601.",
            }, status=400)
            return

        if trigger_at.tzinfo is None or trigger_at.utcoffset() is None:
            self._send_json({
                "success": False,
                "message": "La fecha debe incluir zona horaria.",
            }, status=400)
            return

        trigger_at = trigger_at.astimezone(timezone.utc)

        if trigger_at <= datetime.now(timezone.utc):
            self._send_json({
                "success": False,
                "message": "La fecha debe ser futura.",
            }, status=400)
            return

        context = getattr(engine, "assistant_context", None)
        active_project_id = (
            context.metadata.get("active_project_id")
            if context is not None
            else None
        )
        if (
            active_project_id is not None
            and active_project_id not in project_ids_for_context(context)
        ):
            self._send_json({
                "success": False,
                "message": "El proyecto activo no pertenece al contexto actual.",
            }, status=409)
            return

        reminder = Reminder.create(
            message=message.strip(),
            trigger_at=trigger_at,
            user_id=(
                context.user.id
                if context is not None and context.user is not None
                else None
            ),
            organization_id=(
                context.organization.id
                if context is not None and context.organization is not None
                else None
            ),
            project_id=active_project_id,
        )

        store = assistant_services.reminder_store
        scheduler = assistant_services.reminder_scheduler

        try:
            store.add(reminder)
            scheduler.schedule(reminder)
        except Exception:
            try:
                scheduler.cancel(reminder.id)
            except Exception:
                pass

            store.remove(reminder.id)

            self._send_json({
                "success": False,
                "message": "No se pudo programar el recordatorio.",
            }, status=500)
            return

        self._send_json({
            "success": True,
            "reminder": self._reminder_to_dict(reminder),
        }, status=201)

    # =========================================================
    # POST
    # =========================================================

    def do_POST(self) -> None:

        if self._reject_untrusted_request():
            return

        request_path = urlsplit(self.path).path

        if request_path == "/api/browser/session":
            self._create_browser_session()
            return

        if request_path == "/api/shutdown":
            self._send_json({"success": True, "message": "Apagado ordenado solicitado."}, status=202)
            server_to_stop = http_server
            if server_to_stop is not None:
                threading.Thread(
                    target=lambda: (threading.Event().wait(0.2), server_to_stop.shutdown()),
                    name="nexus-http-shutdown",
                    daemon=True,
                ).start()
            return

        if request_path == "/api/context/activate":
            self._activate_context()
            return

        if request_path == "/api/confirm":
            payload = self._read_json_payload()
            if payload is None:
                return
            token = payload.get("token")
            approved = payload.get("approved")
            if not isinstance(token, str) or not token:
                self._send_json({"success": False, "message": "El token de confirmación es obligatorio."}, status=400)
                return
            if not isinstance(approved, bool):
                self._send_json({"success": False, "message": "approved debe ser true o false."}, status=400)
                return
            try:
                with engine_lock:
                    result = engine.confirm_cognitive_operation(token, approved=approved)
                self._send_json({
                    "success": result.success,
                    "message": result.message,
                    "output": result.output,
                    "metadata": result.metadata,
                }, status=200 if result.success else 400)
            except Exception as exc:
                self._send_json({"success": False, "message": str(exc)}, status=500)
            return

        if self._ingest_document(request_path):
            return

        if self._create_assistant_resource(request_path):
            return

        if request_path == "/api/voice/start":
            success, message = start_voice_process()
            self._send_json({"success": success, "message": message}, status=202 if success else 409)
            return

        if request_path == "/api/voice/stop":
            success, message = stop_voice_process()
            self._send_json({"success": success, "message": message}, status=200 if success else 409)
            return

        if request_path == "/api/reminders":
            self._handle_reminder_create()
            return

        if self.path == "/api/learning/candidates/promote":
            self._handle_learning_candidate_promote()
            return

        if self.path != "/api/execute":

            self.send_error(404)

            return

        try:
            # -------------------------------------------------
            # BODY
            # -------------------------------------------------

            try:
                content_length = int(
                    self.headers.get(
                        "Content-Length",
                        "0",
                    )
                )
            except (TypeError, ValueError):
                self._send_json(
                    {
                        "success": False,
                        "message": "Content-Length inválido.",
                    },
                    status=400,
                )
                return

            if content_length <= 0:
                self._send_json(
                    {
                        "success": False,
                        "message": "El cuerpo JSON es obligatorio.",
                    },
                    status=400,
                )
                return

            if content_length > MAX_REQUEST_BODY_BYTES:
                self._send_json(
                    {
                        "success": False,
                        "message": "El cuerpo supera el límite de 1 MiB.",
                    },
                    status=413,
                )
                return

            body = self.rfile.read(content_length)

            try:
                payload = json.loads(
                    body.decode("utf-8")
                )
            except (
                json.JSONDecodeError,
                UnicodeDecodeError,
            ):
                self._send_json(
                    {
                        "success": False,
                        "message": "El cuerpo debe contener JSON válido.",
                    },
                    status=400,
                )
                return

            if not isinstance(payload, dict):
                self._send_json(
                    {
                        "success": False,
                        "message": "El cuerpo debe ser un objeto JSON.",
                    },
                    status=400,
                )
                return

            text = payload.get("text")

            # -------------------------------------------------
            # VALIDATION
            # -------------------------------------------------

            if not isinstance(text, str):
                self._send_json(
                    {
                        "success": False,
                        "message": "El campo 'text' es obligatorio.",
                    },
                    status=400,
                )
                return

            text = text.strip()

            if not text:
                self._send_json(
                    {
                        "success": False,
                        "message": "La instrucción no puede estar vacía.",
                    },
                    status=400,
                )
                return

            # -------------------------------------------------
            # EXECUTION
            # -------------------------------------------------

            if (
                assistant_loop is None
                or not assistant_loop.is_running()
            ):
                self._send_json(
                    {
                        "success": False,
                        "message": "El runtime asíncrono no está disponible.",
                    },
                    status=503,
                )
                return

            with engine_lock:
                memory_before = engine.memory.count()

                future = asyncio.run_coroutine_threadsafe(
                    engine.execute(text),
                    assistant_loop,
                )

                result = future.result()

                memory_after = engine.memory.count()

                all_entries = engine.memory.all()

                execution_entries = all_entries[
                    memory_before:memory_after
                ]

                trace = self._build_trace(
                    execution_entries
                )

                # Memoria después
                memory_after = (
                    engine.memory.count()
                )

                # Entradas generadas
                all_entries = (
                    engine.memory.all()
                )

                execution_entries = (
                    all_entries[
                        memory_before:
                        memory_after
                    ]
                )

                # Trace
                trace = self._build_trace(
                    execution_entries
                )

            # -------------------------------------------------
            # PUBLIC RESPONSE
            # -------------------------------------------------

            response_text = (
                result.metadata.get(
                    "response"
                )
                if isinstance(
                    result.metadata,
                    dict,
                )
                else None
            )

            if not isinstance(
                response_text,
                str,
            ) or not response_text.strip():

                response_text = result.message

            self._send_json(
                {
                    "success": result.success,
                    "message": response_text,
                    "output": result.output,
                    "artifacts": result.artifacts,
                    "metadata": result.metadata,
                    "execution_time": result.execution_time,
                    "memory_count": (
                        engine.memory.count()
                    ),
                    "trace": trace,
                }
            )

        except Exception as exc:

            self._send_json(
                {
                    "success": False,
                    "message": (
                        f"Error interno: {exc}"
                    ),
                },
                500,
            )

    # =========================================================
    # RESOURCE UPDATE
    # =========================================================

    @_engine_locked
    def do_PUT(self) -> None:
        if self._reject_untrusted_request():
            return
        path = unquote(urlsplit(self.path).path)
        segments = path.strip("/").split("/")
        if len(segments) not in (3, 4) or segments[0] != "api":
            self.send_error(404)
            return
        resource, item_id = segments[1], segments[2] if len(segments) == 3 else segments[3]
        stores: dict[str, tuple[Any, Any, Any]] = {
            "tasks": (engine.task_store, Task, TaskStatus),
            "processes": (engine.process_store, Process, ProcessStatus),
            "rules": (engine.rule_store, Rule, RuleStatus),
            "documents": (engine.document_services.document_store, Document, None),
            "context/users": (engine.context_store, UserProfile, None),
            "context/organizations": (engine.context_store, OrganizationProfile, None),
            "context/projects": (engine.context_store, ProjectContext, None),
        }
        # Context paths have four segments: /api/context/{kind}/{id}.
        if len(segments) == 4 and segments[1] == "context":
            resource = f"context/{segments[2]}"
            item_id = segments[3]
        if resource not in stores:
            self.send_error(404)
            return
        store, model_type, status_type = stores[resource]
        context_getters = {
            "context/users": engine.context_store.get_user,
            "context/organizations": engine.context_store.get_organization,
            "context/projects": engine.context_store.get_project,
        }
        getter = context_getters.get(resource)
        current = getter(item_id) if getter is not None else store.get(item_id)
        if current is None or (
            resource in {"tasks", "processes", "rules", "documents"}
            and not self._resource_is_visible_in_active_context(current)
        ):
            self._send_json({"success": False, "message": "Recurso no encontrado."}, status=404)
            return
        payload = self._read_json_payload()
        if payload is None:
            return
        if resource in {"tasks", "processes", "rules", "documents"}:
            immutable_scope_fields = {"user_id", "organization_id", "project_id"}
            attempted_scope_changes = immutable_scope_fields.intersection(payload)
            if attempted_scope_changes:
                self._send_json({
                    "success": False,
                    "message": "Los campos de pertenencia (user_id, organization_id, project_id) no se pueden modificar desde esta API.",
                }, status=400)
                return
        allowed = {item.name for item in fields(model_type)} - {"id", "created_at"}
        changes = {key: value for key, value in payload.items() if key in allowed}
        if "status" in changes and status_type is not None:
            try:
                changes["status"] = status_type(changes["status"])
            except ValueError:
                self._send_json({"success": False, "message": "Estado inválido."}, status=400)
                return
        if resource == "tasks" and "status" in changes:
            try:
                target = changes.pop("status")
                updated = transition_task(current, target)
                if changes:
                    updated = replace(updated, **changes)
            except InvalidTaskTransition as exc:
                self._send_json({"success": False, "message": str(exc)}, status=409)
                return
        else:
            if resource == "tasks" and changes.get("due_at"):
                try:
                    changes["due_at"] = datetime.fromisoformat(changes["due_at"])
                except (TypeError, ValueError):
                    self._send_json({"success": False, "message": "due_at debe ser ISO 8601."}, status=400)
                    return
            if resource == "documents":
                changes["updated_at"] = datetime.now(timezone.utc)
            try:
                updated = replace(current, **changes)
            except (TypeError, ValueError) as exc:
                self._send_json({"success": False, "message": str(exc)}, status=400)
                return
        updaters = {
            "context/users": engine.context_store.update_user,
            "context/organizations": engine.context_store.update_organization,
            "context/projects": engine.context_store.update_project,
        }
        try:
            if resource in updaters:
                with engine_lock:
                    updaters[resource](updated)
                    self._sync_active_assistant_context_locked()
            else:
                store.update(updated)
            self._send_json({"success": True, "item": self._json_safe(updated)})
        except (TypeError, ValueError, KeyError) as exc:
            self._send_json({"success": False, "message": str(exc)}, status=400)

    # =========================================================
    # REMINDER CANCELLATION
    # =========================================================

    @_engine_locked
    def do_DELETE(self) -> None:

        if self._reject_untrusted_request():
            return
        path = unquote(urlsplit(self.path).path)
        if self._delete_assistant_resource(path):
            return
        prefix = "/api/reminders/"

        if not path.startswith(prefix):
            self.send_error(404)
            return

        reminder_id = path[len(prefix):].strip()

        if not reminder_id or "/" in reminder_id:
            self._send_json({
                "success": False,
                "message": "ID de recordatorio inválido.",
            }, status=400)
            return

        store = assistant_services.reminder_store
        scheduler = assistant_services.reminder_scheduler
        reminder = store.get(reminder_id)

        if reminder is None:
            self._send_json({
                "success": False,
                "message": "Recordatorio no encontrado.",
            }, status=404)
            return

        context = getattr(engine, "assistant_context", None)
        resolver = ReminderResolver(store)
        visible_reminders = resolver.resolve(context) if context is not None else []
        visible_ids = {item.id for item in visible_reminders}
        visible_ids.update(item.id for item in resolver.local_relevant())
        if reminder_id not in visible_ids:
            self._send_json({
                "success": False,
                "message": "Recordatorio no encontrado.",
            }, status=404)
            return

        if reminder.status is not ReminderStatus.PENDING:
            self._send_json({
                "success": False,
                "message": "Solo se pueden cancelar recordatorios pendientes.",
                "status": reminder.status.value,
            }, status=409)
            return

        try:
            scheduler.cancel(reminder_id)
        except InvalidReminderTransition:
            self._send_json({
                "success": False,
                "message": "El estado del recordatorio cambió y no puede cancelarse.",
            }, status=409)
            return
        except Exception:
            self._send_json({
                "success": False,
                "message": "No se pudo cancelar el recordatorio.",
            }, status=500)
            return

        updated = store.get(reminder_id)

        if updated is None or updated.status is not ReminderStatus.CANCELLED:
            self._send_json({
                "success": False,
                "message": "No se pudo confirmar la cancelación.",
            }, status=500)
            return

        self._send_json({
            "success": True,
            "reminder": self._reminder_to_dict(updated),
        })

    # =========================================================
    # LOG
    # =========================================================

    def log_message(
        self,
        format,
        *args,
    ) -> None:

        print(
            f"[NEXUS] {format % args}"
        )


# =============================================================
# SERVER
# =============================================================


class NexusHTTPServer(ThreadingHTTPServer):
    # server_close() waits for active request handlers. SSE handlers observe
    # http_shutdown_event and exit promptly, so SQLite is not closed beneath
    # an active HTTP request thread.
    daemon_threads = False
    block_on_close = True


def _request_graceful_shutdown(signum: int, _frame: Any) -> None:
    """Convert process shutdown signals into the normal cleanup path."""
    raise KeyboardInterrupt(f"Señal de apagado recibida: {signum}")


def main() -> None:
    global assistant_loop, http_server

    # El smoke test y los cierres desde consola deben recorrer el bloque
    # finally para detener servicios y cerrar todas las conexiones SQLite.
    # En Windows CTRL+BREAK llega como SIGBREAK; en Unix se usa SIGTERM.
    for signal_name in ("SIGTERM", "SIGBREAK"):
        shutdown_signal = getattr(signal, signal_name, None)
        if shutdown_signal is not None:
            signal.signal(shutdown_signal, _request_graceful_shutdown)

    http_shutdown_event.clear()
    server = NexusHTTPServer(
        (HOST, PORT),
        NexusHandler,
    )
    http_server = server

    assistant_loop = asyncio.new_event_loop()

    def run_assistant_loop() -> None:
        asyncio.set_event_loop(assistant_loop)
        assistant_loop.run_forever()

    assistant_thread = threading.Thread(
        target=run_assistant_loop,
        name="nexus-assistant-services",
        daemon=True,
    )

    assistant_thread.start()

    try:
        # Iniciar los servicios dentro del bucle persistente.
        asyncio.run_coroutine_threadsafe(
            assistant_lifecycle.start(),
            assistant_loop,
        ).result()

        print("✓ Reminder Store")
        print("✓ Reminder Scheduler")
        print(f"✓ Servidor HTTP activo en http://{HOST}:{PORT}")

        server.serve_forever()

    except KeyboardInterrupt:
        print()
        print("NEXUS detenido.")

    finally:
        # El proceso Vosk de la consola web es independiente del servidor.
        # Intentamos detenerlo antes de cerrar los servicios de NEXUS.
        http_shutdown_event.set()
        shutdown_voice_process()
        # With non-daemon request threads, server_close waits until active
        # handlers (including SSE streams) have released their resources.
        print("[NEXUS] Esperando cierre de solicitudes HTTP activas...", flush=True)
        server.server_close()
        print("[NEXUS] Solicitudes HTTP cerradas.", flush=True)
        http_server = None

        try:
            if assistant_loop.is_running():
                print("[NEXUS] Deteniendo servicios y scheduler...", flush=True)
                asyncio.run_coroutine_threadsafe(
                    assistant_lifecycle.stop(),
                    assistant_loop,
                ).result(timeout=10)
                print("[NEXUS] Servicios detenidos.", flush=True)

        finally:
            if assistant_loop.is_running():
                assistant_loop.call_soon_threadsafe(
                    assistant_loop.stop
                )

            print("[NEXUS] Esperando cierre del event loop...", flush=True)
            assistant_thread.join(timeout=10)

            if assistant_thread.is_alive():
                # Never close repositories while the scheduler/service loop
                # may still be using them. The process will release OS handles
                # on exit; preserving live connections is safer than racing a
                # background task and producing a partially closed runtime.
                print(
                    "[NEXUS] El hilo de servicios no terminó dentro del plazo; "
                    "se omite el cierre de almacenes SQLite para evitar uso concurrente."
                )
            else:
                assistant_loop.close()

                close_semantic_memory = getattr(
                    engine.semantic_memory,
                    "close",
                    None,
                )
                if callable(close_semantic_memory):
                    try:
                        close_semantic_memory()
                    except Exception as exc:
                        print(f"[NEXUS] No se pudo cerrar la memoria semántica: {exc}")

                # Close every SQLite repository only after the HTTP and
                # scheduler loops have stopped completely.
                stores = [
                    engine.runtime.execution_store,
                    engine.episode_memory,
                    engine.conversation_memory,
                    engine.context_store,
                    engine.task_store,
                    engine.process_store,
                    engine.rule_store,
                    engine.document_services.document_store,
                    engine.document_services.artifact_store,
                    engine.document_services.content_store,
                    engine.document_services.ingestion_record_store,
                    engine.document_services.content_version_store,
                    engine.document_services.knowledge_record_store,
                    assistant_services.reminder_store,
                ]
                for store in stores:
                    close = getattr(store, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception as exc:
                            print(f"[NEXUS] No se pudo cerrar un almacén: {exc}")


if __name__ == "__main__":
    main()
