$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root

function Assert-LastExitCode([string]$step) {
    if ($LASTEXITCODE -ne 0) {
        throw "$step falló con código $LASTEXITCODE. No se continúa con una validación parcial."
    }
}

Write-Host "[1/5] Verificando lock de dependencias..."
uv lock --check
Assert-LastExitCode "uv lock --check"

Write-Host "[2/5] Ejecutando la suite completa de pruebas..."
uv run --frozen pytest -q --ignore=backups --ignore=dist --ignore=build
Assert-LastExitCode "pytest"

Write-Host "[3/5] Compilando la consola..."
Push-Location (Join-Path $root "apps/console")
try {
    npm run build
    Assert-LastExitCode "npm run build"
} finally {
    Pop-Location
}

$indexPath = Join-Path $root "apps/console/dist/index.html"
if (-not (Test-Path $indexPath)) {
    throw "La compilación no generó apps/console/dist/index.html."
}

Write-Host "[4/5] Verificando identidad de runtime y shell Electron..."
$serverSource = Get-Content (Join-Path $root "server.py") -Raw
$electronSource = Get-Content (Join-Path $root "electron/main.js") -Raw
$serverMatch = [regex]::Match($serverSource, '(?m)^RUNTIME_BUILD_ID = "([^"]+)"')
$electronMatch = [regex]::Match($electronSource, '(?m)^const RUNTIME_BUILD_ID = "([^"]+)"')
if (-not $serverMatch.Success -or -not $electronMatch.Success -or $serverMatch.Groups[1].Value -ne $electronMatch.Groups[1].Value) {
    throw "La identidad de runtime no coincide entre server.py y electron/main.js."
}

Write-Host "[5/5] Verificando runtime reiniciado y API autenticada de solo lectura..."
$origin = "http://127.0.0.1:8765"
$session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$headers = @{ Origin = $origin; Accept = "application/json" }

$null = Invoke-RestMethod -Uri "$origin/api/browser/session" -Method POST -Headers $headers -WebSession $session -TimeoutSec 10
$status = Invoke-RestMethod -Uri "$origin/api/status" -Method GET -Headers $headers -WebSession $session -TimeoutSec 10
if ($status.status -ne "online") {
    throw "El runtime no informa estado online."
}

$requiredFeatures = @(
    "assistant_context_onboarding",
    "contextual_resource_creation",
    "reminder_scope_api"
)
foreach ($feature in $requiredFeatures) {
    if ($status.runtime_features -notcontains $feature) {
        throw "El runtime activo no contiene '$feature'. Reiniciá NEXUS y repetí esta validación completa."
    }
}

$expectedRoot = $root.TrimEnd('\')
$actualRoot = ([string]$status.runtime_root).TrimEnd('\')
if ($actualRoot -ine $expectedRoot) {
    throw "NEXUS está ejecutándose desde '$actualRoot', no desde '$expectedRoot'."
}

$context = Invoke-RestMethod -Uri "$origin/api/context/active" -Method GET -Headers $headers -WebSession $session -TimeoutSec 10
$processes = Invoke-RestMethod -Uri "$origin/api/processes" -Method GET -Headers $headers -WebSession $session -TimeoutSec 10
$reminders = Invoke-RestMethod -Uri "$origin/api/reminders" -Method GET -Headers $headers -WebSession $session -TimeoutSec 10
if ($context.success -ne $true -or $processes.success -ne $true -or $reminders.success -ne $true) {
    throw "Una o más consultas de solo lectura no devolvieron success=true."
}
if ($null -eq $processes.items -or $null -eq $reminders.items) {
    throw "La API no devolvió las colecciones esperadas de Processes y Reminders."
}

Write-Host ""
Write-Host "VALIDACIÓN INTEGRAL COMPLETADA" -ForegroundColor Green
Write-Host "Build: $($status.runtime_build)"
Write-Host "Contexto activo: usuario=$($context.user_id), organización=$($context.organization_id), proyecto=$($context.active_project_id)"
Write-Host "Procesos visibles: $($processes.count)"
Write-Host "Recordatorios visibles: $($reminders.count) / total almacenado: $($reminders.total)"
Write-Host "No se modificaron datos durante las comprobaciones de API."
