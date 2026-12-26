' Envoltorio silencioso para el Programador de tareas de Windows.
' Al ejecutarse con wscript.exe (subsistema GUI) y windowStyle=0, evita por completo
' el destello de ventana negra de consola al insertar o expulsar la tarjeta SD.

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
psScript = scriptDir & "\check_and_launch.ps1"

If fso.FileExists(psScript) Then
    cmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & psScript & """"
    shell.Run cmd, 0, False
End If
