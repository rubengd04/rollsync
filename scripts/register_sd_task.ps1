# Registra la tarea "RollSync-SD-Watcher" en el Programador de tareas de Windows.
# Se activa con el evento de montaje de partición (EventID 1006 en Partition/Diagnostic)
# para abrir RollSync automáticamente al insertar la SD sin consumir memoria en reposo.

$ErrorActionPreference = "Stop"

$taskName = "RollSync-SD-Watcher"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$checkerScript = Join-Path $scriptDir "check_and_launch.ps1"

if (-not (Test-Path $checkerScript)) {
    throw "No se encontró el script: $checkerScript"
}

$escapedScript = [System.Security.SecurityElement]::Escape($checkerScript)
$escapedUser = [System.Security.SecurityElement]::Escape("$env:USERDOMAIN\$env:USERNAME")

$xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Abre RollSync automáticamente al insertar la tarjeta SD de la cámara (0 MB en reposo).</Description>
  </RegistrationInfo>
  <Triggers>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Delay>PT2S</Delay>
      <Subscription>&lt;QueryList&gt;&lt;Query Id="0" Path="Microsoft-Windows-Partition/Diagnostic"&gt;&lt;Select Path="Microsoft-Windows-Partition/Diagnostic"&gt;*[System[EventID=1006]]&lt;/Select&gt;&lt;/Query&gt;&lt;/QueryList&gt;</Subscription>
    </EventTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>$escapedUser</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT1M</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "$escapedScript"</Arguments>
    </Exec>
  </Actions>
</Task>
"@

Register-ScheduledTask -TaskName $taskName -Xml $xml -Force | Out-Null
Write-Output "OK: Tarea '$taskName' registrada correctamente."
