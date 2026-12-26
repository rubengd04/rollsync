' Lanzador silencioso de RollSync (sin ventana de consola)
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
projectRoot = fso.GetParentFolderName(scriptDir)
pythonw = projectRoot & "\.venv\Scripts\pythonw.exe"

extraArgs = ""
For i = 0 To WScript.Arguments.Count - 1
    extraArgs = extraArgs & " " & WScript.Arguments(i)
Next

If fso.FileExists(pythonw) Then
    shell.CurrentDirectory = projectRoot
    shell.Run """" & pythonw & """ -m rollsync" & extraArgs, 0, False
Else
    shell.CurrentDirectory = projectRoot
    shell.Run "pythonw -m rollsync" & extraArgs, 0, False
End If
