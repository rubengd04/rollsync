' Comprobador instantaneo de tarjeta SD para el Programador de tareas de Windows.
' Usa FileSystemObject.Drives directamente (sin arrancar PowerShell ni WMI):
' ~0,04 s en vez de ~3,3 s y cero parpadeo de consola.

Option Explicit

Dim fso, shell, scriptDir, projectRoot, launcherVbs, targetLabel
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
launcherVbs = scriptDir & "\launch_rollsync.vbs"
targetLabel = ReadConfiguredLabel(shell.ExpandEnvironmentStrings("%APPDATA%\RollSync\config.json"))

Dim attempt
For attempt = 1 To 4
    If HasCameraSD(fso, targetLabel) Then
        If fso.FileExists(launcherVbs) Then
            shell.Run "wscript.exe //B //Nologo """ & launcherVbs & """", 0, False
        End If
        WScript.Quit 0
    End If
    If attempt < 4 Then WScript.Sleep 250
Next

WScript.Quit 0

Function HasCameraSD(fs, expectedLabel)
    HasCameraSD = False
    Dim drv, root, lbl
    On Error Resume Next
    For Each drv In fs.Drives
        ' DriveType = 1 => Removable (SD / USB)
        If drv.DriveType = 1 And drv.IsReady Then
            root = drv.Path & "\"
            lbl = Trim(drv.VolumeName)
            If Len(expectedLabel) > 0 And LCase(lbl) = LCase(expectedLabel) Then
                HasCameraSD = True
                Exit Function
            End If
            If fs.FolderExists(root & "DCIM") And fs.FolderExists(root & "MP_ROOT") Then
                HasCameraSD = True
                Exit Function
            End If
        End If
    Next
    On Error GoTo 0
End Function

Function ReadConfiguredLabel(cfgPath)
    ReadConfiguredLabel = "SDCAMARA"
    On Error Resume Next
    If Not fso.FileExists(cfgPath) Then Exit Function
    Dim stream, content, re, matches
    Set stream = fso.OpenTextFile(cfgPath, 1, False)
    content = stream.ReadAll
    stream.Close
    Set re = New RegExp
    re.Pattern = """sd_volume_label""\s*:\s*""([^""]*)"""
    re.IgnoreCase = True
    If re.Test(content) Then
        Set matches = re.Execute(content)
        If Len(Trim(matches(0).SubMatches(0))) > 0 Then
            ReadConfiguredLabel = Trim(matches(0).SubMatches(0))
        End If
    End If
    On Error GoTo 0
End Function
