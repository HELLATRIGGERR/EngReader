Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = dir
pythonw = dir & "\.venv\Scripts\pythonw.exe"
If fso.FileExists(pythonw) Then
    shell.Run """" & pythonw & """ """ & dir & "\desktop.py""", 0, False
Else
    shell.Run "cmd /c """ & dir & "\start.bat""", 1, False
End If
