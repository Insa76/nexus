
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath("Desktop")
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$report = Join-Path $desktop "NEXUS_INTEGRACION_RESULTADOS_$timestamp.txt"

Set-Location $root

function Write-Section([string]$Title) {
    "`r`n=== $Title ===" | Tee-Object -FilePath $report -Append
}

function Write-Log([string]$Message) {
    $Message | Tee-Object -FilePath $report -Append
}

function Invoke-Checked {
    param(
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$Label,
        [string]$WorkingDirectory = $root,
        [switch]$AllowFailure
    )

    Write-Log "`r`n> $FilePath $($Arguments -join ' ')"

    Push-Location $WorkingDirectory
    $previousErrorActionPreference = $ErrorActionPreference

    try {
        # PowerShell 5.1 puede convertir stderr de programas nativos
        # en NativeCommandError, incluso cuando el proceso termina bien.
        # Permitimos registrar esos mensajes y evaluamos el exit code real.
        $ErrorActionPreference = "Continue"

        & $FilePath @Arguments 2>&1 |
            Tee-Object -FilePath $report -Append

        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousErrorActionPreference
        Pop-Location
    }

    Write-Log "Código $Label : $exitCode"

    if ($exitCode -ne 0) {
        if ($AllowFailure) {
            Write-Log "AVISO: $Label detectó incidencias (código $exitCode). Se continúa porque esta auditoría es diagnóstica."
        }
        else {
            throw "$Label falló (código $exitCode). Informe: $report"
        }
    }
}

function Resolve-CommandPath([string]$Name) {
    $command = Get-Command $Name -ErrorAction Stop

    if ($command.Source) { return $command.Source }
    if ($command.Path) { return $command.Path }

    throw "No se pudo resolver el ejecutable: $Name"
}

$uvCmd = Resolve-CommandPath "uv"
$npmCmd = Resolve-CommandPath "npm.cmd"
$nodeCmd = Resolve-CommandPath "node.exe"

"NEXUS V1 — Verificación integral de cierre" | Tee-Object -FilePath $report
"Fecha: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" | Tee-Object -FilePath $report -Append
"Proyecto: $root" | Tee-Object -FilePath $report -Append

$pythonAudit = Join-Path $root "tools\check_workspace_dependencies.py"
$consoleDir = Join-Path $root "apps\console"
$electronDir = Join-Path $root "electron"

# 1/8 — Auditoría inicial de dependencias Python y npm
Write-Section "1/8 — Auditoría inicial de dependencias Python y npm"

if (!(Test-Path $pythonAudit)) {
    throw "Falta tools/check_workspace_dependencies.py"
}

Invoke-Checked $uvCmd @(
    "run", "python", $pythonAudit
) "auditoría Python inicial"

foreach ($dir in @($consoleDir, $electronDir)) {
    if (!(Test-Path (Join-Path $dir "package-lock.json"))) {
        throw "Falta package-lock.json en $dir"
    }

    Invoke-Checked $npmCmd @(
        "audit", "--package-lock-only", "--audit-level=moderate"
    ) "npm audit inicial" $dir -AllowFailure
}

# 2/8 — Python 3.12 e instalación
Write-Section "2/8 — Python 3.12 e instalación"

Invoke-Checked $uvCmd @(
    "python", "find", "3.12"
) "detección Python 3.12"

Invoke-Checked $uvCmd @(
    "run", "--python", "3.12", "python", "-c",
    "import sys; assert sys.version_info[:2] == (3,12), sys.version; print(sys.version)"
) "verificación Python 3.12"

# 3/8 — Lockfile y consistencia del workspace
Write-Section "3/8 — Lockfile y consistencia del workspace"

Invoke-Checked $uvCmd @(
    "lock", "--check"
) "uv lock --check"

Invoke-Checked $uvCmd @(
    "run", "python", $pythonAudit
) "auditoría workspace"

Invoke-Checked $uvCmd @(
    "sync", "--locked", "--all-packages"
) "uv sync --locked --all-packages"

# 4/8 — Suite Python completa
Write-Section "4/8 — Suite Python completa"

Invoke-Checked $uvCmd @(
    "run", "python", "-m", "compileall", "-q",
    ".\packages", ".\tests", ".\server.py", ".\nexus_http_security.py"
) "compilación Python"

# IMPORTANTE: pytest se ejecuta como módulo para resolver import server.
Invoke-Checked $uvCmd @(
    "run", "python", "-m", "pytest", "-q",
    "--ignore=backups", "--ignore=dist", "--ignore=build"
) "suite Python completa"

# 5/8 — React: instalación, auditoría, lint y build
Write-Section "5/8 — React: instalación, auditoría, lint y build"

$consolePackage = Get-Content (Join-Path $consoleDir "package.json") -Raw | ConvertFrom-Json

if (!$consolePackage.scripts -or !$consolePackage.scripts.lint) {
    throw "apps/console/package.json no define un script lint."
}

Invoke-Checked $npmCmd @(
    "ci"
) "npm ci React" $consoleDir

Invoke-Checked $npmCmd @(
    "audit", "--audit-level=moderate"
) "npm audit React" $consoleDir

Invoke-Checked $npmCmd @(
    "run", "lint"
) "lint React" $consoleDir

Invoke-Checked $npmCmd @(
    "run", "build"
) "build React" $consoleDir

# 6/8 — Electron: instalación, auditoría y sintaxis
Write-Section "6/8 — Electron: instalación, auditoría y sintaxis"

Invoke-Checked $npmCmd @(
    "ci"
) "npm ci Electron" $electronDir

Invoke-Checked $npmCmd @(
    "audit", "--audit-level=moderate"
) "npm audit Electron" $electronDir

Invoke-Checked $nodeCmd @(
    "--check", (Join-Path $electronDir "main.js")
) "sintaxis Electron"

$electronBin = Join-Path $electronDir "node_modules\.bin\electron.cmd"

if (!(Test-Path $electronBin)) {
    throw "No se encontró el binario Electron después de npm ci."
}

Invoke-Checked $electronBin @(
    "--version"
) "binario Electron" $electronDir

# 7/8 — Smoke test real del runtime HTTP
Write-Section "7/8 — Smoke test real del runtime HTTP"

$smokeTest = Join-Path $root "tools\verify_runtime_smoke.py"

if (!(Test-Path $smokeTest)) {
    throw "Falta tools/verify_runtime_smoke.py"
}

Invoke-Checked $uvCmd @(
    "run", "python", $smokeTest
) "smoke test runtime HTTP"

# 8/8 — Construcción portable y SHA-256
Write-Section "8/8 — Construcción portable y SHA-256"

$portableBuilder = Join-Path $root "electron\build-portable.ps1"

if (!(Test-Path $portableBuilder)) {
    throw "Falta electron/build-portable.ps1"
}

$powerShell = Resolve-CommandPath "powershell.exe"

Invoke-Checked $powerShell @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $portableBuilder
) "construcción portable"

$distRoot = Join-Path $root "dist\NEXUS-Portable"

if (!(Test-Path $distRoot -PathType Container)) {
    throw "No se encontró la distribución portable: $distRoot"
}

$portableFiles = @(Get-ChildItem -LiteralPath $distRoot -File -Recurse)

if ($portableFiles.Count -eq 0) {
    throw "La distribución portable está vacía."
}

$hashReport = Join-Path $desktop "NEXUS_PORTABLE_SHA256_$timestamp.csv"

$portableFiles |
    ForEach-Object {
        Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256
    } |
    Select-Object Path, Algorithm, Hash |
    Export-Csv -LiteralPath $hashReport -NoTypeInformation -Encoding UTF8

Write-Log "Manifiesto SHA-256: $hashReport"
Write-Log "Archivos registrados: $($portableFiles.Count)"

# Resultado
Write-Section "Resultado"

Write-Log "COMPILACIÓN PYTHON: OK"
Write-Log "AUDITORÍA Y SYNC WORKSPACE: OK"
Write-Log "SUITE PYTHON: OK"
Write-Log "BUILD REACT: OK"
Write-Log "AUDITORÍA Y BINARIO ELECTRON: OK"
Write-Log "SMOKE TEST HTTP: OK"
Write-Log "CONSTRUCCIÓN PORTABLE Y SHA-256: OK"
Write-Log "PENDIENTE: validar ejecución del portable desde una carpeta limpia."

Write-Host "Verificación integral completada." -ForegroundColor Green
Write-Host "Informe: $report"
Write-Host "SHA-256: $hashReport"
