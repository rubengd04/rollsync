# Comprueba si la tarjeta SD de la cámara está conectada y, solo entonces, abre RollSync.
# Diseñado para ejecutarse desde el Programador de tareas de Windows (0 MB en reposo).

$ErrorActionPreference = "SilentlyContinue"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $scriptDir
$vbsLauncher = Join-Path $scriptDir "launch_rollsync.vbs"

# Leer etiqueta configurada en %APPDATA%\RollSync\config.json (por defecto SDCAMARA)
$targetLabel = "SDCAMARA"
$configPath = Join-Path $env:APPDATA "RollSync\config.json"
if (Test-Path $configPath) {
    try {
        $cfg = Get-Content -Path $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($cfg.sd_volume_label -and $cfg.sd_volume_label.Trim()) {
            $targetLabel = $cfg.sd_volume_label.Trim()
        }
    } catch { }
}

# Buscar unidad extraíble que coincida por etiqueta o por estructura DCIM + MP_ROOT
$foundSd = $false
$volumes = Get-Volume | Where-Object { $_.DriveLetter -and $_.DriveType -eq "Removable" }
foreach ($vol in $volumes) {
    $root = "$($vol.DriveLetter):\"
    if ($vol.FileSystemLabel -and $vol.FileSystemLabel.Trim().Equals($targetLabel, [System.StringComparison]::OrdinalIgnoreCase)) {
        $foundSd = $true
        break
    }
    if ((Test-Path (Join-Path $root "DCIM")) -and (Test-Path (Join-Path $root "MP_ROOT"))) {
        $foundSd = $true
        break
    }
}

if (-not $foundSd) {
    exit 0
}

# Lanzar RollSync sin ventana de consola (si ya está abierto, su bloqueo de instancia única solo lo enfoca)
if (Test-Path $vbsLauncher) {
    Start-Process -FilePath "wscript.exe" -ArgumentList "`"$vbsLauncher`"" -WindowStyle Hidden
} else {
    $pythonw = Join-Path $projectRoot ".venv\Scripts\pythonw.exe"
    if (Test-Path $pythonw) {
        Start-Process -FilePath $pythonw -ArgumentList "-m rollsync" -WorkingDirectory $projectRoot
    }
}
