from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WrittenFile:
    path: str
    name: str
    size_bytes: int


class LocalDocumentWriter:
    """Writes user-requested files only inside the configured NEXUS workspace."""

    def __init__(self, workspace: str | Path | None = None) -> None:
        configured = workspace or os.environ.get("NEXUS_WORKSPACE_DIR")
        self.workspace = Path(configured).expanduser().resolve() if configured else (Path.home() / "Documents" / "NEXUS").resolve()

    def write(self, *, name: str, content: str, overwrite: bool = False) -> WrittenFile:
        safe_name = Path(name).name.strip()
        if not safe_name or safe_name in {".", ".."} or safe_name != name.strip():
            raise ValueError("El nombre del archivo no es válido; no se permiten rutas.")
        if not re.search(r"\.[A-Za-z0-9]{1,10}$", safe_name):
            safe_name += ".md"
        if not isinstance(content, str) or not content.strip():
            raise ValueError("El contenido del documento no puede estar vacío.")
        self.workspace.mkdir(parents=True, exist_ok=True)
        target = (self.workspace / safe_name).resolve()
        if target.parent != self.workspace:
            raise ValueError("La ruta solicitada queda fuera del espacio de trabajo NEXUS.")
        if not overwrite:
            # Creación exclusiva: evita sobrescrituras accidentales y resuelve
            # de forma idempotente los reintentos de una misma solicitud.
            try:
                with target.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
            except FileExistsError:
                if not target.is_file():
                    raise FileExistsError(f"La ruta ya existe y no es un archivo regular: {target}")
                try:
                    existing_content = target.read_text(encoding="utf-8")
                except (OSError, UnicodeError) as exc:
                    raise FileExistsError(
                        f"El archivo ya existe y no se pudo verificar su contenido: {target}"
                    ) from exc
                if existing_content != content:
                    raise FileExistsError(
                        f"El archivo ya existe con contenido diferente; se conservó sin cambios: {target}. "
                        "Solicitá autorización explícita para reemplazarlo."
                    )
        else:
            # La sustitución autorizada se hace mediante un temporal en el
            # mismo directorio para que replace sea atómico en el volumen.
            temporary = target.with_name(target.name + ".nexus-tmp")
            try:
                with temporary.open("w", encoding="utf-8", newline="\n") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                temporary.replace(target)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

        verified = target.read_text(encoding="utf-8")
        if verified != content:
            raise IOError("La verificación posterior a la escritura no coincide.")
        return WrittenFile(str(target), target.name, target.stat().st_size)
