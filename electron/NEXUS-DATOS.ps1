[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet("backup", "verify", "restore-preview", "restore-apply")]
    [string]$Action = "backup",

    [Parameter(Position = 1)]
    [string]$BackupFile
)

$ErrorActionPreference = "Stop"
$portableRoot = (Resolve-Path (Join-Path $PSScriptRoot ".")).Path
$runtimeRoot = Join-Path $portableRoot "resources\nexus-runtime"
$uv = Join-Path $portableRoot "resources\uv\uv.exe"
$dataScript = Join-Path $runtimeRoot "tools\nexus_data_manager.py"

foreach ($required in @($runtimeRoot, $uv, $dataScript)) {
    if (-not (Test-Path $required)) { throw "Falta un componente para administrar los datos de NEXUS: $required" }
}

# Reutiliza el mismo entorno persistente que Electron crea para el runtime.
$dataRoot = Join-Path $env:APPDATA "nexus-desktop\runtime"
$env:UV_PROJECT_ENVIRONMENT = Join-Path $dataRoot "python-env"
$env:UV_CACHE_DIR = Join-Path $dataRoot "uv-cache"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$env:PYTHONUNBUFFERED = "1"

switch ($Action) {
    "backup" {
        & $uv run --locked --all-packages --no-dev --project $runtimeRoot python $dataScript backup
    }
    "verify" {
        if ([string]::IsNullOrWhiteSpace($BackupFile)) { throw "Indicá el archivo ZIP que querés verificar." }
        & $uv run --locked --all-packages --no-dev --project $runtimeRoot python $dataScript verify $BackupFile
    }
    "restore-preview" {
        if ([string]::IsNullOrWhiteSpace($BackupFile)) { throw "Indicá el archivo ZIP que querés inspeccionar." }
        & $uv run --locked --all-packages --no-dev --project $runtimeRoot python $dataScript restore $BackupFile
    }
    "restore-apply" {
        if ([string]::IsNullOrWhiteSpace($BackupFile)) { throw "Indicá el archivo ZIP que querés restaurar." }
        Write-Warning "La restauración reemplazará las bases SQLite incluidas. Se creará un respaldo preventivo. Los documentos existentes nunca se sobrescriben."
        $confirmation = Read-Host "Escribí RESTAURAR para continuar"
        if ($confirmation -cne "RESTAURAR") { throw "Restauración cancelada por el usuario." }
        & $uv run --locked --all-packages --no-dev --project $runtimeRoot python $dataScript restore $BackupFile --apply
    }
}
if ($LASTEXITCODE -ne 0) { throw "La operación de datos de NEXUS falló (código $LASTEXITCODE)." }
