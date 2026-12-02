[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet("backup", "verify", "restore-preview", "restore-apply")]
    [string]$Action = "backup",

    [Parameter(Position = 1)]
    [string]$BackupFile
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$script = Join-Path $PSScriptRoot "nexus_data_manager.py"

Push-Location $root
try {
    switch ($Action) {
        "backup" {
            uv run --frozen python $script backup
            if ($LASTEXITCODE -ne 0) { throw "Falló el respaldo de NEXUS (código $LASTEXITCODE)." }
        }
        "verify" {
            if ([string]::IsNullOrWhiteSpace($BackupFile)) { throw "Indicá el archivo ZIP: .\tools\NEXUS_DATOS.ps1 verify <archivo.zip>" }
            uv run --frozen python $script verify $BackupFile
            if ($LASTEXITCODE -ne 0) { throw "Falló la verificación del respaldo (código $LASTEXITCODE)." }
        }
        "restore-preview" {
            if ([string]::IsNullOrWhiteSpace($BackupFile)) { throw "Indicá el archivo ZIP que querés inspeccionar." }
            uv run --frozen python $script restore $BackupFile
            if ($LASTEXITCODE -ne 0) { throw "Falló la preparación de la vista previa (código $LASTEXITCODE)." }
        }
        "restore-apply" {
            if ([string]::IsNullOrWhiteSpace($BackupFile)) { throw "Indicá el archivo ZIP que querés restaurar." }
            Write-Warning "La restauración reemplazará las bases SQLite incluidas. Se creará automáticamente un respaldo preventivo. Los documentos existentes nunca se sobrescriben."
            $confirmation = Read-Host "Escribí RESTAURAR para continuar"
            if ($confirmation -cne "RESTAURAR") { throw "Restauración cancelada por el usuario." }
            uv run --frozen python $script restore $BackupFile --apply
            if ($LASTEXITCODE -ne 0) { throw "Falló la restauración (código $LASTEXITCODE)." }
        }
    }
} finally {
    Pop-Location
}
