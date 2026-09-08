Option Explicit

Dim shell, fileSystem, scriptDirectory, taskScript, command
Set shell = CreateObject("WScript.Shell")
Set fileSystem = CreateObject("Scripting.FileSystemObject")

scriptDirectory = fileSystem.GetParentFolderName(WScript.ScriptFullName)
taskScript = fileSystem.BuildPath(scriptDirectory, "mcp_autostart_task.ps1")
command = "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & taskScript & """"

' Window style 0 starts PowerShell without creating a visible console window.
shell.Run command, 0, False
