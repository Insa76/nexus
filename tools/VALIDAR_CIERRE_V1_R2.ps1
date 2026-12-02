$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root

function Assert-LastExitCode([string]$step) {
    if ($LASTEXITCODE -ne 0) {
        throw "$step falló con código $LASTEXITCODE. No se continúa con una validación parcial."
    }
}

Write-Host "[1/8] Verificando lock de dependencias..." -ForegroundColor Cyan
uv lock --check
Assert-LastExitCode "uv lock --check"

Write-Host "[2/8] Creando y verificando un respaldo previo de datos..." -ForegroundColor Cyan
$backupOutput = @(& uv run --frozen python .\tools\nexus_data_manager.py backup --json 2>&1)
$backupExitCode = $LASTEXITCODE

if ($backupExitCode -ne 0) {
    $backupDetails = ($backupOutput | ForEach-Object { [string]$_ }) -join "`n"
    throw "Respaldo previo falló con código $backupExitCode.`nDetalle del administrador de datos:`n$backupDetails`nNo se continúa con una validación parcial."
}
$backupJsonLine = @($backupOutput | Where-Object { ([string]$_).TrimStart().StartsWith("{") } | Select-Object -Last 1)
if ($backupJsonLine.Count -eq 0) {
    throw "El administrador de datos no devolvió el resultado JSON esperado. Salida: $($backupOutput -join "`n")"
}
$backupResult = ([string]$backupJsonLine[0]) | ConvertFrom-Json
if ([int]$backupResult.verification.databases -ne 5) {
    throw "El respaldo debe incluir las cinco bases SQLite de V1. Incluidas: $($backupResult.verification.databases); faltantes: $($backupResult.verification.missing_databases -join ", ")"
}
$backupFile = [string]$backupResult.archive
if ([string]::IsNullOrWhiteSpace($backupFile) -or -not (Test-Path $backupFile -PathType Leaf)) {
    throw "No se encontró el respaldo generado: $backupFile"
}
Write-Host "Respaldo preventivo: $backupFile" -ForegroundColor Green

Write-Host "[3/8] Ejecutando la suite completa de pruebas..." -ForegroundColor Cyan
uv run --frozen pytest -q --ignore=backups --ignore=dist --ignore=build
Assert-LastExitCode "Suite completa de pruebas"

Write-Host "[4/8] Instalando dependencias de Console y Electron desde sus lockfiles..." -ForegroundColor Cyan
npm --prefix .\apps\console ci
Assert-LastExitCode "npm ci Console"
npm --prefix .\electron ci
Assert-LastExitCode "npm ci Electron"
node --check .\electron\main.js
Assert-LastExitCode "Sintaxis Electron main.js"
node --check .\electron\preload.js
Assert-LastExitCode "Sintaxis Electron preload.js"

Write-Host "[5/8] Validando inferencia real de Ollama..." -ForegroundColor Cyan
uv run --frozen --all-packages --no-dev python .\tools\nexus_ollama_check.py
Assert-LastExitCode "Inferencia Ollama"

Write-Host "[6/8] Validando motor de voz local, modelo Vosk y micrófono..." -ForegroundColor Cyan
uv run --frozen --all-packages --no-dev --with vosk==0.3.45 --with sounddevice==0.5.6 python .\tools\nexus_voice_check.py
$voiceExitCode = $LASTEXITCODE
if ($voiceExitCode -eq 1) {
    throw "Falló la validación de las dependencias o del modelo local de voz."
}
if ($voiceExitCode -eq 3) {
    Write-Warning "El modelo Vosk está listo, pero no se detectó un micrófono compatible. La entrada por texto permanece disponible."
}

Write-Host "[7/8] Construyendo la distribución portable..." -ForegroundColor Cyan
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\electron\build-portable.ps1
Assert-LastExitCode "Construcción portable"

Write-Host "[8/8] Verificando manifiesto y arranque real de Electron + runtime..." -ForegroundColor Cyan
$portableRoot = Join-Path $root "dist\NEXUS-Portable"
$manifestPath = Join-Path $portableRoot "NEXUS_BUILD_MANIFEST.json"
$portableExe = Join-Path $portableRoot "NEXUS.exe"
if (-not (Test-Path $manifestPath -PathType Leaf) -or -not (Test-Path $portableExe -PathType Leaf)) {
    throw "La distribución portable no contiene NEXUS.exe o su manifiesto."
}
$manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json
if ($manifest.format -ne "nexus-v1-portable" -or $manifest.runtime_build -ne "nexus6-v1-20261113-secure-r3") {
    throw "El manifiesto portable no corresponde al build esperado."
}
foreach ($entry in $manifest.files) {
    $filePath = Join-Path $portableRoot ([string]$entry.path).Replace('/', '\')
    if (-not (Test-Path $filePath -PathType Leaf)) {
        throw "Falta un archivo del manifiesto portable: $($entry.path)"
    }
    $actual = Get-FileHash $filePath -Algorithm SHA256
    if ($actual.Hash.ToLowerInvariant() -ne [string]$entry.sha256 -or (Get-Item $filePath).Length -ne [long]$entry.size_bytes) {
        throw "No coincide el tamaño o SHA-256 del archivo portable: $($entry.path)"
    }
}

# La prueba de arranque requiere el puerto libre; el respaldo del paso 2 ya
# garantizó que el runtime no estaba activo antes de iniciar esta validación.
$portProbe = $null
try {
    $portProbe = [System.Net.Sockets.TcpClient]::new()
    $connect = $portProbe.BeginConnect("127.0.0.1", 8765, $null, $null)
    if ($connect.AsyncWaitHandle.WaitOne(300) -and $portProbe.Connected) {
        throw "El puerto 8765 está ocupado. Cerrá cualquier instancia de NEXUS antes de la prueba portable."
    }
} finally {
    if ($portProbe) { $portProbe.Dispose() }
}

$smoke = Start-Process -FilePath $portableExe -ArgumentList "--smoke-test" -WindowStyle Hidden -PassThru
if (-not $smoke.WaitForExit(600000)) {
    $tokenPath = Join-Path $env:APPDATA "nexus-desktop\api-token"
    if (Test-Path $tokenPath) {
        try {
            $token = (Get-Content $tokenPath -Raw).Trim()
            Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/shutdown" -Method POST -Headers @{ Authorization = "Bearer $token" } -TimeoutSec 5 | Out-Null
        } catch { }
    }
    Start-Sleep -Seconds 3
    & taskkill.exe /PID $smoke.Id /T /F 2>$null | Out-Null
    throw "El smoke test de Electron/runtime superó los 10 minutos y fue detenido."
}
if ($smoke.ExitCode -ne 0) {
    throw "El smoke test de Electron/runtime terminó con código $($smoke.ExitCode). Revisá %APPDATA%\nexus-desktop\logs\nexus-desktop.log."
}

Start-Sleep -Milliseconds 500
$shutdownProbe = [System.Net.Sockets.TcpClient]::new()
try {
    $shutdownAttempt = $shutdownProbe.BeginConnect("127.0.0.1", 8765, $null, $null)
    $runtimeStillOpen = $shutdownAttempt.AsyncWaitHandle.WaitOne(300) -and $shutdownProbe.Connected
} finally {
    $shutdownProbe.Dispose()
}
if ($runtimeStillOpen) {
    $tokenPath = Join-Path $env:APPDATA "nexus-desktop\api-token"
    if (Test-Path $tokenPath) {
        try {
            $token = (Get-Content $tokenPath -Raw).Trim()
            Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/shutdown" -Method POST -Headers @{ Authorization = "Bearer $token" } -TimeoutSec 5 | Out-Null
        } catch { }
    }
    Start-Sleep -Seconds 3
    $finalProbe = [System.Net.Sockets.TcpClient]::new()
    try {
        $finalAttempt = $finalProbe.BeginConnect("127.0.0.1", 8765, $null, $null)
        if ($finalAttempt.AsyncWaitHandle.WaitOne(300) -and $finalProbe.Connected) {
            throw "El smoke test terminó, pero el runtime dejó el puerto 8765 abierto. No se considera un cierre limpio."
        }
    } finally {
        $finalProbe.Dispose()
    }
}

Write-Host ""
Write-Host "CIERRE V1 R2 — VALIDACIÓN COMPLETADA" -ForegroundColor Green
Write-Host "Suite completa: aprobada"
Write-Host "Respaldo preventivo: $backupFile"
Write-Host "Ollama: inferencia real de intención y conversación aprobada"
Write-Host "Voz local: dependencias y modelo Vosk verificados"
Write-Host "Portable: manifiesto SHA-256 verificado"
Write-Host "Electron + runtime: smoke test real aprobado"
Write-Host "El respaldo preventivo se creó antes del smoke test; la inicialización normal del runtime queda cubierta por ese respaldo."
