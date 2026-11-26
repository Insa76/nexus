$ErrorActionPreference = "Stop"

$electronDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir = Split-Path -Parent $electronDir
$consoleDir = Join-Path $rootDir "apps\console"
$electronBinaryDir = Join-Path $electronDir "node_modules\electron\dist"
$uvCommand = Get-Command uv -ErrorAction SilentlyContinue

if (-not $uvCommand) {
    throw "No se encontró uv en PATH. Instalá uv antes de preparar la distribución portable."
}

# El portable debe construirse únicamente con un lockfile sincronizado con
# todos los manifiestos del workspace. No permitimos que el primer inicio
# descargue o resuelva dependencias diferentes a las validadas al compilar.
Write-Host "[Preflight] Verificando uv.lock..." -ForegroundColor Cyan
Push-Location $rootDir
try {
    & $uvCommand.Source lock --check
    if ($LASTEXITCODE -ne 0) {
        throw "uv.lock no coincide con los manifiestos. Regenerá y validá el lockfile antes de construir el portable."
    }
} finally {
    Pop-Location
}
$uvExecutable = $uvCommand.Source
if (-not $uvExecutable -or -not (Test-Path $uvExecutable -PathType Leaf)) {
    throw "El comando uv no apunta a un ejecutable válido. Reinstalá uv y verificá PATH."
}
if ([System.IO.Path]::GetExtension($uvExecutable) -ne ".exe") {
    throw "Se esperaba uv.exe; ejecutable detectado: $uvExecutable"
}
if (-not (Test-Path (Join-Path $electronBinaryDir "electron.exe") -PathType Leaf)) {
    throw "No se encontró Electron en electron\node_modules. Ejecutá npm ci dentro de electron."
}

Write-Host "[1/4] Compilando la consola React..." -ForegroundColor Cyan
Push-Location $rootDir
try {
    npm --prefix .\apps\console run build
    if ($LASTEXITCODE -ne 0) { throw "Falló el build de la consola React." }
} finally {
    Pop-Location
}

# Validar el resultado real de Vite antes de cerrar o eliminar el portable anterior.
$builtIndex = Join-Path $consoleDir "dist\index.html"
$builtAssets = Join-Path $consoleDir "dist\assets"
if (-not (Test-Path $builtIndex -PathType Leaf)) {
    throw "El build React no generó apps\console\dist\index.html. Se conserva la distribución portable anterior."
}
if (-not (Test-Path $builtAssets -PathType Container)) {
    throw "El build React no generó apps\console\dist\assets. Se conserva la distribución portable anterior."
}
$builtJavaScript = @(Get-ChildItem $builtAssets -Filter "*.js" -File -Recurse -ErrorAction SilentlyContinue)
if ($builtJavaScript.Count -eq 0) {
    throw "El build React no generó archivos JavaScript en dist\assets. Se conserva la distribución portable anterior."
}

$distRoot = Join-Path $rootDir "dist\NEXUS-Portable"
$resources = Join-Path $distRoot "resources"
$appDir = Join-Path $resources "app"
$runtimeDir = Join-Path $resources "nexus-runtime"
$consoleOut = Join-Path $resources "console"
$uvOut = Join-Path $resources "uv"

Write-Host "[2/4] Preparando estructura portable..." -ForegroundColor Cyan

# Si la distribución anterior sigue abierta, Windows mantiene bloqueadas
# DLL de Electron (por ejemplo d3dcompiler_47.dll). Cerramos únicamente
# procesos cuyo ejecutable o línea de comandos pertenezcan a esta copia.
if (Test-Path $distRoot) {
    $distRootFull = [System.IO.Path]::GetFullPath($distRoot).TrimEnd('\')
    $runtimeDirFull = [System.IO.Path]::GetFullPath($runtimeDir).TrimEnd('\')

    $runningProcesses = Get-CimInstance Win32_Process | Where-Object {
        $isNexusExecutable = (
            $_.Name -in @("NEXUS.exe", "electron.exe") -and
            $_.ExecutablePath -and
            $_.ExecutablePath.StartsWith(
                $distRootFull + '\',
                [System.StringComparison]::OrdinalIgnoreCase
            )
        )
        $usesThisRuntime = (
            $_.CommandLine -and
            $_.CommandLine.IndexOf(
                $runtimeDirFull,
                [System.StringComparison]::OrdinalIgnoreCase
            ) -ge 0
        )
        $isNexusExecutable -or $usesThisRuntime
    }

    $ownedProcessIds = @($runningProcesses | ForEach-Object { [int]$_.ProcessId })

    # Primero solicitamos el cierre normal del árbol. No forzamos la salida
    # inmediatamente: Electron necesita ejecutar before-quit y cerrar SQLite.
    foreach ($process in $runningProcesses) {
        Write-Host "Solicitando cierre de NEXUS: $($process.Name) (PID $($process.ProcessId))"
        & taskkill.exe /PID $process.ProcessId /T 2>$null | Out-Null
    }

    $shutdownDeadline = (Get-Date).AddSeconds(12)
    $remainingProcesses = @()
    do {
        $remainingProcesses = @(
            Get-CimInstance Win32_Process | Where-Object {
                $ownedProcessIds -contains [int]$_.ProcessId
            }
        )
        if ($remainingProcesses.Count -eq 0) { break }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $shutdownDeadline)

    # Sólo si algún proceso propio no respondió al cierre normal aplicamos
    # terminación forzada como último recurso.
    foreach ($process in $remainingProcesses) {
        Write-Warning "NEXUS no cerró normalmente; terminación de último recurso para PID $($process.ProcessId)."
        & taskkill.exe /PID $process.ProcessId /T /F 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }

    if ($remainingProcesses.Count -gt 0) {
        Start-Sleep -Seconds 1
        $stillRunning = @(
            Get-CimInstance Win32_Process | Where-Object {
                $ownedProcessIds -contains [int]$_.ProcessId
            }
        )
        if ($stillRunning.Count -gt 0) {
            $pids = ($stillRunning | ForEach-Object { $_.ProcessId }) -join ", "
            throw "No se pudieron cerrar todos los procesos de la distribución anterior (PID: $pids). No se eliminarán archivos en uso."
        }
    }

    $removed = $false
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        try {
            Remove-Item $distRoot -Recurse -Force -ErrorAction Stop
            $removed = $true
            break
        } catch {
            if ($attempt -eq 5) {
                throw "No se pudo liberar la distribución anterior. Cerrá NEXUS y volvé a ejecutar la construcción. Detalle: $($_.Exception.Message)"
            }
            Start-Sleep -Seconds 2
        }
    }
}

New-Item -ItemType Directory -Path $distRoot, $appDir, $runtimeDir, $consoleOut, $uvOut | Out-Null

# Electron runtime (incluye sus DLL, locales y resources/electron.asar).
Copy-Item (Join-Path $electronBinaryDir "*") $distRoot -Recurse -Force

# Electron application shell.
Copy-Item (Join-Path $electronDir "main.js") $appDir -Force
Copy-Item (Join-Path $electronDir "preload.js") $appDir -Force
@'
{
  "name": "nexus-desktop",
  "version": "1.0.0",
  "private": true,
  "main": "main.js"
}
'@ | Set-Content (Join-Path $appDir "package.json") -Encoding UTF8

# React production bundle.
Copy-Item (Join-Path $consoleDir "dist\*") $consoleOut -Recurse -Force

# Python workspace: source only, without virtual environments, caches or node_modules.
$runtimeFiles = @("server.py", "nexus_http_security.py", "pyproject.toml", "uv.lock", ".python-version")
foreach ($file in $runtimeFiles) {
    Copy-Item (Join-Path $rootDir $file) $runtimeDir -Force
}
$packageSource = Join-Path $rootDir "packages"
$packageTarget = Join-Path $runtimeDir "packages"
robocopy $packageSource $packageTarget /E /XD __pycache__ tests .pytest_cache /XF *.pyc *.pyo /R:1 /W:1 | Out-Null
if ($LASTEXITCODE -ge 8) { throw "No se pudieron copiar los paquetes Python (robocopy $LASTEXITCODE)." }
New-Item -ItemType Directory -Path (Join-Path $runtimeDir "electron") -Force | Out-Null
Copy-Item (Join-Path $electronDir "voice_listener.py") (Join-Path $runtimeDir "electron") -Force

# Carry uv with the app so the user does not need it on PATH after building.
Copy-Item $uvCommand.Source (Join-Path $uvOut "uv.exe") -Force
Copy-Item (Join-Path $distRoot "electron.exe") (Join-Path $distRoot "NEXUS.exe") -Force

Write-Host "[3/4] Generando instrucciones de ejecución..." -ForegroundColor Cyan
@'
NEXUS V1 - PORTABLE

Ejecutá NEXUS.exe.

Requisitos del primer inicio:
- Windows 10/11 de 64 bits.
- Conexión a Internet para que uv pueda instalar/descargar Python 3.12 y las dependencias del workspace si todavía no están disponibles.
- El runtime permanece local en 127.0.0.1:8765.

Los datos persistentes se guardan en %USERPROFILE%\.nexus.
El registro de inicio se guarda en %APPDATA%\nexus-desktop\logs\nexus-desktop.log.
No mover ni borrar la carpeta resources mientras NEXUS esté en uso.
'@ | Set-Content (Join-Path $distRoot "LEEME.txt") -Encoding UTF8

Write-Host "[4/4] Distribución portable preparada:" -ForegroundColor Green
Write-Host $distRoot -ForegroundColor Green
Write-Host "Nota: esta distribución no es un instalador NSIS/MSI ni incluye un Python preinstalado; el primer inicio puede requerir Internet." -ForegroundColor Yellow
