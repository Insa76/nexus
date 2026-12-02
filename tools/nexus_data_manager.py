from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

FORMAT_NAME = "nexus-v1-backup"
FORMAT_VERSION = 1
RUNTIME_HOST = "127.0.0.1"
RUNTIME_PORT = 8765
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 20 * 1024 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 100_000

DATABASES: dict[str, tuple[str, str]] = {
    "assistant": (
        "NEXUS_ASSISTANT_DB_PATH",
        "assistant.db",
    ),
    "executions": (
        "NEXUS_EXECUTIONS_DB_PATH",
        "executions.db",
    ),
    "security": (
        "NEXUS_SECURITY_DB_PATH",
        "security.db",
    ),
    "semantic_memory": (
        "NEXUS_SEMANTIC_MEMORY_DB_PATH",
        "semantic_memory.db",
    ),
    "reminders": (
        "NEXUS_REMINDERS_DB_PATH",
        "reminders.db",
    ),
}


class BackupError(RuntimeError):
    """Base error for backup and restore operations."""


class RuntimeActiveError(BackupError):
    """Raised when a consistent offline operation is attempted while NEXUS runs."""


class BackupFormatError(BackupError):
    """Raised when a backup archive is invalid or incomplete."""


class RestoreConflictError(BackupError):
    """Raised when restoring would overwrite a different user document."""


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%fZ")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_stream(stream: Any) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _safe_relative_path(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\\" in value:
        raise BackupFormatError(f"Ruta inválida en el respaldo: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise BackupFormatError(f"Ruta insegura en el respaldo: {value!r}")
    if path.parts and ":" in path.parts[0]:
        raise BackupFormatError(f"Ruta absoluta no permitida: {value!r}")
    return path


def _resolve_home(home: str | Path | None = None) -> Path:
    return Path(home).expanduser().resolve() if home is not None else Path.home().resolve()


def resolve_database_paths(home: str | Path | None = None) -> dict[str, Path]:
    home_path = _resolve_home(home)
    result: dict[str, Path] = {}
    for key, (environment_name, default_name) in DATABASES.items():
        configured = os.environ.get(environment_name)
        candidate = Path(configured).expanduser() if configured else home_path / ".nexus" / default_name
        result[key] = candidate.resolve()
    return result


def resolve_workspace_path(home: str | Path | None = None, workspace: str | Path | None = None) -> Path:
    if workspace is not None:
        return Path(workspace).expanduser().resolve()
    configured = os.environ.get("NEXUS_WORKSPACE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return _resolve_home(home) / "Documents" / "NEXUS"


def resolve_backup_dir(home: str | Path | None = None, backup_dir: str | Path | None = None) -> Path:
    if backup_dir is not None:
        return Path(backup_dir).expanduser().resolve()
    return _resolve_home(home) / ".nexus" / "backups"


def is_runtime_running(host: str = RUNTIME_HOST, port: int = RUNTIME_PORT, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _require_runtime_stopped() -> None:
    if is_runtime_running():
        raise RuntimeActiveError(
            f"NEXUS responde en {RUNTIME_HOST}:{RUNTIME_PORT}. Cerrá NEXUS antes de respaldar o restaurar."
        )


def _sqlite_backup(source: Path, destination: Path) -> dict[str, Any]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_uri = source.as_uri() + "?mode=ro"
    source_connection: sqlite3.Connection | None = None
    destination_connection: sqlite3.Connection | None = None
    try:
        source_connection = sqlite3.connect(source_uri, uri=True, timeout=15.0)
        destination_connection = sqlite3.connect(str(destination), timeout=15.0)
        source_connection.backup(destination_connection, pages=256, sleep=0.05)
        check_rows = destination_connection.execute("PRAGMA integrity_check").fetchall()
        check_values = [str(row[0]) for row in check_rows]
        if check_values != ["ok"]:
            raise BackupError(
                f"La base {source.name} no superó integrity_check: {'; '.join(check_values[:8])}"
            )
        user_version = int(destination_connection.execute("PRAGMA user_version").fetchone()[0])
        tables = [
            str(row[0])
            for row in destination_connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        destination_connection.close()
        destination_connection = None
        return {
            "integrity_check": "ok",
            "user_version": user_version,
            "tables": tables,
            "size_bytes": destination.stat().st_size if destination.exists() else 0,
            "sha256": _sha256_file(destination),
        }
    except sqlite3.Error as exc:
        raise BackupError(f"No se pudo respaldar la base {source}: {exc}") from exc
    finally:
        if destination_connection is not None:
            destination_connection.close()
        if source_connection is not None:
            source_connection.close()


def _copy_workspace(workspace: Path, destination: Path) -> tuple[list[dict[str, Any]], list[str]]:
    entries: list[dict[str, Any]] = []
    warnings: list[str] = []
    if not workspace.exists():
        return entries, warnings
    if not workspace.is_dir():
        raise BackupError(f"El espacio documental no es una carpeta: {workspace}")

    destination.mkdir(parents=True, exist_ok=True)
    for current_root, dir_names, file_names in os.walk(workspace, followlinks=False):
        current = Path(current_root)
        safe_dirs: list[str] = []
        for directory in dir_names:
            candidate = current / directory
            if candidate.is_symlink():
                warnings.append(f"Se omitió un enlace simbólico de carpeta: {candidate.name}")
            else:
                safe_dirs.append(directory)
        dir_names[:] = safe_dirs

        for filename in file_names:
            source = current / filename
            if source.is_symlink():
                warnings.append(f"Se omitió un enlace simbólico: {source.name}")
                continue
            if not source.is_file():
                continue
            relative = source.relative_to(workspace).as_posix()
            safe_relative = _safe_relative_path(relative)
            target = destination.joinpath(*safe_relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            entries.append({
                "path": f"workspace/{relative}",
                "size_bytes": target.stat().st_size,
                "sha256": _sha256_file(target),
            })
    entries.sort(key=lambda item: item["path"])
    return entries, warnings


def backup_data(
    *,
    home: str | Path | None = None,
    workspace: str | Path | None = None,
    backup_dir: str | Path | None = None,
    require_stopped: bool = True,
) -> Path | None:
    if require_stopped:
        _require_runtime_stopped()

    database_paths = resolve_database_paths(home)
    workspace_path = resolve_workspace_path(home, workspace)
    output_dir = resolve_backup_dir(home, backup_dir)
    try:
        output_dir.relative_to(workspace_path)
    except ValueError:
        pass
    else:
        raise BackupError("La carpeta de respaldos no puede estar dentro del espacio documental de NEXUS.")

    existing_databases = {key: path for key, path in database_paths.items() if path.is_file()}
    workspace_has_files = workspace_path.is_dir() and any(
        path.is_file() and not path.is_symlink()
        for path in workspace_path.rglob("*")
    )
    if not existing_databases and not workspace_has_files:
        return None

    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = _utc_stamp()
    temp_root = Path(tempfile.mkdtemp(prefix=f".nexus-backup-{stamp}-", dir=output_dir))
    temp_archive = output_dir / f".NEXUS_backup_{stamp}_{uuid.uuid4().hex[:8]}.tmp"
    final_archive = output_dir / f"NEXUS_backup_{stamp}.zip"
    if final_archive.exists():
        final_archive = output_dir / f"NEXUS_backup_{stamp}_{uuid.uuid4().hex[:8]}.zip"

    try:
        database_entries: list[dict[str, Any]] = []
        for key, source in existing_databases.items():
            relative = f"databases/{key}.sqlite3"
            target = temp_root / relative
            metadata = _sqlite_backup(source, target)
            database_entries.append({
                "key": key,
                "source_name": source.name,
                "path": relative,
                **metadata,
            })

        workspace_entries, warnings = _copy_workspace(
            workspace_path,
            temp_root / "workspace",
        )
        manifest = {
            "format": FORMAT_NAME,
            "format_version": FORMAT_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "application": "NEXUS V1",
            "databases": database_entries,
            "missing_databases": [key for key in DATABASES if key not in existing_databases],
            "workspace": {
                "included": workspace_path.is_dir(),
                "file_count": len(workspace_entries),
                "files": workspace_entries,
            },
            "warnings": warnings,
        }
        (temp_root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        with zipfile.ZipFile(temp_archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
            for file_path in sorted(path for path in temp_root.rglob("*") if path.is_file()):
                archive_name = file_path.relative_to(temp_root).as_posix()
                archive.write(file_path, archive_name)
        with temp_archive.open("rb+") as stream:
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_archive, final_archive)
        return final_archive
    except Exception:
        temp_archive.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


def _read_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    infos = archive.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise BackupFormatError("El respaldo contiene demasiados archivos.")
    total_size = sum(info.file_size for info in infos)
    if total_size > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
        raise BackupFormatError("El respaldo supera el límite de tamaño descomprimido permitido.")
    names = [info.filename for info in infos]
    if len(names) != len(set(names)):
        raise BackupFormatError("El respaldo contiene rutas duplicadas.")
    for name in names:
        if name.endswith("/"):
            continue
        _safe_relative_path(name)
    if "manifest.json" not in names:
        raise BackupFormatError("Falta manifest.json.")
    try:
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as exc:
        raise BackupFormatError("manifest.json no es válido.") from exc
    if manifest.get("format") != FORMAT_NAME or manifest.get("format_version") != FORMAT_VERSION:
        raise BackupFormatError("Formato o versión de respaldo no compatible.")
    if not isinstance(manifest.get("databases"), list) or not isinstance(manifest.get("workspace"), dict):
        raise BackupFormatError("El manifiesto no contiene bases y espacio documental válidos.")
    return manifest


def verify_backup(archive_path: str | Path) -> dict[str, Any]:
    archive_file = Path(archive_path).expanduser().resolve()
    if not archive_file.is_file():
        raise BackupFormatError(f"No existe el archivo de respaldo: {archive_file}")
    try:
        with zipfile.ZipFile(archive_file, "r") as archive:
            manifest = _read_manifest(archive)
            expected: dict[str, dict[str, Any]] = {}
            seen_database_keys: set[str] = set()
            for item in manifest["databases"]:
                key = item.get("key")
                if key not in DATABASES:
                    raise BackupFormatError(f"Clave de base desconocida: {key!r}")
                if key in seen_database_keys:
                    raise BackupFormatError(f"Clave de base duplicada: {key}")
                seen_database_keys.add(key)
                relative = str(_safe_relative_path(item.get("path", "")))
                if not relative.startswith("databases/"):
                    raise BackupFormatError(f"Ruta de base inválida: {relative}")
                if relative in expected:
                    raise BackupFormatError(f"Ruta duplicada en el manifiesto: {relative}")
                expected[relative] = item
            workspace = manifest["workspace"]
            for item in workspace.get("files", []):
                relative = str(_safe_relative_path(item.get("path", "")))
                if not relative.startswith("workspace/"):
                    raise BackupFormatError(f"Ruta documental inválida: {relative}")
                if relative in expected:
                    raise BackupFormatError(f"Ruta duplicada en el manifiesto: {relative}")
                expected[relative] = item

            actual_files = {name for name in archive.namelist() if not name.endswith("/") and name != "manifest.json"}
            if actual_files != set(expected):
                missing = sorted(set(expected) - actual_files)
                unexpected = sorted(actual_files - set(expected))
                raise BackupFormatError(f"Contenido del respaldo inconsistente. Faltan={missing}; inesperados={unexpected}")

            verified_databases = 0
            verified_workspace_files = 0
            with tempfile.TemporaryDirectory(prefix="nexus-backup-verify-") as temp:
                temp_root = Path(temp)
                for relative, item in expected.items():
                    target = temp_root.joinpath(*_safe_relative_path(relative).parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(relative, "r") as source, target.open("wb") as destination:
                        shutil.copyfileobj(source, destination, length=1024 * 1024)
                    if target.stat().st_size != int(item.get("size_bytes", -1)):
                        raise BackupFormatError(f"Tamaño incorrecto para {relative}.")
                    if _sha256_file(target) != item.get("sha256"):
                        raise BackupFormatError(f"SHA-256 incorrecto para {relative}.")
                    if relative.startswith("databases/"):
                        connection = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)
                        try:
                            check = [str(row[0]) for row in connection.execute("PRAGMA integrity_check").fetchall()]
                            if check != ["ok"]:
                                raise BackupFormatError(f"SQLite integrity_check falló en {relative}: {check[:8]}")
                        finally:
                            connection.close()
                        verified_databases += 1
                    else:
                        verified_workspace_files += 1
            if verified_databases == 0 and verified_workspace_files == 0:
                raise BackupFormatError("El respaldo no contiene datos recuperables.")
            return {
                "archive": str(archive_file),
                "created_at": manifest.get("created_at"),
                "databases": verified_databases,
                "workspace_files": verified_workspace_files,
                "missing_databases": manifest.get("missing_databases", []),
                "warnings": manifest.get("warnings", []),
            }
    except zipfile.BadZipFile as exc:
        raise BackupFormatError("El archivo no es un ZIP válido.") from exc


def _extract_member_to_path(archive: zipfile.ZipFile, member: str, target: Path) -> None:
    safe = _safe_relative_path(member)
    target.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(member, "r") as source, target.open("wb") as destination:
        shutil.copyfileobj(source, destination, length=1024 * 1024)
        destination.flush()
        os.fsync(destination.fileno())


def restore_preview(
    archive_path: str | Path,
    *,
    home: str | Path | None = None,
    preview_dir: str | Path | None = None,
) -> Path:
    archive_path = Path(archive_path).expanduser().resolve()
    verified = verify_backup(archive_path)
    base = Path(preview_dir).expanduser().resolve() if preview_dir else _resolve_home(home) / ".nexus" / "restore-preview"
    base.mkdir(parents=True, exist_ok=True)
    target = base / f"{Path(archive_path).stem}_{_utc_stamp()}"
    staging = base / f".{target.name}.{uuid.uuid4().hex}.tmp"
    staging.mkdir()
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            manifest = _read_manifest(archive)
            for item in manifest["databases"]:
                _extract_member_to_path(archive, item["path"], staging / item["path"])
            for item in manifest["workspace"].get("files", []):
                _extract_member_to_path(archive, item["path"], staging / item["path"])
            shutil.copy2(archive_path, staging / Path(archive_path).name)
            (staging / "RESTORE_PREVIEW.json").write_text(
                json.dumps(verified, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        os.replace(staging, target)
        return target
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _workspace_conflicts(archive: zipfile.ZipFile, manifest: dict[str, Any], workspace_target: Path) -> list[str]:
    conflicts: list[str] = []
    for item in manifest["workspace"].get("files", []):
        relative = _safe_relative_path(item["path"])
        parts = relative.parts[1:]
        target = workspace_target.joinpath(*parts)
        if target.exists() or target.is_symlink():
            if target.is_symlink() or not target.is_file() or _sha256_file(target) != item["sha256"]:
                conflicts.append(str(target))
    return conflicts


def _restore_database_from_archive(archive: zipfile.ZipFile, item: dict[str, Any], target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.restore.tmp")
    _extract_member_to_path(archive, item["path"], temporary)
    return temporary


def _rollback_databases(
    replaced: list[tuple[str, Path, bool]],
    safety_archive: Path | None,
    home: str | Path | None,
) -> None:
    safety_manifest: dict[str, Any] = {}
    safety_zip: zipfile.ZipFile | None = None
    if safety_archive is not None and safety_archive.is_file():
        safety_zip = zipfile.ZipFile(safety_archive, "r")
        safety_manifest = _read_manifest(safety_zip)
    try:
        old_items = {item["key"]: item for item in safety_manifest.get("databases", [])}
        for key, target, existed_before in reversed(replaced):
            if existed_before and key in old_items and safety_zip is not None:
                temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.rollback.tmp")
                _extract_member_to_path(safety_zip, old_items[key]["path"], temporary)
                os.replace(temporary, target)
            elif not existed_before:
                target.unlink(missing_ok=True)
    finally:
        if safety_zip is not None:
            safety_zip.close()


def restore_apply(
    archive_path: str | Path,
    *,
    home: str | Path | None = None,
    workspace: str | Path | None = None,
    backup_dir: str | Path | None = None,
) -> dict[str, Any]:
    archive_path = Path(archive_path).expanduser().resolve()
    _require_runtime_stopped()
    verified = verify_backup(archive_path)
    database_paths = resolve_database_paths(home)
    workspace_target = resolve_workspace_path(home, workspace)
    if len({str(path).casefold() for path in database_paths.values()}) != len(database_paths):
        raise BackupError("Dos o más bases NEXUS apuntan al mismo archivo de destino; revisá las variables NEXUS_*_DB_PATH.")

    with zipfile.ZipFile(archive_path, "r") as archive:
        manifest = _read_manifest(archive)
        conflicts = _workspace_conflicts(archive, manifest, workspace_target)
        if conflicts:
            preview = "\n".join(conflicts[:20])
            raise RestoreConflictError(
                "La restauración no se aplicó porque existen documentos con contenido diferente. "
                "No se sobrescribió ninguno. Resolvé estos conflictos antes de repetir:\n" + preview
            )

        safety_archive = backup_data(
            home=home,
            workspace=workspace,
            backup_dir=backup_dir,
            require_stopped=True,
        )
        staged_databases: list[tuple[str, Path, bool]] = []
        replaced: list[tuple[str, Path, bool]] = []
        created_workspace_files: list[Path] = []
        try:
            for item in manifest["databases"]:
                key = item["key"]
                target = database_paths[key]
                existed_before = target.is_file()
                temporary = _restore_database_from_archive(archive, item, target)
                staged_databases.append((key, temporary, existed_before))

            staged_workspace: list[tuple[Path, Path]] = []
            for item in manifest["workspace"].get("files", []):
                relative = _safe_relative_path(item["path"])
                relative_parts = relative.parts[1:]
                target = workspace_target.joinpath(*relative_parts)
                if target.exists():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.restore.tmp")
                _extract_member_to_path(archive, item["path"], temporary)
                staged_workspace.append((temporary, target))

            for key, temporary, existed_before in staged_databases:
                target = database_paths[key]
                os.replace(temporary, target)
                replaced.append((key, target, existed_before))

            for temporary, target in staged_workspace:
                os.replace(temporary, target)
                created_workspace_files.append(target)

            return {
                **verified,
                "restored_databases": len(replaced),
                "restored_workspace_files": len(created_workspace_files),
                "pre_restore_backup": str(safety_archive) if safety_archive else None,
                "workspace_policy": "merge_without_overwrite",
            }
        except Exception:
            for temporary in [item[1] for item in staged_databases]:
                temporary.unlink(missing_ok=True)
            for temporary, _ in locals().get("staged_workspace", []):
                temporary.unlink(missing_ok=True)
            for created in reversed(created_workspace_files):
                created.unlink(missing_ok=True)
            _rollback_databases(replaced, safety_archive, home)
            raise


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Respaldo y recuperación segura de datos de NEXUS V1.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup = subparsers.add_parser("backup", help="Crear respaldo consistente de SQLite y documentos.")
    backup.add_argument("--home")
    backup.add_argument("--workspace")
    backup.add_argument("--backup-dir")
    backup.add_argument("--json", action="store_true", help="Emitir resultado estructurado para automatización.")

    verify = subparsers.add_parser("verify", help="Verificar hashes e integridad SQLite de un respaldo.")
    verify.add_argument("archive")

    restore = subparsers.add_parser("restore", help="Preparar vista previa o aplicar una restauración.")
    restore.add_argument("archive")
    restore.add_argument("--apply", action="store_true", help="Aplicar la restauración tras crear respaldo preventivo.")
    restore.add_argument("--home")
    restore.add_argument("--workspace")
    restore.add_argument("--backup-dir")
    restore.add_argument("--preview-dir")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "backup":
            result = backup_data(home=args.home, workspace=args.workspace, backup_dir=args.backup_dir)
            if result is None:
                print("No hay bases SQLite ni documentos para respaldar.")
                return 1
            verification = verify_backup(result)
            if args.json:
                print(json.dumps({"archive": str(result), "verification": verification}, ensure_ascii=False))
            else:
                print(f"RESPALDO CREADO: {result}")
                print(json.dumps(verification, ensure_ascii=False, indent=2))
            return 0
        if args.command == "verify":
            print(json.dumps(verify_backup(args.archive), ensure_ascii=False, indent=2))
            return 0
        if args.command == "restore":
            if args.apply:
                result = restore_apply(
                    args.archive,
                    home=args.home,
                    workspace=args.workspace,
                    backup_dir=args.backup_dir,
                )
                print("RESTAURACIÓN APLICADA")
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                result = restore_preview(args.archive, home=args.home, preview_dir=args.preview_dir)
                print(f"VISTA PREVIA RESTAURADA EN: {result}")
            return 0
    except (BackupError, OSError, sqlite3.Error, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
