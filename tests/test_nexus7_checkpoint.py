from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_checkpoint_contains_verifiable_git_bundle(tmp_path: Path) -> None:
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if status.returncode != 0:
        pytest.skip("No se pudo consultar el estado Git del repositorio.")
    if status.stdout.strip():
        pytest.skip("La creación de checkpoints verificables requiere un árbol Git limpio.")

    output_dir = tmp_path / "checkpoints"
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "create_nexus7_checkpoint.py"), "--output-dir", str(output_dir)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    zip_line = next(line for line in result.stdout.splitlines() if line.startswith("CHECKPOINT="))
    zip_path = Path(zip_line.split("=", 1)[1])
    assert zip_path.is_file()

    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        manifest_name = next(name for name in names if name.endswith("CHECKPOINT_MANIFEST.json"))
        manifest = json.loads(archive.read(manifest_name))
        bundle_record = manifest["git_bundle"]
        bundle_name = next(name for name in names if name.endswith("/" + bundle_record["path"]))
        bundle_bytes = archive.read(bundle_name)

    assert manifest["git_status_porcelain"] == ""
    assert manifest["git_commit"]
    assert hashlib.sha256(bundle_bytes).hexdigest() == bundle_record["sha256"]

    bundle_path = tmp_path / bundle_record["path"]
    bundle_path.write_bytes(bundle_bytes)
    verify = subprocess.run(
        ["git", "bundle", "verify", str(bundle_path)],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr

    clone_path = tmp_path / "restored-repository"
    clone = subprocess.run(
        ["git", "clone", str(bundle_path), str(clone_path)],
        text=True,
        capture_output=True,
    )
    assert clone.returncode == 0, clone.stdout + clone.stderr
    restored_head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=clone_path, text=True
    ).strip()
    assert restored_head == manifest["git_commit"]


def test_checkpoint_refuses_uncommitted_workspace_changes(tmp_path: Path) -> None:
    marker = ROOT / "NEXUS7_CHECKPOINT_DIRTY_TEST.tmp"
    marker.write_text("temporary", encoding="utf-8")
    try:
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "create_nexus7_checkpoint.py"), "--output-dir", str(tmp_path)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=30,
        )
        assert result.returncode != 0
        assert "cambios sin commit" in result.stderr
    finally:
        marker.unlink(missing_ok=True)
