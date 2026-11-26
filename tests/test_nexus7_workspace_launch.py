from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_processes_and_rules_use_local_context_workspace_package():
    for relative in (
        "packages/processes/pyproject.toml",
        "packages/rules/pyproject.toml",
    ):
        manifest = (ROOT / relative).read_text(encoding="utf-8")
        assert '"context"' in manifest
        assert 'context = { workspace = true }' in manifest
        assert '"nexus-context"' not in manifest


def test_electron_installs_all_workspace_packages_before_runtime_start():
    source = (ROOT / "electron/main.js").read_text(encoding="utf-8")
    start = source.index("function spawnRuntime()")
    end = source.index("runtimeProcess = child;", start)
    command = source[start:end]
    assert '"--all-packages"' in command
    assert '"--locked"' in command
    assert '"--no-dev"' in command
    assert '"--project"' in command


def test_batch_launcher_installs_all_workspace_packages():
    source = (ROOT / "start-nexus.bat").read_text(encoding="utf-8")
    assert "uv run --locked --all-packages --no-dev python -u server.py" in source


def test_portable_build_refuses_an_outdated_uv_lockfile():
    source = (ROOT / "electron/build-portable.ps1").read_text(encoding="utf-8")
    assert "lock --check" in source
    assert "uv.lock no coincide con los manifiestos" in source


def test_runtime_build_identity_matches_electron_and_smoke_test():
    import re

    server_source = (ROOT / "server.py").read_text(encoding="utf-8")
    electron_source = (ROOT / "electron/main.js").read_text(encoding="utf-8")
    smoke_source = (ROOT / "tools/verify_runtime_smoke.py").read_text(encoding="utf-8")
    server_match = re.search(r'^RUNTIME_BUILD_ID = "([^"]+)"', server_source, re.MULTILINE)
    electron_match = re.search(r'^const RUNTIME_BUILD_ID = "([^"]+)"', electron_source, re.MULTILINE)
    assert server_match and electron_match
    assert server_match.group(1) == electron_match.group(1)
    assert server_match.group(1) in smoke_source


def test_workspace_dependency_audit_accepts_the_resolved_lockfile():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/check_workspace_dependencies.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WORKSPACE DEPENDENCY CHECK: OK (18 paquetes)" in result.stdout


def test_all_vite_dev_servers_bind_to_loopback():
    configs = (
        "apps/console/vite.config.ts",
        "dashboard/vite.config.js",
        "nexus-mobile/vite.config.js",
        "landing/vite-project/vite.config.js",
    )
    for relative in configs:
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "host: '127.0.0.1'" in source
        assert "host: true" not in source


def test_electron_shutdown_waits_for_process_exit_before_forced_fallback():
    source = (ROOT / "electron/main.js").read_text(encoding="utf-8")
    assert "async function terminateChildGracefully" in source
    assert '"/PID", String(child.pid), "/T"' in source
    assert '"/PID", String(child.pid), "/T", "/F"' in source
    assert "await stopOwnedProcesses()" in source
    assert "child.signalCode === null" in source


def test_portable_rebuild_requests_graceful_shutdown_before_force_kill():
    source = (ROOT / "electron/build-portable.ps1").read_text(encoding="utf-8")
    graceful = source.index("& taskkill.exe /PID $process.ProcessId /T 2>$null")
    force = source.index("& taskkill.exe /PID $process.ProcessId /T /F 2>$null")
    deletion = source.index("Remove-Item $distRoot -Recurse -Force")
    assert graceful < force < deletion
    assert "AddSeconds(12)" in source
    assert "No se eliminarán archivos en uso" in source


def test_persistent_runtime_databases_keep_the_existing_user_nexus_directory():
    bootstrap = (ROOT / "packages/bootstrap/src/bootstrap/bootstrap.py").read_text(encoding="utf-8")
    assistant_services = (ROOT / "packages/bootstrap/src/bootstrap/assistant_services.py").read_text(encoding="utf-8")

    expected_paths = (
        'Path.home() / ".nexus" / "assistant.db"',
        'Path.home() / ".nexus" / "executions.db"',
        'Path.home() / ".nexus" / "security.db"',
        'Path.home() / ".nexus" / "semantic_memory.db"',
    )
    for expected in expected_paths:
        assert expected in bootstrap
    assert 'Path.home() / ".nexus" / "reminders.db"' in assistant_services


def test_portable_rebuild_never_deletes_or_replaces_user_persistent_data():
    source = (ROOT / "electron/build-portable.ps1").read_text(encoding="utf-8")
    assert '$distRoot = Join-Path $rootDir "dist\\NEXUS-Portable"' in source
    assert 'Remove-Item $distRoot -Recurse -Force' in source
    assert 'Remove-Item (Join-Path $env:USERPROFILE ".nexus")' not in source
    assert 'Remove-Item "$env:USERPROFILE\\.nexus"' not in source


def test_runtime_shutdown_stops_services_before_closing_persistent_sqlite_stores():
    source = (ROOT / "server.py").read_text(encoding="utf-8")
    shutdown = source[source.index('    finally:\n        # El proceso Vosk'):source.index('\n\n\nif __name__ == "__main__":')]
    assert 'assistant_lifecycle.stop()' in shutdown
    assert 'close_semantic_memory()' in shutdown
    for store in (
        'engine.runtime.execution_store',
        'engine.episode_memory',
        'engine.context_store',
        'engine.task_store',
        'engine.process_store',
        'engine.rule_store',
        'assistant_services.reminder_store',
    ):
        assert store in shutdown
    assert 'if callable(close):' in shutdown



def test_runtime_does_not_close_sqlite_stores_while_service_thread_is_alive():
    source = (ROOT / "server.py").read_text(encoding="utf-8")
    shutdown_start = source.index("            assistant_thread.join(timeout=10)")
    shutdown_end = source.index("\n\n\nif __name__ == \"__main__\":", shutdown_start)
    shutdown = source[shutdown_start:shutdown_end]
    alive_guard = shutdown.index("if assistant_thread.is_alive():")
    close_semantic = shutdown.index("close_semantic_memory = getattr(")
    sqlite_close = shutdown.index("stores = [")
    assert alive_guard < close_semantic < sqlite_close
    assert "se omite el cierre de almacenes SQLite" in shutdown
    assert "else:" in shutdown[alive_guard:close_semantic]


def test_runtime_build_identity_matches_original_r3_manifest():
    import re

    expected = "nexus6-v1-20261113-secure-r3"
    for relative, pattern in (
        ("server.py", r'^RUNTIME_BUILD_ID = "([^"]+)"'),
        ("electron/main.js", r'^const RUNTIME_BUILD_ID = "([^"]+)"'),
    ):
        source = (ROOT / relative).read_text(encoding="utf-8")
        match = re.search(pattern, source, re.MULTILINE)
        assert match and match.group(1) == expected

    smoke = (ROOT / "tools/verify_runtime_smoke.py").read_text(encoding="utf-8")
    assert expected in smoke


def test_http_shutdown_waits_for_request_handlers_and_stops_sse_streams():
    source = (ROOT / "server.py").read_text(encoding="utf-8")
    assert "class NexusHTTPServer(ThreadingHTTPServer):" in source
    assert "daemon_threads = False" in source
    assert "block_on_close = True" in source
    assert "http_shutdown_event = threading.Event()" in source
    assert source.count("while not http_shutdown_event.is_set():") == 2
    assert source.count("self.close_connection = True") == 2
    shutdown_start = source.index("        http_shutdown_event.set()", source.index("    finally:", source.index("def main()")))
    server_close = source.index("        server.server_close()", shutdown_start)
    assistant_stop = source.index("assistant_lifecycle.stop()", server_close)
    assert shutdown_start < server_close < assistant_stop


def test_integrated_windows_validation_script_covers_eight_closure_stages_in_order():
    source = (ROOT / "VERIFICAR_NEXUS_INTEGRACION.ps1").read_text(encoding="utf-8")
    required = (
        'Write-Section "1/8 — Auditoría inicial de dependencias Python y npm"',
        'Write-Section "2/8 — Python 3.12 e instalación"',
        'Write-Section "3/8 — Lockfile y consistencia del workspace"',
        'Write-Section "4/8 — Suite Python completa"',
        'Write-Section "5/8 — React: instalación, auditoría, lint y build"',
        'Write-Section "6/8 — Electron: instalación, auditoría y sintaxis"',
        'Write-Section "7/8 — Smoke test real del runtime HTTP"',
        'Write-Section "8/8 — Construcción portable y SHA-256"',
    )
    positions = [source.index(item) for item in required]
    assert positions == sorted(positions)
    assert "uv sync --locked --all-packages" in source
    assert "npm audit" in source
    assert "--audit-level=moderate" in source
    assert "verify_runtime_smoke.py" in source


def test_portable_builder_validates_vite_artifacts_before_removing_previous_distribution():
    source = (ROOT / "electron/build-portable.ps1").read_text(encoding="utf-8")
    index_check = source.index('$builtIndex = Join-Path $consoleDir "dist\\index.html"')
    assets_check = source.index('$builtAssets = Join-Path $consoleDir "dist\\assets"')
    javascript_check = source.index("$builtJavaScript = @(")
    deletion = source.index("Remove-Item $distRoot -Recurse -Force")
    assert index_check < assets_check < javascript_check < deletion
    assert "Se conserva la distribución portable anterior" in source
    assert "El comando uv no apunta a un ejecutable válido" in source
