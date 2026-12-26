' Aquarius Codex Pro - AIOCR Launcher (UTF-8, ukryta konsola, okno bledu) - wzor: Hybrid AI Book Translator.vbs
' v2.1.0: szuka dzialajacego Pythona z pakietami AIOCR (webview, numpy, PIL), pokazuje blad startu zamiast milczec.
Option Explicit

Dim fso, shell, scriptDir, targetScript, pyExe, argsStr, i, cmd, logFile, exitCode, ts, errText
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
targetScript = fso.BuildPath(scriptDir, "image_text_GUI.py")

If Not fso.FileExists(targetScript) Then
    MsgBox "Nie znaleziono pliku: " & targetScript, vbCritical, "Aquarius Codex Pro - AIOCR"
    WScript.Quit 1
End If

shell.Environment("PROCESS")("PYTHONUTF8") = "1"
shell.Environment("PROCESS")("PYTHONIOENCODING") = "utf-8"

pyExe = FindWorkingPython(fso, shell, scriptDir, True)
If pyExe = "" Then
    pyExe = FindWorkingPython(fso, shell, scriptDir, False)
    If pyExe <> "" Then
        MsgBox "Python znaleziony, ale brakuje pakietow AIOCR." & vbCrLf & _
               "Zainstaluj: " & pyExe & " -m pip install pywebview numpy pillow", _
               vbExclamation, "Aquarius Codex Pro - AIOCR"
        WScript.Quit 1
    End If
    MsgBox "Nie znaleziono dzialajacego Pythona 3." & vbCrLf & _
           "Zainstaluj Python 3.12 albo sprawdz folder venv / .venv.", _
           vbCritical, "Aquarius Codex Pro - AIOCR"
    WScript.Quit 1
End If

argsStr = ""
For i = 0 To WScript.Arguments.Count - 1
    argsStr = argsStr & " """ & WScript.Arguments(i) & """"
Next

shell.CurrentDirectory = scriptDir
logFile = fso.BuildPath(shell.ExpandEnvironmentStrings("%TEMP%"), "acx_aiocr_" & fso.GetTempName() & ".log")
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
        MsgBox "Blad uruchomienia AIOCR (kod " & exitCode & "):" & vbCrLf & vbCrLf & Left(errText, 1200), _
               vbCritical, "Aquarius Codex Pro - AIOCR"
    Else
        MsgBox "AIOCR zakonczyl sie kodem " & exitCode & " (brak komunikatu bledu).", _
               vbCritical, "Aquarius Codex Pro - AIOCR"
    End If
End If

On Error Resume Next
If fso.FileExists(logFile) Then fso.DeleteFile logFile, True
On Error GoTo 0

Function FindWorkingPython(fsoObj, shellObj, baseDir, requireDeps)
    Dim parentDir, candidates(7), idx, cand, pathCheck
    parentDir = fsoObj.GetParentFolderName(baseDir)
    candidates(0) = parentDir & "\venv\Scripts\python.exe"
    candidates(1) = parentDir & "\.venv\Scripts\python.exe"
    candidates(2) = baseDir & "\venv\Scripts\python.exe"
    candidates(3) = baseDir & "\.venv\Scripts\python.exe"
    candidates(4) = baseDir & "\python\python.exe"
    candidates(5) = "py -3.12"
    candidates(6) = "py -3"
    candidates(7) = "python"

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
        checkCode = "import webview, numpy, PIL"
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
