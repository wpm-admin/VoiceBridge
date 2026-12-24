Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = root & "\.venv\Scripts\pythonw.exe"
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = root
shell.Run """" & pyw & """ -m voicebridge", 0, False
