#!/usr/bin/env python3
"""Create a portable NEXUS7 checkpoint with a SHA-256 manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "dist", "build", "coverage", "htmlcov",
}
EXCLUDED_NAMES = {".env", "backend/yolov8n.pt"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".sqlite3"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_value(root: Path, *args: str) -> str | None:
    try:
        return subprocess.check_output(
            ["git", *args], cwd=root, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def included_files(root: Path, output_dir: Path) -> list[Path]:
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in EXCLUDED_DIRS for part in rel.parts):
            continue
        rel_posix = rel.as_posix()
        if rel_posix in EXCLUDED_NAMES or path.name.startswith(".env."):
            if path.name != ".env.example":
                continue
        if path.suffix.lower() in EXCLUDED_SUFFIXES:
            continue
        try:
            path.resolve().relative_to(output_dir.resolve())
            continue
        except ValueError:
            pass
        files.append(path)
    return sorted(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output_dir = (args.output_dir or root.parent / "NEXUS7_CHECKPOINTS").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    name = f"NEXUS7_CHECKPOINT_{stamp}"
    stage = output_dir / name
    stage.mkdir(parents=True, exist_ok=False)

    # A checkpoint must represent one committed, reproducible source state.
    git_status = git_value(root, "status", "--porcelain", "--untracked-files=all")
    git_head = git_value(root, "rev-parse", "HEAD")
    if git_head is None:
        stage.rmdir()
        raise SystemExit("ERROR: el workspace no tiene un HEAD Git válido.")
    if git_status:
        stage.rmdir()
        raise SystemExit(
            "ERROR: hay cambios sin commit. Registrá los cambios en Git antes de crear el checkpoint."
        )

    files = included_files(root, output_dir)
    project_root_name = root.name
    records = []
    bundle_path = stage / "NEXUS7_GIT_HISTORY.bundle"
    bundle_name = "NEXUS7_GIT_HISTORY.bundle"

    zip_path = output_dir / f"{name}.zip"
    try:
        bundle_result = subprocess.run(
            ["git", "bundle", "create", str(bundle_path), "--all"],
            cwd=root,
            text=True,
            capture_output=True,
        )
        if bundle_result.returncode != 0:
            raise RuntimeError(
                "No se pudo crear el Git Bundle: "
                + (bundle_result.stderr.strip() or bundle_result.stdout.strip())
            )
        subprocess.run(
            ["git", "bundle", "verify", str(bundle_path)],
            cwd=root,
            check=True,
            text=True,
            capture_output=True,
        )
        bundle_record = {
            "path": bundle_name,
            "size": bundle_path.stat().st_size,
            "sha256": sha256(bundle_path),
        }

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for source in files:
                rel = source.relative_to(root)
                arcname = Path(name) / project_root_name / rel
                archive.write(source, arcname.as_posix())
                records.append({"path": rel.as_posix(), "size": source.stat().st_size, "sha256": sha256(source)})

            archive.write(bundle_path, f"{name}/{project_root_name}/{bundle_name}")
            manifest = {
                "checkpoint": name,
                "created_at": datetime.now().astimezone().isoformat(),
                "project_root": project_root_name,
                "git_commit": git_value(root, "rev-parse", "HEAD"),
                "git_branch": git_value(root, "branch", "--show-current"),
                "git_status_porcelain": git_status,
                "git_bundle": bundle_record,
                "file_count": len(records),
                "files": records,
            }
            archive.writestr(
                f"{name}/CHECKPOINT_MANIFEST.json",
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            )

        digest = sha256(zip_path)
        checksum_path = output_dir / f"{name}.sha256"
        checksum_path.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")
        print(f"CHECKPOINT={zip_path}")
        print(f"FILES={len(records)}")
        print(f"SIZE={zip_path.stat().st_size}")
        print(f"SHA256={digest}")
        print(f"CHECKSUM={checksum_path}")
        return 0
    except Exception:
        zip_path.unlink(missing_ok=True)
        raise
    finally:
        bundle_path.unlink(missing_ok=True)
        try:
            stage.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
