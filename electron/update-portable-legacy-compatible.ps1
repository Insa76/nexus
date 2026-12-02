[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string]$CurrentPortablePath,
    [Parameter(Mandatory = $true)] [string]$NewPortablePath,
    [ValidateRange(60, 1800)] [int]$SmokeTestTimeoutSeconds = 600
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Resolve-Directory([string]$Path, [string]$Label) {
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) { throw "$Label no existe o no es una carpeta: $Path" }
    return (Resolve-Path -LiteralPath $Path).Path.TrimEnd('\')
}

function Test-PathInside([string]$Candidate, [string]$Parent) {
    $candidateFull = [IO.Path]::GetFullPath($Candidate).TrimEnd('\') + '\'
    $parentFull = [IO.Path]::GetFullPath($Parent).TrimEnd('\') + '\'
    return $candidateFull.StartsWith($parentFull, [StringComparison]::OrdinalIgnoreCase)
}

function Test-TcpPortClosed([string]$HostName = '127.0.0.1', [int]$Port = 8765) {
    $client = [Net.Sockets.TcpClient]::new()
    try {
        $task = $client.ConnectAsync($HostName, $Port)
        if ($task.Wait(500)) { return -not $client.Connected }
        # Una conexión que no termina dentro del plazo es un estado desconocido;
        # nunca debe interpretarse como puerto cerrado durante una actualización.
        return $false
    } catch { return $true }
    finally { $client.Dispose() }
}

function Get-PortableProcesses([string]$PortableRoot) {
    $runtimeRoot = [IO.Path]::GetFullPath((Join-Path $PortableRoot 'resources\nexus-runtime'))
    $rootPrefix = [IO.Path]::GetFullPath($PortableRoot).TrimEnd('\') + '\'
    return @(Get-CimInstance Win32_Process | Where-Object {
        $exeMatch = $_.ExecutablePath -and $_.ExecutablePath.StartsWith($rootPrefix, [StringComparison]::OrdinalIgnoreCase)
        $cmdMatch = $_.CommandLine -and $_.CommandLine.IndexOf($runtimeRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0
        $exeMatch -or $cmdMatch
    })
}

function Assert-NoNexusProcesses([string]$PortableRoot) {
    $processes = @(Get-PortableProcesses $PortableRoot)
    if ($processes.Count -gt 0) {
        $details = ($processes | ForEach-Object { "$($_.Name) (PID $($_.ProcessId))" }) -join ', '
        throw "NEXUS todavía tiene procesos activos: $details. Cerrá NEXUS desde la bandeja del sistema y volvé a ejecutar el actualizador."
    }
    if (-not (Test-TcpPortClosed)) { throw 'El puerto 127.0.0.1:8765 sigue ocupado. No se modificó la instalación.' }
}

function Stop-PortableProcesses([string]$PortableRoot) {
    foreach ($process in @(Get-PortableProcesses $PortableRoot)) {
        & taskkill.exe /PID $process.ProcessId /T /F 2>$null | Out-Null
    }
    $deadline = (Get-Date).AddSeconds(15)
    do {
        $remaining = @(Get-PortableProcesses $PortableRoot)
        if ($remaining.Count -eq 0) { break }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    if (@(Get-PortableProcesses $PortableRoot).Count -gt 0) {
        throw 'No se pudieron detener todos los procesos iniciados desde la nueva distribución.'
    }
}

function Assert-PortableManifest([string]$Root, [string]$Label) {
    $manifestPath = Join-Path $Root 'NEXUS_BUILD_MANIFEST.json'
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "$Label no contiene NEXUS_BUILD_MANIFEST.json." }
    try { $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json }
    catch { throw "El manifiesto de $Label no es JSON válido: $($_.Exception.Message)" }

    if ($manifest.format -ne 'nexus-v1-portable' -or [int]$manifest.format_version -ne 1) { throw "Formato o versión de manifiesto no compatible en $Label." }
    if ([string]::IsNullOrWhiteSpace([string]$manifest.runtime_build) -or @($manifest.files).Count -eq 0) { throw "El manifiesto de $Label no contiene build o archivos." }

    $serverPath = Join-Path $Root 'resources\nexus-runtime\server.py'
    $mainPath = Join-Path $Root 'resources\app\main.js'
    $required = @(
        (Join-Path $Root 'NEXUS.exe'),
        (Join-Path $Root 'NEXUS-DATOS.ps1'),
        $serverPath, $mainPath,
        (Join-Path $Root 'resources\console\index.html'),
        (Join-Path $Root 'resources\uv\uv.exe'),
        (Join-Path $Root 'resources\nexus-runtime\tools\nexus_data_manager.py')
    )
    foreach ($path in $required) { if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "$Label está incompleto. Falta: $path" } }

    $serverMatch = [regex]::Match((Get-Content -LiteralPath $serverPath -Raw -Encoding UTF8), '(?m)^RUNTIME_BUILD_ID = "([^"]+)"')
    $mainMatch = [regex]::Match((Get-Content -LiteralPath $mainPath -Raw -Encoding UTF8), '(?m)^const RUNTIME_BUILD_ID = "([^"]+)"')
    if (-not $serverMatch.Success -or -not $mainMatch.Success) { throw "$Label no declara RUNTIME_BUILD_ID en server.py y main.js." }
    $build = $serverMatch.Groups[1].Value
    if ($build -ne $mainMatch.Groups[1].Value -or $build -ne [string]$manifest.runtime_build) {
        throw "La identidad de runtime no coincide en $Label (manifiesto=$($manifest.runtime_build), server=$build, Electron=$($mainMatch.Groups[1].Value))."
    }

    $expected = @{}
    foreach ($entry in @($manifest.files)) {
        $relative = [string]$entry.path
        if ([string]::IsNullOrWhiteSpace($relative) -or $relative.Contains('\') -or $relative.StartsWith('/') -or $relative -match '(^|/)\.\.?(/|$)' -or $relative -match '^[A-Za-z]:') {
            throw "Ruta inválida en el manifiesto de ${Label}: $relative"
        }
        if ($expected.ContainsKey($relative)) { throw "Ruta duplicada en el manifiesto de ${Label}: $relative" }
        $target = [IO.Path]::GetFullPath((Join-Path $Root ($relative.Replace('/', '\'))))
        if (-not (Test-PathInside $target $Root)) { throw "Ruta fuera de la distribución en el manifiesto: $relative" }
        if (-not (Test-Path -LiteralPath $target -PathType Leaf)) { throw "Falta un archivo declarado en ${Label}: $relative" }
        $file = Get-Item -LiteralPath $target
        if ([int64]$file.Length -ne [int64]$entry.size_bytes) { throw "Tamaño incorrecto en $Label para $relative." }
        $hash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -ne ([string]$entry.sha256).ToLowerInvariant()) { throw "SHA-256 incorrecto en $Label para $relative." }
        $expected[$relative] = $true
    }

    $actual = @(Get-ChildItem -LiteralPath $Root -File -Recurse | Where-Object { $_.FullName -ne $manifestPath } | ForEach-Object {
        $_.FullName.Substring($Root.TrimEnd('\').Length + 1).Replace('\', '/')
    })
    if ($actual.Count -ne $expected.Count) { throw "$Label contiene una cantidad de archivos distinta a la declarada en el manifiesto." }
    foreach ($relative in $actual) { if (-not $expected.ContainsKey($relative)) { throw "$Label contiene un archivo no declarado: $relative" } }
    return $build
}

function Assert-LegacyPortable([string]$Root, [string]$Label) {
    # Compatibility is intentionally restricted to the known 2026-11-13 build.
    # Legacy distributions did not ship a manifest or the data-manager utility.
    $allowedLegacyBuild = 'nexus6-v1-20261113-secure-r3'
    $serverPath = Join-Path $Root 'resources\nexus-runtime\server.py'
    $mainPath = Join-Path $Root 'resources\app\main.js'
    $required = @(
        (Join-Path $Root 'NEXUS.exe'),
        $serverPath,
        $mainPath,
        (Join-Path $Root 'resources\console\index.html'),
        (Join-Path $Root 'resources\uv\uv.exe')
    )
    foreach ($path in $required) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "$Label no tiene manifiesto y tampoco cumple la estructura histórica admitida. Falta: $path"
        }
    }

    $serverText = Get-Content -LiteralPath $serverPath -Raw -Encoding UTF8
    $mainText = Get-Content -LiteralPath $mainPath -Raw -Encoding UTF8
    $serverMatches = [regex]::Matches($serverText, '(?m)^RUNTIME_BUILD_ID = "([^"]+)"')
    $mainMatches = [regex]::Matches($mainText, '(?m)^const RUNTIME_BUILD_ID = "([^"]+)";')
    if ($serverMatches.Count -ne 1 -or $mainMatches.Count -ne 1) {
        throw "$Label no tiene una identidad de runtime única y verificable en server.py y main.js."
    }
    $serverBuild = $serverMatches[0].Groups[1].Value
    $mainBuild = $mainMatches[0].Groups[1].Value
    if ($serverBuild -ne $allowedLegacyBuild -or $mainBuild -ne $allowedLegacyBuild) {
        throw "$Label no tiene manifiesto y su build no pertenece a la lista histórica admitida (server=$serverBuild; Electron=$mainBuild)."
    }

    Write-Warning "$Label es una distribución histórica sin manifiesto. Se acepta únicamente por estructura y build ID coincidente: $allowedLegacyBuild. No se puede verificar retroactivamente su SHA-256 original."
    return $allowedLegacyBuild
}

function Get-PortableBuild([string]$Root, [string]$Label, [switch]$AllowLegacy) {
    $manifestPath = Join-Path $Root 'NEXUS_BUILD_MANIFEST.json'
    if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
        # A present but invalid manifest is a hard failure; never downgrade validation.
        return Assert-PortableManifest $Root $Label
    }
    if ($AllowLegacy) { return Assert-LegacyPortable $Root $Label }
    throw "$Label no contiene NEXUS_BUILD_MANIFEST.json. Las distribuciones nuevas requieren manifiesto íntegro."
}

function Invoke-Backup([string]$DataToolsRoot) {
    # Use the NEW distribution's data manager. Legacy builds do not include it.
    # The manager targets the stable user data locations, not the Portable folder.
    $dataScript = Join-Path $DataToolsRoot 'NEXUS-DATOS.ps1'
    if (-not (Test-Path -LiteralPath $dataScript -PathType Leaf)) {
        throw "No se encuentra el administrador de datos de la nueva distribución: $dataScript"
    }
    Write-Host '[1/6] Creando backup preventivo con el administrador de datos de la nueva distribución...' -ForegroundColor Cyan
    $output = @(& $dataScript backup 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Falló el backup preventivo (código $LASTEXITCODE): $(($output | Out-String).Trim())" }
    $line = $output | ForEach-Object { [string]$_ } | Where-Object { $_ -match 'RESPALDO CREADO:\s*(.+\.zip)\s*$' } | Select-Object -Last 1
    if (-not $line) { throw "El backup no informó la ruta del ZIP: $(($output | Out-String).Trim())" }
    $backup = [regex]::Match([string]$line, 'RESPALDO CREADO:\s*(.+\.zip)\s*$').Groups[1].Value.Trim()
    if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) { throw "No existe el backup informado: $backup" }

    Write-Host '[2/6] Verificando backup preventivo...' -ForegroundColor Cyan
    $verification = @(& $dataScript verify $backup 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "El backup no superó la verificación: $(($verification | Out-String).Trim())" }
    try {
        $verificationJson = ($verification | ForEach-Object { [string]$_ }) -join "`n"
        $verificationResult = $verificationJson | ConvertFrom-Json
    } catch {
        throw "El backup se verificó sin errores, pero la salida no pudo interpretarse: $($_.Exception.Message)"
    }
    if ([int]$verificationResult.databases -ne 5 -or @($verificationResult.missing_databases).Count -ne 0) {
        throw "El backup no contiene las cinco bases esperadas. Bases verificadas: $($verificationResult.databases); faltantes: $(@($verificationResult.missing_databases) -join ', '). No se actualizará."
    }
    return (Resolve-Path -LiteralPath $backup).Path
}

function Invoke-IsolatedSmokeTest([string]$PortableRoot, [int]$TimeoutSeconds) {
    $isolation = Join-Path $env:TEMP ('NEXUS-update-smoke-' + [guid]::NewGuid().ToString('N'))
    $userData = Join-Path $isolation 'user-data'
    $dataRoot = Join-Path $isolation 'data'
    $workspace = Join-Path $isolation 'workspace'
    New-Item -ItemType Directory -Path $userData, $dataRoot, $workspace -Force | Out-Null

    $envNames = @('NEXUS_ASSISTANT_DB_PATH','NEXUS_EXECUTIONS_DB_PATH','NEXUS_SECURITY_DB_PATH','NEXUS_SEMANTIC_MEMORY_DB_PATH','NEXUS_REMINDERS_DB_PATH','NEXUS_WORKSPACE_DIR','NEXUS_USER_DATA_DIR')
    $oldEnv = @{}
    foreach ($name in $envNames) { $oldEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
    foreach ($name in @('assistant','executions','security','semantic_memory','reminders')) {
        $envName = 'NEXUS_' + $name.ToUpperInvariant() + '_DB_PATH'
        [Environment]::SetEnvironmentVariable($envName, (Join-Path $dataRoot "$name.db"), 'Process')
    }
    [Environment]::SetEnvironmentVariable('NEXUS_WORKSPACE_DIR', $workspace, 'Process')
    [Environment]::SetEnvironmentVariable('NEXUS_USER_DATA_DIR', $userData, 'Process')

    $stdout = Join-Path $isolation 'smoke.stdout.log'
    $stderr = Join-Path $isolation 'smoke.stderr.log'
    $passed = $false
    try {
        Write-Host '[5/6] Ejecutando smoke test aislado (Electron + runtime + React + preload)...' -ForegroundColor Cyan
        $proc = Start-Process -FilePath (Join-Path $PortableRoot 'NEXUS.exe') `
            -ArgumentList @('--smoke-test') -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
            & taskkill.exe /PID $proc.Id /T /F 2>$null | Out-Null
            throw "El smoke test superó el límite de $TimeoutSeconds segundos."
        }
        $proc.Refresh()
        if ($proc.ExitCode -ne 0) {
            $outText = if (Test-Path $stdout) { Get-Content $stdout -Raw } else { '' }
            $errText = if (Test-Path $stderr) { Get-Content $stderr -Raw } else { '' }
            throw "El smoke test terminó con código $($proc.ExitCode). STDOUT: $outText STDERR: $errText"
        }
        # Confirm Electron persisted inside the isolated app userData directory.
        $tokenPath = Join-Path $userData 'api-token'
        $logPath = Join-Path $userData 'logs\nexus-desktop.log'
        if (-not (Test-Path -LiteralPath $tokenPath -PathType Leaf)) {
            throw "El smoke test no creó el token en el userData aislado: $tokenPath"
        }
        if (-not (Test-Path -LiteralPath $logPath -PathType Leaf)) {
            throw "El smoke test no creó el log en el userData aislado: $logPath"
        }
        $deadline = (Get-Date).AddSeconds(20)
        while ((Get-Date) -lt $deadline -and -not (Test-TcpPortClosed)) { Start-Sleep -Milliseconds 500 }
        if (-not (Test-TcpPortClosed)) { throw 'El smoke test terminó, pero el puerto 8765 quedó abierto.' }
        $passed = $true
        return $isolation
    } finally {
        foreach ($name in $envNames) { [Environment]::SetEnvironmentVariable($name, $oldEnv[$name], 'Process') }
        if ($passed) { Remove-Item -LiteralPath $isolation -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

$currentRoot = Resolve-Directory $CurrentPortablePath 'La instalación actual'
$newRoot = Resolve-Directory $NewPortablePath 'La nueva distribución'
$scriptPath = if ($PSCommandPath) { [IO.Path]::GetFullPath($PSCommandPath) } else { '' }
# Evita que el directorio de trabajo mantenga bloqueada la carpeta que se va a renombrar.
Set-Location -LiteralPath $env:TEMP
if ($currentRoot -eq $newRoot -or (Test-PathInside $newRoot $currentRoot) -or (Test-PathInside $currentRoot $newRoot)) {
    throw 'La distribución nueva y la actual deben ser carpetas distintas y no pueden estar anidadas.'
}
if ($scriptPath -and (Test-PathInside $scriptPath $currentRoot)) { throw 'Ejecutá update-portable.ps1 desde fuera de la carpeta que se va a reemplazar.' }

$currentBuild = Get-PortableBuild $currentRoot 'La instalación actual' -AllowLegacy
$newBuild = Get-PortableBuild $newRoot 'La nueva distribución'
if ($currentBuild -eq $newBuild) { throw "La nueva distribución tiene el mismo runtime_build que la instalada ($currentBuild). No hay una actualización que aplicar." }

$parent = Split-Path -Parent $currentRoot
$leaf = Split-Path -Leaf $currentRoot
$tag = [guid]::NewGuid().ToString('N')
$stageRoot = Join-Path $parent ".$leaf.stage-$tag"
$previousRoot = Join-Path $parent ".$leaf.previous-$(Get-Date -Format 'yyyyMMdd-HHmmss')-$tag"
$failedRoot = Join-Path $parent ".$leaf.failed-$(Get-Date -Format 'yyyyMMdd-HHmmss')-$tag"
$activated = $false
$oldMoved = $false
$backupPath = $null

try {
    Write-Host "NEXUS Portable: $currentBuild -> $newBuild" -ForegroundColor White
    if (-not (Test-Path -LiteralPath (Join-Path $currentRoot 'NEXUS_BUILD_MANIFEST.json') -PathType Leaf)) { Write-Warning 'La instalación actual es histórica y no tiene manifiesto. La identidad se verificó, pero no existe una huella SHA-256 original para contrastar.' }
    Write-Host '[Preflight] Comprobando que NEXUS esté completamente cerrado...' -ForegroundColor Cyan
    Assert-NoNexusProcesses $currentRoot

    $backupPath = Invoke-Backup $newRoot
    Write-Host "Backup verificado: $backupPath" -ForegroundColor Green

    Write-Host '[3/6] Copiando la nueva distribución a staging...' -ForegroundColor Cyan
    New-Item -ItemType Directory -Path $stageRoot | Out-Null
    & robocopy.exe $newRoot $stageRoot /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ /NFL /NDL /NJH /NJS | Out-Null
    $copyCode = $LASTEXITCODE
    if ($copyCode -ge 8) { throw "No se pudo preparar la nueva distribución (robocopy $copyCode)." }
    if ((Assert-PortableManifest $stageRoot 'La distribución preparada') -ne $newBuild) { throw 'La identidad de build cambió durante la preparación.' }

    Write-Host '[4/6] Activando la nueva distribución y conservando la anterior...' -ForegroundColor Cyan
    Move-Item -LiteralPath $currentRoot -Destination $previousRoot
    $oldMoved = $true
    try {
        Move-Item -LiteralPath $stageRoot -Destination $currentRoot
        $activated = $true
    } catch {
        Move-Item -LiteralPath $previousRoot -Destination $currentRoot
        $oldMoved = $false
        throw "No se pudo activar la nueva distribución. La anterior fue restaurada. Detalle: $($_.Exception.Message)"
    }

    $null = Invoke-IsolatedSmokeTest $currentRoot $SmokeTestTimeoutSeconds
    Write-Host '[6/6] Actualización validada.' -ForegroundColor Green
    Write-Host "Build activo: $newBuild" -ForegroundColor Green
    Write-Host "Backup de datos: $backupPath" -ForegroundColor Green
    Write-Host "Versión anterior conservada en: $previousRoot" -ForegroundColor Green
    Write-Host 'La versión anterior NO se eliminó. Podés iniciar NEXUS.exe.'
} catch {
    $failure = $_
    Write-Host "ERROR: $($failure.Exception.Message)" -ForegroundColor Red

    if ($activated -and $oldMoved -and (Test-Path -LiteralPath $previousRoot -PathType Container)) {
        Write-Warning 'Falló la validación. Se intentará detener exclusivamente los procesos de la nueva distribución.'
        try {
            Stop-PortableProcesses $currentRoot
            if (-not (Test-TcpPortClosed)) { throw 'El puerto 8765 sigue ocupado; no es seguro reemplazar carpetas.' }
            Move-Item -LiteralPath $currentRoot -Destination $failedRoot
            try {
                Move-Item -LiteralPath $previousRoot -Destination $currentRoot
                $oldMoved = $false
                Write-Warning 'Rollback completado. La versión anterior volvió a estar activa.'
                Write-Warning "La versión fallida se conserva para diagnóstico en: $failedRoot"
            } catch {
                Move-Item -LiteralPath $failedRoot -Destination $currentRoot
                throw "No se pudo restaurar la versión anterior; la nueva quedó reubicada. Detalle: $($_.Exception.Message)"
            }
        } catch {
            Write-Warning "ROLLBACK NO COMPLETADO: $($_.Exception.Message)"
            Write-Warning "No borres estas carpetas: actual=$currentRoot; anterior=$previousRoot; fallida=$failedRoot"
        }
    }
    throw $failure
} finally {
    if (Test-Path -LiteralPath $stageRoot) { Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue }
}
