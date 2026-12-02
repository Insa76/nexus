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
    replacement = source.index("Move-Item $distRoot $previousRoot")
    assert graceful < force < replacement
    assert source.index("Move-Item $stagingRoot $distRoot") > replacement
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
    assert '$distRoot = Join-Path $distParent "NEXUS-Portable"' in source
    assert "Move-Item $distRoot $previousRoot" in source
    assert "Move-Item $stagingRoot $distRoot" in source
    assert 'Remove-Item $distRoot -Recurse -Force' not in source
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
    staging = source.index("New-Item -ItemType Directory -Path $stagingRoot, $appDir, $runtimeDir, $consoleOut, $uvOut")
    assert index_check < assets_check < javascript_check < staging
    assert "Move-Item $stagingRoot $distRoot" in source
    assert "Move-Item $previousRoot $distRoot" in source
    assert "Se conserva la distribución portable anterior" in source
    assert "El comando uv no apunta a un ejecutable válido" in source


def test_portable_includes_the_data_backup_tool_and_portable_wrapper():
    source = (ROOT / "electron/build-portable.ps1").read_text(encoding="utf-8")
    wrapper = (ROOT / "electron/NEXUS-DATOS.ps1").read_text(encoding="utf-8")
    assert 'tools\\nexus_data_manager.py' in source
    assert 'NEXUS-DATOS.ps1' in source
    assert 'NEXUS_BUILD_MANIFEST.json' in source
    assert 'restore-apply' in wrapper
    assert 'UV_PROJECT_ENVIRONMENT' in wrapper


def test_electron_voice_bridge_registers_and_validates_start_stop_ipc():
    source = (ROOT / "electron/main.js").read_text(encoding="utf-8")
    preload = (ROOT / "electron/preload.js").read_text(encoding="utf-8")
    assert 'ipcMain.handle("nexus-assistant:voice-start"' in source
    assert 'ipcMain.handle("nexus-assistant:voice-stop"' in source
    assert 'event.sender !== win.webContents' in source
    assert '"electron", "voice_listener.py"' in source
    assert '"vosk==0.3.45"' in source
    assert '"sounddevice==0.5.6"' in source
    assert '"nexus-assistant:voice-start"' in preload
    assert '"nexus-assistant:voice-stop"' in preload
    assert '"nexus-assistant:voice-event"' in preload


def test_electron_stops_voice_before_runtime_and_sqlite_shutdown():
    source = (ROOT / "electron/main.js").read_text(encoding="utf-8")
    shutdown = source[source.index("async function gracefulQuit()") : source.index("async function terminateChildGracefully")]
    assert shutdown.index("await stopVoiceProcess()") < shutdown.index("/api/shutdown")
    assert shutdown.index("await stopVoiceProcess()") < shutdown.index("await stopOwnedProcesses()")


def test_electron_portable_smoke_mode_starts_and_stops_its_owned_runtime():
    source = (ROOT / "electron/main.js").read_text(encoding="utf-8")
    assert 'process.argv.includes("--smoke-test")' in source
    assert "runtimeStartedByThisInstance" in source
    smoke_start = source.index("if (SMOKE_TEST_MODE) {")
    smoke_end = source.index("\n      createWindow();", smoke_start)
    smoke = source[smoke_start:smoke_end]
    assert "/api/shutdown" in smoke
    assert "await stopOwnedProcesses()" in smoke
    assert "assistantMounted" in smoke
    assert "voiceBridge" in smoke
    assert "waitForWindowLoad" in smoke
    assert "app.exit(0)" in smoke


def test_ollama_closure_check_exercises_intent_and_conversation_providers():
    source = (ROOT / "tools/nexus_ollama_check.py").read_text(encoding="utf-8")
    assert "OllamaIntentProvider" in source
    assert "ConversationProvider" in source
    assert '/api/tags' in source
    assert '"Abrí Spotify"' in source
    assert "conversation_provider.respond" in source


def test_final_r2_validator_covers_backup_ollama_voice_and_portable_smoke():
    source = (ROOT / "tools/VALIDAR_CIERRE_V1_R2.ps1").read_text(encoding="utf-8")
    assert "nexus_data_manager.py backup --json" in source
    assert "verification.databases -ne 5" in source
    assert "pytest -q --ignore=backups --ignore=dist --ignore=build" in source
    assert "nexus_ollama_check.py" in source
    assert "nexus_voice_check.py" in source
    assert "build-portable.ps1" in source
    assert '"--smoke-test"' in source
    assert "NEXUS_BUILD_MANIFEST.json" in source
    assert "8765 abierto" in source
