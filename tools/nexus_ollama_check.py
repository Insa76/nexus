from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
for _package_source in sorted((PROJECT_ROOT / "packages").glob("*/src")):
    sys.path.insert(0, str(_package_source))

import httpx

from planner.conversation_provider import ConversationProvider
from planner.ollama_intent_provider import OllamaIntentProvider


def _model_names(payload: Any) -> set[str]:
    if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
        return set()
    names: set[str] = set()
    for model in payload["models"]:
        if not isinstance(model, dict):
            continue
        for key in ("name", "model"):
            value = model.get(key)
            if isinstance(value, str) and value.strip():
                names.add(value.strip())
    return names


async def validate_ollama() -> dict[str, Any]:
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    intent_model = os.environ.get("NEXUS_OLLAMA_INTENT_MODEL", "llama3:latest").strip()
    conversation_model = os.environ.get("NEXUS_OLLAMA_CONVERSATION_MODEL", "llama3:latest").strip()
    if not intent_model or not conversation_model:
        raise RuntimeError("Los nombres de modelos NEXUS_OLLAMA_*_MODEL no pueden estar vacíos.")

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)
        ) as client:
            response = await client.get(f"{host}/api/tags")
            response.raise_for_status()
            installed = _model_names(response.json())
    except httpx.HTTPError as exc:
        raise RuntimeError(f"No se pudo consultar Ollama en {host}: {type(exc).__name__}: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("Ollama devolvió un catálogo de modelos inválido.") from exc

    missing = sorted({intent_model, conversation_model} - installed)
    if missing:
        raise RuntimeError(
            "Faltan modelos configurados en Ollama: " + ", ".join(missing)
            + ". Descargalos con `ollama pull <modelo>` antes del cierre."
        )

    capabilities = [
        {
            "name": "windows.open_app",
            "action": "system.open_app",
            "description": "Abre una aplicación de Windows.",
            "parameters": {
                "application": {
                    "type": "string",
                    "required": True,
                    "description": "Nombre de la aplicación.",
                }
            },
        }
    ]
    intent_provider = OllamaIntentProvider(model=intent_model, host=host)
    # El modelo puede estar frío en el primer uso; el test permite una carga inicial razonable.
    intent_provider.REQUEST_TIMEOUT_SECONDS = 90.0

    started = time.monotonic()
    intent = await intent_provider.recognize(
        "Abrí Spotify",
        capabilities=capabilities,
        context={},
    )
    intent_elapsed = time.monotonic() - started
    if intent.action != "system.open_app" or not str(intent.parameters.get("application", "")).strip():
        raise RuntimeError(
            f"Ollama respondió, pero no resolvió la intención de prueba. Acción recibida: {intent.action!r}."
        )

    conversation_provider = ConversationProvider(
        model=conversation_model,
        host=host,
        timeout=180.0,
        num_ctx=2048,
        num_predict=96,
    )
    started = time.monotonic()
    answer = await conversation_provider.respond(
        "Explicá en dos oraciones qué es NEXUS y para qué sirve."
    )
    conversation_elapsed = time.monotonic() - started
    if not isinstance(answer, str) or len(answer.strip()) < 20:
        raise RuntimeError("Ollama no produjo una respuesta conversacional utilizable.")

    return {
        "host": host,
        "intent_model": intent_model,
        "intent_action": intent.action,
        "intent_application": intent.parameters.get("application"),
        "intent_seconds": round(intent_elapsed, 2),
        "conversation_model": conversation_model,
        "conversation_characters": len(answer.strip()),
        "conversation_seconds": round(conversation_elapsed, 2),
        "installed_models": sorted(installed),
    }


def main() -> int:
    try:
        result = asyncio.run(validate_ollama())
    except Exception as exc:
        print(f"OLLAMA CHECK FAILED: {exc}", file=sys.stderr)
        return 1
    print("OLLAMA CHECK PASSED")
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
