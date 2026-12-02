from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from tools import nexus_data_manager as manager


def _configure_home(monkeypatch: pytest.MonkeyPatch, home: Path) -> tuple[dict[str, Path], Path]:
    for environment_name, _ in manager.DATABASES.values():
        monkeypatch.delenv(environment_name, raising=False)
    monkeypatch.delenv("NEXUS_WORKSPACE_DIR", raising=False)
    paths = manager.resolve_database_paths(home)
    workspace = manager.resolve_workspace_path(home)
    return paths, workspace


def _create_database(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE IF NOT EXISTS sample (value TEXT NOT NULL)")
        connection.execute("DELETE FROM sample")
        connection.execute("INSERT INTO sample(value) VALUES (?)", (value,))
        connection.commit()
    finally:
        connection.close()


def _read_database(path: Path) -> str:
    with sqlite3.connect(path) as connection:
        return str(connection.execute("SELECT value FROM sample").fetchone()[0])


def test_backup_captures_all_five_sqlite_databases_and_document_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    paths, workspace = _configure_home(monkeypatch, tmp_path)
    for key, path in paths.items():
        _create_database(path, f"before-{key}")
    workspace.mkdir(parents=True)
    (workspace / "project.md").write_text("NEXUS document", encoding="utf-8")
    nested = workspace / "reports"
    nested.mkdir()
    (nested / "report.txt").write_text("report body", encoding="utf-8")

    archive = manager.backup_data(home=tmp_path)

    assert archive is not None and archive.is_file()
    result = manager.verify_backup(archive)
    assert result["databases"] == 5
    assert result["workspace_files"] == 2
    assert set(paths) == {item["key"] for item in json.loads(zipfile.ZipFile(archive).read("manifest.json"))["databases"]}


def test_backup_reads_committed_wal_content_without_copying_live_wal_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    paths, _ = _configure_home(monkeypatch, tmp_path)
    path = paths["assistant"]
    path.parent.mkdir(parents=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE records (value TEXT NOT NULL)")
    connection.execute("INSERT INTO records(value) VALUES ('committed-in-wal')")
    connection.commit()

    archive = manager.backup_data(home=tmp_path)
    assert archive is not None
    result = manager.verify_backup(archive)
    assert result["databases"] == 1
    with zipfile.ZipFile(archive) as zipped:
        payload = tmp_path / "snapshot.sqlite3"
        payload.write_bytes(zipped.read("databases/assistant.sqlite3"))
    assert sqlite3.connect(payload).execute("SELECT value FROM records").fetchone()[0] == "committed-in-wal"
    connection.close()


def test_verify_rejects_modified_database_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    paths, _ = _configure_home(monkeypatch, tmp_path)
    _create_database(paths["assistant"], "original")
    archive = manager.backup_data(home=tmp_path)
    assert archive is not None

    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(archive) as source, zipfile.ZipFile(tampered, "w") as target:
        for name in source.namelist():
            payload = source.read(name)
            if name == "databases/assistant.sqlite3":
                payload += b"tamper"
            target.writestr(name, payload)

    with pytest.raises(manager.BackupFormatError, match="Tamaño incorrecto|SHA-256 incorrecto"):
        manager.verify_backup(tampered)


def test_verify_rejects_zip_slip_paths(tmp_path: Path) -> None:
    malicious = tmp_path / "malicious.zip"
    manifest = {
        "format": manager.FORMAT_NAME,
        "format_version": manager.FORMAT_VERSION,
        "databases": [],
        "workspace": {"files": []},
    }
    with zipfile.ZipFile(malicious, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("../outside.txt", "unsafe")

    with pytest.raises(manager.BackupFormatError, match="Ruta insegura"):
        manager.verify_backup(malicious)


def test_restore_preview_never_changes_live_databases_or_documents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    paths, workspace = _configure_home(monkeypatch, tmp_path)
    _create_database(paths["assistant"], "snapshot")
    workspace.mkdir(parents=True)
    (workspace / "note.md").write_text("snapshot document", encoding="utf-8")
    archive = manager.backup_data(home=tmp_path)
    assert archive is not None

    _create_database(paths["assistant"], "live-after-snapshot")
    (workspace / "note.md").write_text("live document", encoding="utf-8")

    preview = manager.restore_preview(archive, home=tmp_path)

    assert (preview / "databases" / "assistant.sqlite3").is_file()
    assert (preview / "workspace" / "note.md").read_text(encoding="utf-8") == "snapshot document"
    assert _read_database(paths["assistant"]) == "live-after-snapshot"
    assert (workspace / "note.md").read_text(encoding="utf-8") == "live document"


def test_restore_apply_restores_databases_merges_documents_and_creates_safety_backup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    paths, workspace = _configure_home(monkeypatch, tmp_path)
    for key, path in paths.items():
        _create_database(path, f"snapshot-{key}")
    workspace.mkdir(parents=True)
    (workspace / "snapshot.md").write_text("from snapshot", encoding="utf-8")
    archive = manager.backup_data(home=tmp_path)
    assert archive is not None

    for key, path in paths.items():
        _create_database(path, f"live-{key}")
    (workspace / "snapshot.md").unlink()
    (workspace / "created-after-backup.md").write_text("keep me", encoding="utf-8")

    result = manager.restore_apply(archive, home=tmp_path)

    assert result["restored_databases"] == 5
    assert result["restored_workspace_files"] == 1
    assert result["pre_restore_backup"] is not None
    assert manager.verify_backup(result["pre_restore_backup"])["databases"] == 5
    for key, path in paths.items():
        assert _read_database(path) == f"snapshot-{key}"
    assert (workspace / "snapshot.md").read_text(encoding="utf-8") == "from snapshot"
    assert (workspace / "created-after-backup.md").read_text(encoding="utf-8") == "keep me"


def test_restore_refuses_to_overwrite_conflicting_user_document_before_touching_databases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    paths, workspace = _configure_home(monkeypatch, tmp_path)
    _create_database(paths["assistant"], "snapshot")
    workspace.mkdir(parents=True)
    (workspace / "important.md").write_text("snapshot content", encoding="utf-8")
    archive = manager.backup_data(home=tmp_path)
    assert archive is not None

    _create_database(paths["assistant"], "live")
    (workspace / "important.md").write_text("newer user content", encoding="utf-8")

    with pytest.raises(manager.RestoreConflictError, match="No se sobrescribió"):
        manager.restore_apply(archive, home=tmp_path)

    assert _read_database(paths["assistant"]) == "live"
    assert (workspace / "important.md").read_text(encoding="utf-8") == "newer user content"


def test_backup_and_restore_apply_refuse_to_run_while_runtime_is_active(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths, _ = _configure_home(monkeypatch, tmp_path)
    _create_database(paths["assistant"], "value")
    monkeypatch.setattr(manager, "is_runtime_running", lambda: True)

    with pytest.raises(manager.RuntimeActiveError, match="Cerrá NEXUS"):
        manager.backup_data(home=tmp_path)


def test_backup_does_not_create_an_empty_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    _configure_home(monkeypatch, tmp_path)
    assert manager.backup_data(home=tmp_path) is None


def test_restore_apply_rolls_back_already_replaced_databases_on_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manager, "is_runtime_running", lambda: False)
    paths, _ = _configure_home(monkeypatch, tmp_path)
    for key, path in paths.items():
        _create_database(path, f"before-{key}")
    archive = manager.backup_data(home=tmp_path)
    assert archive is not None
    for key, path in paths.items():
        _create_database(path, f"current-{key}")

    real_replace = manager.os.replace
    failed = False

    def fail_second_database_once(source, destination):
        nonlocal failed
        if Path(destination) == paths["executions"] and not failed:
            failed = True
            raise OSError("simulated replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr(manager.os, "replace", fail_second_database_once)

    with pytest.raises(OSError, match="simulated replace failure"):
        manager.restore_apply(archive, home=tmp_path)

    assert failed is True
    for key, path in paths.items():
        assert _read_database(path) == f"current-{key}"


def test_backup_cli_can_emit_structured_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    archive = tmp_path / "backup.zip"
    archive.write_bytes(b"placeholder")
    monkeypatch.setattr(manager, "backup_data", lambda **kwargs: archive)
    monkeypatch.setattr(manager, "verify_backup", lambda path: {"databases": 5, "workspace_files": 2})

    assert manager.main(["backup", "--json"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["archive"] == str(archive)
    assert output["verification"]["databases"] == 5


def test_manifest_rejects_duplicate_database_keys(tmp_path: Path) -> None:
    archive_path = tmp_path / "duplicate.zip"
    manifest = {
        "format": manager.FORMAT_NAME,
        "format_version": manager.FORMAT_VERSION,
        "databases": [
            {"key": "assistant", "path": "databases/assistant.sqlite3", "size_bytes": 0, "sha256": ""},
            {"key": "assistant", "path": "databases/assistant-copy.sqlite3", "size_bytes": 0, "sha256": ""},
        ],
        "workspace": {"files": []},
    }
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("databases/assistant.sqlite3", b"")
        archive.writestr("databases/assistant-copy.sqlite3", b"")

    with pytest.raises(manager.BackupFormatError, match="duplicada"):
        manager.verify_backup(archive_path)
