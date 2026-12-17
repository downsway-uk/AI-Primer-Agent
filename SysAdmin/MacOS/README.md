# SysAdmin - macOS Targets

Template workspace for remote diagnostics and repair of macOS computers over built-in Remote Login (SSH).

## Target Quick Reference (On macOS Target)
1. Enable SSH: **System Settings -> General -> Sharing -> Remote Login** -> ON (`Only these users`; enable **Allow full disk access for remote users** if system logs are needed).
2. If `ping` or SSH times out: **System Settings -> Network -> Firewall -> Options** -> turn **Enable stealth mode** OFF and ensure **Automatically allow built-in software to receive incoming connections** is ON.
3. Initial password login from Windows (bypassing `BatchMode yes`):

       ssh -o BatchMode=no <mac-user>@<mac-ip>

4. Turn SSH OFF after the session by flipping **Remote Login** OFF in System Settings.