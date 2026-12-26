# Elimina la tarea "RollSync-SD-Watcher" del Programador de tareas de Windows.

$taskName = "RollSync-SD-Watcher"
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Output "OK: Tarea '$taskName' eliminada."
} else {
    Write-Output "INFO: La tarea '$taskName' no estaba registrada."
}
