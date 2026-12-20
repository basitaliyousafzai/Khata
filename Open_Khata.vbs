' One-click launcher for Khata App (runs silently in background and opens browser)
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = appDir

venvPythonW = appDir & "\.venv\Scripts\pythonw.exe"
depsMarker = appDir & "\.venv\.deps_installed"

If fso.FileExists(venvPythonW) And fso.FileExists(depsMarker) Then
    ' Start server silently in background (it opens the browser automatically when ready)
    shell.Run """" & venvPythonW & """ """ & appDir & "\run_server.py""", 0, False
Else
    ' First-time setup: show window so user sees package installation progress
    shell.Run """" & appDir & "\start_khata.bat""", 1, False
End If
