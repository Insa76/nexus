$ErrorActionPreference = "Stop"

$electronDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir = Split-Path -Parent $electronDir
$consoleDir = Join-Path $rootDir "apps\console"
$electronBinaryDir = Join-Path $electronDir "node_modules\electron\dist"
$uvCommand = Get-Command uv -ErrorAction SilentlyContinue

if (-not $uvCommand) {
    throw "No se encontró uv en PATH. Instalá uv antes de preparar la distribución portable."
}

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

Write-Host "[1/5] Compilando la consola React..." -ForegroundColor Cyan
Push-Location $rootDir
try {
    npm --prefix .\apps\console run build
    if ($LASTEXITCODE -ne 0) { throw "Falló el build de la consola React." }
} finally {
    Pop-Location
}

# Validar el resultado real de Vite antes de cerrar o reemplazar la distribución anterior.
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

$distParent = Join-Path $rootDir "dist"
$distRoot = Join-Path $distParent "NEXUS-Portable"
$stagingRoot = Join-Path $distParent ".NEXUS-Portable.stage-$PID"
$previousRoot = Join-Path $distParent ".NEXUS-Portable.previous-$PID"
$resources = Join-Path $stagingRoot "resources"
$appDir = Join-Path $resources "app"
$runtimeDir = Join-Path $resources "nexus-runtime"
$consoleOut = Join-Path $resources "console"
$uvOut = Join-Path $resources "uv"

Write-Host "[2/5] Construyendo una distribución temporal sin tocar la anterior..." -ForegroundColor Cyan
New-Item -ItemType Directory -Path $distParent -Force | Out-Null
if (Test-Path $stagingRoot) {
    throw "Ya existe una carpeta temporal de construcción: $stagingRoot. Revisala antes de continuar."
}
if (Test-Path $previousRoot) {
    throw "Ya existe una carpeta de recuperación de construcción: $previousRoot. Revisala antes de continuar."
}

try {
    New-Item -ItemType Directory -Path $stagingRoot, $appDir, $runtimeDir, $consoleOut, $uvOut | Out-Null

    # Electron runtime (incluye sus DLL, locales y resources/electron.asar).
    Copy-Item (Join-Path $electronBinaryDir "*") $stagingRoot -Recurse -Force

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
        $sourceFile = Join-Path $rootDir $file
        if (-not (Test-Path $sourceFile -PathType Leaf)) {
            throw "Falta un archivo requerido para el runtime portable: $file"
        }
        Copy-Item $sourceFile $runtimeDir -Force
    }
    $packageSource = Join-Path $rootDir "packages"
    $packageTarget = Join-Path $runtimeDir "packages"
    # Excluir metadatos egg-info: SOURCES.txt puede referenciar tests que no se distribuyen.
    # Se pasan rutas completas para excluirlos en cualquier nivel del workspace.
    $eggInfoDirectories = @(
        Get-ChildItem $packageSource -Directory -Recurse -Filter "*.egg-info" |
            ForEach-Object { $_.FullName }
    )
    $robocopyExcludedDirectories = @("__pycache__", "tests", ".pytest_cache") + $eggInfoDirectories
    robocopy $packageSource $packageTarget /E /XD $robocopyExcludedDirectories /XF *.pyc *.pyo *.bak* /R:1 /W:1 | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "No se pudieron copiar los paquetes Python (robocopy $LASTEXITCODE)." }
    New-Item -ItemType Directory -Path (Join-Path $runtimeDir "electron") -Force | Out-Null
    Copy-Item (Join-Path $electronDir "voice_listener.py") (Join-Path $runtimeDir "electron") -Force
    New-Item -ItemType Directory -Path (Join-Path $runtimeDir "tools") -Force | Out-Null
    Copy-Item (Join-Path $rootDir "tools\nexus_data_manager.py") (Join-Path $runtimeDir "tools") -Force
    Copy-Item (Join-Path $electronDir "NEXUS-DATOS.ps1") $stagingRoot -Force

    # Carry uv with the app so the user does not need uv on PATH after building.
    Copy-Item $uvCommand.Source (Join-Path $uvOut "uv.exe") -Force
    Copy-Item (Join-Path $stagingRoot "electron.exe") (Join-Path $stagingRoot "NEXUS.exe") -Force

    Write-Host "[3/5] Generando instrucciones y manifiesto de integridad..." -ForegroundColor Cyan
    @'
NEXUS V1 - PORTABLE

Ejecutá NEXUS.exe.

Requisitos del primer inicio:
- Windows 10/11 de 64 bits.
- Conexión a Internet para que uv pueda instalar/descargar Python 3.12 y las dependencias del workspace si todavía no están disponibles.
- Ollama instalado y activo en http://127.0.0.1:11434, con los modelos configurados en NEXUS.
- La primera activación de voz instala Vosk/sounddevice y descarga el modelo español si todavía no está presente.
- El runtime permanece local en 127.0.0.1:8765.

Los datos persistentes se guardan en %USERPROFILE%\.nexus.
Los documentos creados por NEXUS se guardan en %USERPROFILE%\Documents\NEXUS, salvo configuración personalizada.
El registro de inicio se guarda en %APPDATA%\nexus-desktop\logs\nexus-desktop.log.
No mover ni borrar la carpeta resources mientras NEXUS esté en uso.
Respaldo: .\NEXUS-DATOS.ps1 backup
Verificación: .\NEXUS-DATOS.ps1 verify "C:\ruta\respaldo.zip"
Vista previa: .\NEXUS-DATOS.ps1 restore-preview "C:\ruta\respaldo.zip"
Restauración: .\NEXUS-DATOS.ps1 restore-apply "C:\ruta\respaldo.zip"
Esta distribución portable no es un instalador NSIS/MSI y no incluye los modelos de Ollama ni Vosk.
'@ | Set-Content (Join-Path $stagingRoot "LEEME.txt") -Encoding UTF8

    $serverSource = Get-Content (Join-Path $runtimeDir "server.py") -Raw
    $electronSource = Get-Content (Join-Path $appDir "main.js") -Raw
    $serverMatch = [regex]::Match($serverSource, '(?m)^RUNTIME_BUILD_ID = "([^"]+)"')
    $electronMatch = [regex]::Match($electronSource, '(?m)^const RUNTIME_BUILD_ID = "([^"]+)"')
    if (-not $serverMatch.Success -or -not $electronMatch.Success -or $serverMatch.Groups[1].Value -ne $electronMatch.Groups[1].Value) {
        throw "La identidad de runtime no coincide entre server.py y electron/main.js."
    }

    # Manifiesto completo: cada archivo de la distribución queda cubierto por SHA-256.
    $manifestFiles = @(
        Get-ChildItem $stagingRoot -File -Recurse | ForEach-Object {
            $_.FullName.Substring($stagingRoot.Length + 1)
        }
    )
    if ($manifestFiles.Count -eq 0) {
        throw "La distribución temporal quedó vacía; no se puede generar un manifiesto."
    }
    $manifestEntries = foreach ($relative in $manifestFiles) {
        $filePath = Join-Path $stagingRoot $relative
        if (-not (Test-Path $filePath -PathType Leaf)) {
            throw "Falta un archivo crítico de la distribución: $relative"
        }
        [ordered]@{
            path = $relative.Replace('\', '/')
            size_bytes = (Get-Item $filePath).Length
            sha256 = (Get-FileHash $filePath -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
    $manifest = [ordered]@{
        format = "nexus-v1-portable"
        format_version = 1
        created_at = (Get-Date).ToUniversalTime().ToString("o")
        runtime_build = $serverMatch.Groups[1].Value
        files = @($manifestEntries)
    }
    $manifest | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $stagingRoot "NEXUS_BUILD_MANIFEST.json") -Encoding UTF8

    Write-Host "[4/5] Validando distribución temporal..." -ForegroundColor Cyan
    $stagedIndex = Join-Path $consoleOut "index.html"
    $stagedAssets = Join-Path $consoleOut "assets"
    $stagedJs = @(Get-ChildItem $stagedAssets -Filter "*.js" -File -Recurse -ErrorAction SilentlyContinue)
    if (-not (Test-Path $stagedIndex -PathType Leaf) -or $stagedJs.Count -eq 0) {
        throw "La distribución temporal no contiene una consola React completa. Se conserva la distribución portable anterior."
    }

    # La distribución anterior permanece intacta hasta que la nueva esté completa.
    if (Test-Path $distRoot) {
        $distRootFull = [System.IO.Path]::GetFullPath($distRoot).TrimEnd('\')
        $runtimeDirFull = [System.IO.Path]::GetFullPath((Join-Path $distRoot "resources\nexus-runtime")).TrimEnd('\')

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

        Move-Item $distRoot $previousRoot
    }

    try {
        Move-Item $stagingRoot $distRoot
    } catch {
        if ((Test-Path $previousRoot) -and -not (Test-Path $distRoot)) {
            Move-Item $previousRoot $distRoot
        }
        throw "No se pudo activar la nueva distribución. Se intentó restaurar la anterior. Detalle: $($_.Exception.Message)"
    }

    if (Test-Path $previousRoot) {
        try {
            Remove-Item $previousRoot -Recurse -Force -ErrorAction Stop
        } catch {
            Write-Warning "La nueva distribución está activa, pero quedó una carpeta temporal anterior: $previousRoot"
        }
    }

    Write-Host "[5/5] Distribución portable preparada y activada:" -ForegroundColor Green
    Write-Host $distRoot -ForegroundColor Green
    Write-Host "Build: $($manifest.runtime_build)"
    Write-Host "Manifiesto: $(Join-Path $distRoot 'NEXUS_BUILD_MANIFEST.json')"
    Write-Host "Nota: el primer inicio puede requerir Internet para instalar Python 3.12 y dependencias."
} finally {
    if (Test-Path $stagingRoot) {
        Remove-Item $stagingRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
