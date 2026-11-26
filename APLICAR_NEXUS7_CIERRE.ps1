# NEXUS7 — Intervención consolidada de dependencias y verificador
# Ejecutar desde la raíz del repositorio NEXUS:
# powershell -NoProfile -ExecutionPolicy Bypass -File .\APLICAR_NEXUS7_CIERRE.ps1

$ErrorActionPreference = "Continue"

$root = (Get-Location).Path
$consoleDir = Join-Path $root "apps\console"
$electronDir = Join-Path $root "electron"
$verifier = Join-Path $root "VERIFICAR_NEXUS_INTEGRACION.ps1"
$desktop = [Environment]::GetFolderPath("Desktop")
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backup = Join-Path $desktop "NEXUS7_BACKUP_DEPENDENCIAS_$stamp"

$required = @(
    (Join-Path $consoleDir "package.json"),
    (Join-Path $consoleDir "package-lock.json"),
    (Join-Path $electronDir "package.json"),
    (Join-Path $electronDir "package-lock.json"),
    $verifier
)

foreach ($file in $required) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Falta un archivo requerido: $file"
    }
}

$npmCommand = Get-Command "npm.cmd" -ErrorAction Stop
$npm = $npmCommand.Source
if (-not $npm) { $npm = $npmCommand.Path }
if (-not $npm) { throw "No se pudo resolver npm.cmd" }

New-Item -ItemType Directory -Path $backup -Force | Out-Null
$backupMap = @(
    @{ Source = (Join-Path $consoleDir "package.json"); Relative = "apps\console\package.json" },
    @{ Source = (Join-Path $consoleDir "package-lock.json"); Relative = "apps\console\package-lock.json" },
    @{ Source = (Join-Path $electronDir "package.json"); Relative = "electron\package.json" },
    @{ Source = (Join-Path $electronDir "package-lock.json"); Relative = "electron\package-lock.json" },
    @{ Source = $verifier; Relative = "VERIFICAR_NEXUS_INTEGRACION.ps1" }
)

foreach ($item in $backupMap) {
    $target = Join-Path $backup $item.Relative
    New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
    Copy-Item -LiteralPath $item.Source -Destination $target -Force
}

Write-Host "Backup creado: $backup" -ForegroundColor Cyan

# Parche controlado del verificador: la auditoría inicial informa, pero no bloquea
# la ejecución antes de que se apliquen las correcciones. Las auditorías finales
# de React y Electron siguen siendo estrictas.
$source = [System.IO.File]::ReadAllText($verifier, [System.Text.Encoding]::UTF8)

$oldFunction = @'
        [string]$Label,
        [string]$WorkingDirectory = $root
    )
'@

$newFunction = @'
        [string]$Label,
        [string]$WorkingDirectory = $root,
        [switch]$AllowFailure
    )
'@

if (-not $source.Contains($oldFunction)) {
    throw "No coincide la firma esperada de Invoke-Checked. No se modificó el verificador."
}
$source = $source.Replace($oldFunction, $newFunction)

$oldFailure = @'
    if ($exitCode -ne 0) {
        throw "$Label falló (código $exitCode). Informe: $report"
    }
'@

$newFailure = @'
    if ($exitCode -ne 0) {
        if ($AllowFailure) {
            Write-Log "AVISO: $Label detectó incidencias (código $exitCode). Se continúa porque esta auditoría es diagnóstica."
        }
        else {
            throw "$Label falló (código $exitCode). Informe: $report"
        }
    }
'@

if (-not $source.Contains($oldFailure)) {
    throw "No se encontró el bloque de control de errores esperado. No se modificó el verificador."
}
$source = $source.Replace($oldFailure, $newFailure)

$oldAuditCalls = @'
    Invoke-Checked $npmCmd @("audit","--package-lock-only","--audit-level=moderate") "npm audit inicial" $dir
'@

$newAuditCalls = @'
    Invoke-Checked $npmCmd @("audit","--package-lock-only","--audit-level=moderate") "npm audit inicial" $dir -AllowFailure
'@

if (-not $source.Contains($oldAuditCalls)) {
    throw "No se encontró la llamada a la auditoría inicial esperada. No se modificó el verificador."
}
$source = $source.Replace($oldAuditCalls, $newAuditCalls)

# Validación estructural antes de escribir el verificador.
if (-not $source.Contains("[switch]$AllowFailure") -or
    -not $source.Contains("-AllowFailure") -or
    -not $source.Contains('npm audit React')) {
    throw "La validación del parche del verificador falló."
}

[System.IO.File]::WriteAllText(
    $verifier,
    $source,
    (New-Object System.Text.UTF8Encoding($true))
)

# Actualizar React sólo dentro de los rangos ya declarados. Sin --force.
Write-Host "`n[1/5] Corrigiendo dependencias vulnerables de apps/console..." -ForegroundColor Cyan
Push-Location $consoleDir
try {
    & $npm "audit" "fix" 2>&1 | Tee-Object -Variable consoleFixOutput
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        $consoleFixOutput | ForEach-Object { Write-Host $_ }
        throw "npm audit fix de React falló (código $code). Se conserva el backup."
    }

    & $npm "ci"
    if ($LASTEXITCODE -ne 0) { throw "npm ci de React falló." }

    & $npm "audit" "--audit-level=moderate"
    if ($LASTEXITCODE -ne 0) { throw "La auditoría final de React no está limpia." }

    & $npm "run" "lint"
    if ($LASTEXITCODE -ne 0) { throw "El lint de React falló." }

    & $npm "run" "build"
    if ($LASTEXITCODE -ne 0) { throw "El build de React falló." }
}
finally {
    Pop-Location
}

# Fijar explícitamente Electron 45.4.1 y resolver el lockfile mediante npm.
Write-Host "`n[2/5] Actualizando Electron a 45.4.1..." -ForegroundColor Cyan
Push-Location $electronDir
try {
    & $npm "install" "--save-dev" "electron@^45.4.1"
    if ($LASTEXITCODE -ne 0) { throw "No se pudo actualizar Electron a ^45.4.1." }

    # Sólo correcciones compatibles; nunca se fuerza otro major.
    & $npm "audit" "fix"
    if ($LASTEXITCODE -ne 0) { throw "npm audit fix de Electron falló. Revisar el informe npm." }

    & $npm "ci"
    if ($LASTEXITCODE -ne 0) { throw "npm ci de Electron falló." }

    & $npm "audit" "--audit-level=moderate"
    if ($LASTEXITCODE -ne 0) { throw "La auditoría final de Electron no está limpia." }

    & $npm "exec" "--" "electron" "--version"
    if ($LASTEXITCODE -ne 0) { throw "No se pudo ejecutar el binario Electron." }
}
finally {
    Pop-Location
}

Write-Host "`n[3/5] Comprobando sintaxis de Electron..." -ForegroundColor Cyan
$nodeCommand = Get-Command "node.exe" -ErrorAction Stop
$node = $nodeCommand.Source
if (-not $node) { $node = $nodeCommand.Path }
& $node "--check" (Join-Path $electronDir "main.js")
if ($LASTEXITCODE -ne 0) { throw "La sintaxis de electron/main.js no es válida." }

Write-Host "`n[4/5] Comprobando manifiestos y lockfiles..." -ForegroundColor Cyan
$consoleManifest = Get-Content (Join-Path $consoleDir "package.json") -Raw | ConvertFrom-Json
$electronManifest = Get-Content (Join-Path $electronDir "package.json") -Raw | ConvertFrom-Json

if ($electronManifest.devDependencies.electron -ne "^45.4.1") {
    throw "El manifiesto Electron no quedó fijado en ^45.4.1."
}

$consoleLock = Get-Content (Join-Path $consoleDir "package-lock.json") -Raw | ConvertFrom-Json
$electronLock = Get-Content (Join-Path $electronDir "package-lock.json") -Raw | ConvertFrom-Json

if ($consoleLock.packages[''] -eq $null -or $electronLock.packages[''] -eq $null) {
    throw "Uno de los lockfiles no contiene el paquete raíz esperado."
}
if ($electronLock.packages[''].devDependencies.electron -ne "^45.4.1") {
    throw "El lockfile Electron no coincide con package.json."
}

Write-Host "`n[5/5] Intervención completada. Ejecutá ahora el verificador integral." -ForegroundColor Green
Write-Host "Backup: $backup"
Write-Host "Comando siguiente:"
Write-Host "powershell -NoProfile -ExecutionPolicy Bypass -File .\VERIFICAR_NEXUS_INTEGRACION.ps1"
