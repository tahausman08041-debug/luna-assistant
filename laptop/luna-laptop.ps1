# Luna's laptop helper (2026-12-15). Every 3 seconds it tells Luna (Orange Pi 192.168.1.202) how long the laptop has
# been idle and its battery, and does what Luna answers, only from this fixed list:
#   lock            -> Windows lock screen
#   open <https url> -> opens that web page (only http/https addresses)
#   mute / unmute   -> laptop sound off / on
# Only talks to the Orange Pi; nothing listens on this laptop. Started at logon by luna-laptop.vbs (Startup folder).
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class LunaIdle {
    [StructLayout(LayoutKind.Sequential)] struct LII { public uint cbSize; public uint dwTime; }
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LII p);
    [DllImport("user32.dll")] public static extern bool LockWorkStation();
    public static uint Seconds() {
        LII l = new LII(); l.cbSize = (uint)Marshal.SizeOf(l);
        GetLastInputInfo(ref l);
        return ((uint)Environment.TickCount - l.dwTime) / 1000;
    }
}
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {
    int f(); int g(); int h(); int i(); int j(); int k(); int l(); int m(); int n2(); int o(); int p();
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, Guid pguidEventContext);
}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice { int Activate(ref Guid id, int clsCtx, IntPtr activationParams, [MarshalAs(UnmanagedType.IUnknown)] out object o); }
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator { int f(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject { }
public static class LunaSound {
    public static void Mute(bool on) {
        var e = (IMMDeviceEnumerator)(new MMDeviceEnumeratorComObject());
        IMMDevice dev; e.GetDefaultAudioEndpoint(0, 1, out dev);
        Guid iid = typeof(IAudioEndpointVolume).GUID; object o;
        dev.Activate(ref iid, 23, IntPtr.Zero, out o);
        ((IAudioEndpointVolume)o).SetMute(on, Guid.Empty);
    }
}
"@
$url = "http://192.168.1.202:5005/laptop"
$battery = ""; $lastBattery = [datetime]::MinValue
while ($true) {
    try {
        if (((Get-Date) - $lastBattery).TotalSeconds -gt 60) {
            $b = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($b) { $battery = "&battery=$($b.EstimatedChargeRemaining)&charging=$([int]($b.BatteryStatus -eq 2))" }
            $lastBattery = Get-Date
        }
        $idle = [LunaIdle]::Seconds()
        $answer = [string](Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri "$($url)?idle=$idle$battery").Content
        $answer = $answer.Trim()
        if ($answer -eq "lock") { [LunaIdle]::LockWorkStation() | Out-Null }
        elseif ($answer -eq "mute") { [LunaSound]::Mute($true) }
        elseif ($answer -eq "unmute") { [LunaSound]::Mute($false) }
        elseif ($answer -match '^open (https?://[^\s"]+)$') { Start-Process $Matches[1] }
    } catch { }
    Start-Sleep -Seconds 3
}
