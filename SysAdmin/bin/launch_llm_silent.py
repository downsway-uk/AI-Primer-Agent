"""Silent/minimized launcher for auto-started Local LLM Servers (run via pythonw.exe).
Lets Tauri/Electron WebView2 finish initializing before minimizing the window."""

from __future__ import annotations

import ctypes
import socket
import subprocess
import sys
import time
from pathlib import Path

SW_MINIMIZE = 6
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _port_open(port: int) -> bool:
    if port <= 0:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


def _minimize_pid_windows(target_pid: int) -> bool:
    user32 = ctypes.windll.user32
    found = False

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lp):
        nonlocal found
        if user32.IsWindowVisible(hwnd):
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == target_pid:
                user32.ShowWindow(hwnd, SW_MINIMIZE)
                found = True
        return True

    user32.EnumWindows(cb, 0)
    return found


def main() -> int:
    if len(sys.argv) < 3:
        return 1
    item_id, exe = sys.argv[1], sys.argv[2]
    port = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 0
    exe_path = Path(exe)
    if not exe_path.is_file():
        return 1

    if item_id == "openwebui":
        subprocess.Popen([exe, "serve"], creationflags=CREATE_NO_WINDOW)
        return 0

    proc = subprocess.Popen([exe], cwd=str(exe_path.parent))

    # Wait briefly for WebView2 / Local API Server to initialize before minimizing
    deadline = time.time() + 12.0
    min_wait = time.time() + 4.0
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if _port_open(port) or time.time() >= min_wait:
            if _minimize_pid_windows(proc.pid):
                time.sleep(1.0)
                _minimize_pid_windows(proc.pid)
                break
        time.sleep(0.4)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

