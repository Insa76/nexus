from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def main() -> int:
    root_manifest = read_toml(ROOT / "pyproject.toml")
    member_paths = root_manifest.get("tool", {}).get("uv", {}).get("workspace", {}).get("members", [])
    workspace: dict[str, Path] = {}
    manifests: dict[str, dict] = {}

    for relative in member_paths:
        manifest_path = ROOT / relative / "pyproject.toml"
        manifest = read_toml(manifest_path)
        project = manifest.get("project", {})
        name = project.get("name")
        if not name:
            print(f"ERROR: falta project.name en {manifest_path}")
            return 1
        if name in workspace:
            print(f"ERROR: nombre de paquete duplicado en workspace: {name}")
            return 1
        workspace[name] = manifest_path.parent
        manifests[name] = manifest

    errors: list[str] = []
    for package_name, manifest in manifests.items():
        project = manifest.get("project", {})
        dependencies = project.get("dependencies", [])
        sources = manifest.get("tool", {}).get("uv", {}).get("sources", {})
        for requirement in dependencies:
            dependency_name = requirement.split(";", 1)[0].split("[", 1)[0]
            dependency_name = dependency_name.split(">", 1)[0].split("<", 1)[0]
            dependency_name = dependency_name.split("=", 1)[0].split("!", 1)[0]
            dependency_name = dependency_name.strip().replace("_", "-").lower()
            normalized_workspace = {name.replace("_", "-").lower(): name for name in workspace}
            local_name = normalized_workspace.get(dependency_name)
            if local_name and sources.get(local_name, {}).get("workspace") is not True:
                errors.append(
                    f"{package_name}: dependencia interna '{local_name}' no está marcada como workspace = true"
                )

    lock_path = ROOT / "uv.lock"
    lock = read_toml(lock_path)
    lock_packages = lock.get("package", [])
    locked_by_name = {item.get("name"): item for item in lock_packages}

    for name, package_dir in workspace.items():
        locked = locked_by_name.get(name)
        expected_source = package_dir.relative_to(ROOT).as_posix()
        actual_source = locked.get("source", {}).get("editable") if locked else None
        if actual_source != expected_source:
            errors.append(
                f"uv.lock: paquete '{name}' debería apuntar a {expected_source!r}, encontrado {actual_source!r}"
            )

    for stale_name in ("nexus-context",):
        if stale_name in locked_by_name:
            errors.append(
                f"uv.lock: persiste la dependencia externa obsoleta '{stale_name}'"
            )

    for package_name in ("nexus-processes", "nexus-rules"):
        locked = locked_by_name.get(package_name)
        locked_dependencies = {
            dependency.get("name")
            for dependency in (locked or {}).get("dependencies", [])
        }
        if locked and "context" not in locked_dependencies:
            errors.append(
                f"uv.lock: '{package_name}' no registra la dependencia local 'context'"
            )
        if "nexus-context" in locked_dependencies:
            errors.append(
                f"uv.lock: '{package_name}' todavía depende de 'nexus-context'"
            )

    if errors:
        print("WORKSPACE DEPENDENCY CHECK: FAILED")
        for error in errors:
            print(f" - {error}")
        return 1

    print(f"WORKSPACE DEPENDENCY CHECK: OK ({len(workspace)} paquetes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
