' Aquarius Codex Pro - Main GUI Launcher (UTF-8, hidden console, crash dialog)
Option Explicit

Dim fso, shell, scriptDir, targetScript, pyExe, argsStr, i, cmd, logFile, exitCode, ts, errText
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
targetScript = fso.BuildPath(scriptDir, "gui_launcher.py")

If Not fso.FileExists(targetScript) Then
    MsgBox "File not found: " & targetScript, vbCritical, "Aquarius Codex Pro"
    WScript.Quit 1
End If

shell.Environment("PROCESS")("PYTHONUTF8") = "1"
shell.Environment("PROCESS")("PYTHONIOENCODING") = "utf-8"

pyExe = FindWorkingPython(fso, shell, scriptDir, True)
If pyExe = "" Then
    pyExe = FindWorkingPython(fso, shell, scriptDir, False)
End If
If pyExe = "" Then
    MsgBox "No working Python 3 interpreter found." & vbCrLf & _
           "Install Python 3.12 or check the python/venv folder.", _
           vbCritical, "Aquarius Codex Pro"
    WScript.Quit 1
End If

argsStr = ""
For i = 0 To WScript.Arguments.Count - 1
    argsStr = argsStr & " """ & WScript.Arguments(i) & """"
Next

shell.CurrentDirectory = scriptDir
logFile = fso.BuildPath(shell.ExpandEnvironmentStrings("%TEMP%"), "acx_main_" & fso.GetTempName() & ".log")
cmd = "cmd.exe /c """ & pyExe & " """ & targetScript & """" & argsStr & " 2>""" & logFile & """"""
exitCode = shell.Run(cmd, 0, True)

If exitCode <> 0 Then
    errText = ""
    If fso.FileExists(logFile) Then
        If fso.GetFile(logFile).Size > 0 Then
            Set ts = fso.OpenTextFile(logFile, 1, False)
            errText = Trim(ts.ReadAll)
            ts.Close
        End If
    End If
    If Len(errText) > 0 Then
        MsgBox "Aquarius Codex Pro launch error (exit code " & exitCode & "):" & vbCrLf & vbCrLf & Left(errText, 1200), _
               vbCritical, "Aquarius Codex Pro"
    Else
        MsgBox "Aquarius Codex Pro exited with code " & exitCode & " (no stderr output).", _
               vbCritical, "Aquarius Codex Pro"
    End If
End If

On Error Resume Next
If fso.FileExists(logFile) Then fso.DeleteFile logFile, True
On Error GoTo 0

Function FindWorkingPython(fsoObj, shellObj, baseDir, requireDeps)
    Dim candidates(5), idx, cand, pathCheck
    candidates(0) = baseDir & "\python\python.exe"
    candidates(1) = baseDir & "\venv\Scripts\python.exe"
    candidates(2) = baseDir & "\.venv\Scripts\python.exe"
    candidates(3) = "py -3.12"
    candidates(4) = "py -3"
    candidates(5) = "python"

    For idx = 0 To UBound(candidates)
        cand = candidates(idx)
        If InStr(cand, "\") > 0 Then
            If fsoObj.FileExists(cand) Then
                pathCheck = """" & cand & """"
                If TestPython(shellObj, pathCheck, requireDeps) Then
                    FindWorkingPython = pathCheck
                    Exit Function
                End If
            End If
        Else
            If TestPython(shellObj, cand, requireDeps) Then
                FindWorkingPython = cand
                Exit Function
            End If
        End If
    Next
    FindWorkingPython = ""
End Function

Function TestPython(shellObj, pyCmd, requireDeps)
    Dim rc, checkCode
    If requireDeps Then
        checkCode = "import bs4, pypdf"
    Else
        checkCode = "import sys"
    End If
    On Error Resume Next
    rc = shellObj.Run(pyCmd & " -c """ & checkCode & """", 0, True)
    If Err.Number <> 0 Then
        Err.Clear
        TestPython = False
    Else
        TestPython = (rc = 0)
    End If
    On Error GoTo 0
End Function