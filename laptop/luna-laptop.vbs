' Starts luna-laptop.ps1 with no window at all (PowerShell's own -WindowStyle Hidden still flashes/keeps a window).
CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""C:\Users\YOU\luna-laptop.ps1""", 0, False
