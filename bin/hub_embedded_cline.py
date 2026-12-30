"""Win32 Embedded Cline CLI TUI Host for the Console Tab.

Embeds a real interactive `conhost.exe -- <node> <cline> --tui` terminal window inside a
Tkinter container frame using zero-dependency `ctypes.windll.user32` (`SetParent`,
`SetWindowLongW`, `SetWindowPos`). Falls back cleanly in headless test runs.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable

IS_WINDOWS = sys.platform == "win32"

GWL_STYLE = -16
GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8
GA_ROOT = 2

WS_VISIBLE = 0x10000000
WS_THICKFRAME = 0x00040000
WS_POPUP = 0x80000000
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_COMMAND = 0x0111
CONHOST_CMD_PASTE = 0xFFF1
CONHOST_CMD_COPY = 0xFFF2
WH_KEYBOARD_LL = 13
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_C = 0x43
VK_V = 0x56
STD_OUTPUT_HANDLE = -11
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
ENABLE_QUICK_EDIT_MODE = 0x0040
ENABLE_EXTENDED_FLAGS = 0x0080
TH32CS_SNAPPROCESS = 0x00000002


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.c_ulong),
        ("scanCode", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class _SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short), ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]


class _CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", _COORD),
        ("dwCursorPosition", _COORD),
        ("wAttributes", ctypes.c_ushort),
        ("srWindow", _SMALL_RECT),
        ("dwMaximumWindowSize", _COORD),
    ]


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_ulong),
        ("pt", _POINT),
    ]


_CONSOLE_ATTACH_LOCK = threading.Lock()

_INTERACTIVE_ENTER_PROMPT_RE = re.compile(
    r"(?:"
    r"\benter\s*:\s*(?:confirm|select|submit|save|continue|approve|allow|open|accept|ok|yes|create|update)\b"
    r"|\benter\s+to\s+(?:confirm|select|submit|save|continue|approve|allow|open|accept|create|update|retry|proceed|dismiss|close)\b"
    r"|\bpress\s+(?:enter|return)\b"
    r"|(?:↑/↓|\^/v|up/down)\s*(?:to\s+)?(?:navigate|select|choose|move)\b"
    r"|\besc(?:ape)?\s*(?::|\s+to)\s*(?:cancel|go\s+back|dismiss|exit|keep|close)\b"
    r"|\bspace\s*(?::|\s+to)\s*(?:toggle|select)\b"
    r"|\btab\s+to\s+switch\s+fields\b"
    r"|do\s+you\s+trust\s+the\s+files\s+in\s+this\s+folder"
    r"|yes,\s*i\s+trust\s+this\s+folder"
    r"|(?:\[\s*y\s*/\s*n\s*\]|\(\s*y\s*/\s*n\s*\))"
    r")",
    re.IGNORECASE,
)

_COMPOSER_FOOTER_RE = re.compile(
    r"(?:\bplan\b.{0,12}\bact\b.{0,12}\(tab\)|auto-approve\s+all\s+(?:enabled|disabled)\s*\(shift\+tab\))",
    re.IGNORECASE,
)

_COMPOSER_DIVIDER_RE = re.compile(r"^[─━═\-]{12,}$")


def _clean_console_lines(screen_text: str) -> list[str]:
    out: list[str] = []
    for raw in (screen_text or "").splitlines():
        ln = raw.rstrip(" \t\r█▓▒░").strip()
        if ln:
            out.append(ln)
    return out


def is_cline_awaiting_enter_response(screen_text: str) -> bool:
    """Return True when Cline's visible screen is prompting the user to confirm/select/answer with Enter."""
    lines = _clean_console_lines(screen_text)
    if not lines:
        return False
    tail_footer = "\n".join(lines[-8:])
    has_footer = bool(_COMPOSER_FOOTER_RE.search(tail_footer))
    if not has_footer:
        return bool(_INTERACTIVE_ENTER_PROMPT_RE.search("\n".join(lines[-14:])))
    # Footer is present: find the composer box dividers above the footer so older conversation history above
    # the composer never triggers a false positive, while active in-TUI modals/approvals/questions are caught.
    footer_idx = len(lines) - 1
    for i in range(len(lines) - 1, max(-1, len(lines) - 9), -1):
        if _COMPOSER_FOOTER_RE.search(lines[i]):
            footer_idx = i
            break
    dividers = [i for i in range(max(0, footer_idx - 16), footer_idx) if _COMPOSER_DIVIDER_RE.match(lines[i])]
    if len(dividers) >= 2:
        top_hr, bot_hr = dividers[-2], dividers[-1]
        box_inner = lines[top_hr + 1 : bot_hr]
        has_prompt_cursor = any(ln.startswith(("❯", "> ")) or ln == ">" for ln in box_inner)
        if has_prompt_cursor:
            check_lines = [ln for ln in lines[top_hr:] if not ln.startswith("❯")]
            return bool(_INTERACTIVE_ENTER_PROMPT_RE.search("\n".join(check_lines)))
    return bool(_INTERACTIVE_ENTER_PROMPT_RE.search("\n".join(lines[-10:])))


def is_cline_in_instruction_composer(screen_text: str) -> bool:
    """Return True ONLY when Cline is actively displaying its main instruction composer (not a trust/approval/question prompt)."""
    lines = _clean_console_lines(screen_text)
    if not lines:
        return False
    if is_cline_awaiting_enter_response(screen_text):
        return False
    tail_footer = "\n".join(lines[-8:])
    if not _COMPOSER_FOOTER_RE.search(tail_footer):
        return False
    tail_body = lines[-18:]
    if any(_COMPOSER_DIVIDER_RE.match(ln) or ln.startswith("❯") for ln in tail_body):
        return True
    return False


def decide_embedded_key_action(
    vk: int,
    w_param: int,
    *,
    ctrl: bool = False,
    alt: bool = False,
    shift: bool = False,
    enter_inserts_newline: bool = False,
    in_instruction_composer: bool = True,
) -> str | None:
    """Pure decision helper for foreground embedded console keyboard routing (directly unit-testable)."""
    is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
    is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)
    if not (is_down or is_up):
        return None
    if vk in (VK_C, VK_V) and ctrl and (not alt) and (not shift):
        if is_down:
            return "copy" if vk == VK_C else "paste"
        return "swallow"
    if vk == VK_RETURN and enter_inserts_newline and in_instruction_composer:
        if shift and (not ctrl) and (not alt):
            return "newline" if is_down else "swallow"
    return None


def _u32():
    u = ctypes.windll.user32
    if not getattr(u, "_hub_typed", False):
        u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        u.GetWindowThreadProcessId.restype = ctypes.c_ulong
        u.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u.GetAncestor.restype = ctypes.c_void_p
        u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
        u.GetWindowRect.restype = ctypes.c_bool
        u.IsWindow.argtypes = [ctypes.c_void_p]
        u.IsWindow.restype = ctypes.c_bool
        u.IsWindowVisible.argtypes = [ctypes.c_void_p]
        u.IsWindowVisible.restype = ctypes.c_bool
        u.IsIconic.argtypes = [ctypes.c_void_p]
        u.IsIconic.restype = ctypes.c_bool
        u.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.ShowWindow.restype = ctypes.c_bool
        u.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        u.SetForegroundWindow.restype = ctypes.c_bool
        u.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        u.SetWindowPos.restype = ctypes.c_bool
        u.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        u.PostMessageW.restype = ctypes.c_bool
        u.GetForegroundWindow.argtypes = []
        u.GetForegroundWindow.restype = ctypes.c_void_p
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        u.SetWindowsHookExW.restype = ctypes.c_void_p
        u.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        u.UnhookWindowsHookEx.restype = ctypes.c_bool
        u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t]
        u.CallNextHookEx.restype = ctypes.c_ssize_t
        u.GetMessageW.argtypes = [ctypes.POINTER(_MSG), ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
        u.GetMessageW.restype = ctypes.c_int
        u.TranslateMessage.argtypes = [ctypes.POINTER(_MSG)]
        u.TranslateMessage.restype = ctypes.c_bool
        u.DispatchMessageW.argtypes = [ctypes.POINTER(_MSG)]
        u.DispatchMessageW.restype = ctypes.c_ssize_t
        u.PostThreadMessageW.argtypes = [ctypes.c_ulong, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        u.PostThreadMessageW.restype = ctypes.c_bool
        if hasattr(u, "SetWindowLongPtrW"):
            u.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u._hub_typed = True
    return u


def _redact_screen_text(text: str) -> str:
    try:
        import hub_vault as _hv
        return _hv.redact_secrets(text)
    except Exception:
        return text


def _find_descendant_pids(root_pid: int) -> list[int]:
    """Return child/grandchild PIDs spawned under conhost.exe (AttachConsole requires a console client PID, NOT conhost's PID)."""
    if not IS_WINDOWS or int(root_pid or 0) <= 0:
        return []
    # Use a dedicated kernel32 handle so argtypes never collide with other modules mutating ctypes.windll.kernel32.
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32FirstW.restype = ctypes.c_int
    k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32NextW.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []
    pairs: list[tuple[int, int]] = []
    try:
        pe = _PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if k32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                pairs.append((int(pe.th32ProcessID), int(pe.th32ParentProcessID)))
                if not k32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        k32.CloseHandle(snap)
    out: list[int] = []
    frontier = {int(root_pid)}
    for _ in range(4):
        nxt = {pid for pid, ppid in pairs if ppid in frontier and pid not in frontier}
        if not nxt:
            break
        out.extend(sorted(nxt))
        frontier |= nxt
    return out


def _attach_console_for_tree(k32, pid: int, hwnd: int = 0, cached_pid_box: list[int] | None = None) -> bool:
    """Attach to a console owned by pid (trying cached client PID, then descendant client PIDs)."""
    if cached_pid_box and int(cached_pid_box[0] or 0) > 0:
        try:
            if k32.AttachConsole(ctypes.c_uint(int(cached_pid_box[0]))):
                return True
        except Exception:
            pass
        cached_pid_box[0] = 0
    cands: list[int] = _find_descendant_pids(pid)
    if hwnd:
        try:
            wpid = ctypes.c_ulong(0)
            _u32().GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(wpid))
            if int(wpid.value) > 0 and int(wpid.value) not in cands:
                cands.append(int(wpid.value))
        except Exception:
            pass
    if int(pid) not in cands:
        cands.append(int(pid))
    for cand in cands:
        try:
            if k32.AttachConsole(ctypes.c_uint(int(cand))):
                if cached_pid_box is not None:
                    cached_pid_box[0] = int(cand)
                return True
        except Exception:
            pass
    return False


def enable_console_quick_edit(pid: int, hwnd: int = 0) -> bool:
    """Enable QuickEdit mouse selection in the attached conhost.exe window so Ctrl+C / Ctrl+V copy & paste works cleanly."""
    if not IS_WINDOWS or int(pid or 0) <= 0:
        return False
    with _CONSOLE_ATTACH_LOCK:
        k32 = ctypes.windll.kernel32
        if int(k32.GetConsoleWindow() or 0) != 0:
            return False
        if not _attach_console_for_tree(k32, pid, hwnd):
            return False
        h_in = None
        try:
            k32.CreateFileW.restype = ctypes.c_void_p
            h_in = k32.CreateFileW(
                "CONIN$", ctypes.c_ulong(GENERIC_READ | GENERIC_WRITE),
                ctypes.c_ulong(FILE_SHARE_READ | FILE_SHARE_WRITE),
                None, ctypes.c_ulong(OPEN_EXISTING), ctypes.c_ulong(0), None,
            )
            if not h_in or int(h_in) in (-1, 0):
                return False
            mode = ctypes.c_ulong(0)
            if k32.GetConsoleMode(ctypes.c_void_p(h_in), ctypes.byref(mode)):
                new_mode = int(mode.value) | ENABLE_QUICK_EDIT_MODE | ENABLE_EXTENDED_FLAGS
                return bool(k32.SetConsoleMode(ctypes.c_void_p(h_in), ctypes.c_ulong(new_mode)))
            return False
        except Exception:
            return False
        finally:
            if h_in and int(h_in) not in (-1, 0):
                try:
                    k32.CloseHandle(ctypes.c_void_p(h_in))
                except Exception:
                    pass
            try:
                k32.FreeConsole()
            except Exception:
                pass


def capture_console_visible_tail(
    pid: int,
    hwnd: int = 0,
    *,
    max_lines: int = 24,
    cached_pid_box: list[int] | None = None,
) -> str | None:
    """Fast (<1ms) visible-viewport tail reader for live Cline prompt-state detection (returns None if unreadable)."""
    if not IS_WINDOWS or int(pid or 0) <= 0:
        return None
    with _CONSOLE_ATTACH_LOCK:
        k32 = ctypes.windll.kernel32
        if int(k32.GetConsoleWindow() or 0) != 0:
            return None
        if not _attach_console_for_tree(k32, pid, hwnd, cached_pid_box=cached_pid_box):
            return None
        h_out = None
        close_out = False
        try:
            k32.CreateFileW.restype = ctypes.c_void_p
            h_out = k32.CreateFileW(
                "CONOUT$", ctypes.c_ulong(GENERIC_READ),
                ctypes.c_ulong(FILE_SHARE_READ | FILE_SHARE_WRITE),
                None, ctypes.c_ulong(OPEN_EXISTING), ctypes.c_ulong(0), None,
            )
            if h_out and int(h_out) not in (-1, 0):
                close_out = True
            else:
                h_out = k32.GetStdHandle(ctypes.c_int(STD_OUTPUT_HANDLE))
                if not h_out or int(h_out) in (-1, 0):
                    return None
            csbi = _CONSOLE_SCREEN_BUFFER_INFO()
            if not k32.GetConsoleScreenBufferInfo(ctypes.c_void_p(h_out), ctypes.byref(csbi)):
                return None
            cols = max(1, int(csbi.dwSize.X))
            win_top = max(0, int(csbi.srWindow.Top))
            win_bot = min(int(csbi.dwSize.Y) - 1, max(int(csbi.srWindow.Bottom), int(csbi.dwCursorPosition.Y)))
            start_row = max(win_top, win_bot - max(8, int(max_lines)) + 1)
            lines: list[str] = []
            buf = ctypes.create_unicode_buffer(cols + 2)
            n_read = ctypes.c_ulong(0)
            for row in range(start_row, win_bot + 1):
                coord_val = (int(row) << 16)
                ok = k32.ReadConsoleOutputCharacterW(
                    ctypes.c_void_p(h_out), buf, ctypes.c_ulong(cols), ctypes.c_uint(coord_val), ctypes.byref(n_read),
                )
                if ok:
                    lines.append(buf.value[: int(n_read.value)].rstrip())
            while lines and not lines[-1].strip():
                lines.pop()
            while lines and not lines[0].strip():
                lines.pop(0)
            return "\n".join(lines)
        except Exception:
            return None
        finally:
            if close_out and h_out and int(h_out) not in (-1, 0):
                try:
                    k32.CloseHandle(ctypes.c_void_p(h_out))
                except Exception:
                    pass
            try:
                k32.FreeConsole()
            except Exception:
                pass


def capture_console_screen_text(pid: int, hwnd: int = 0) -> str:
    """Capture the visible + scrollback text from a Windows conhost.exe tree via descendant AttachConsole + CONOUT$."""
    if not IS_WINDOWS or int(pid or 0) <= 0:
        return ""
    with _CONSOLE_ATTACH_LOCK:
        k32 = ctypes.windll.kernel32
        # Skip in-process AttachConsole if current process already has its own console (dev python.exe CLI);
        # frozen --noconsole EXE / pythonw.exe has GetConsoleWindow() == 0 so direct attach is instant & safe.
        if int(k32.GetConsoleWindow() or 0) != 0:
            return ""
        if not _attach_console_for_tree(k32, pid, hwnd):
            return ""
        h_out = None
        close_out = False
        try:
            k32.CreateFileW.restype = ctypes.c_void_p
            h_out = k32.CreateFileW(
                "CONOUT$", ctypes.c_ulong(GENERIC_READ),
                ctypes.c_ulong(FILE_SHARE_READ | FILE_SHARE_WRITE),
                None, ctypes.c_ulong(OPEN_EXISTING), ctypes.c_ulong(0), None,
            )
            if h_out and int(h_out) not in (-1, 0):
                close_out = True
            else:
                h_out = k32.GetStdHandle(ctypes.c_int(STD_OUTPUT_HANDLE))
                if not h_out or int(h_out) in (-1, 0):
                    return ""
            csbi = _CONSOLE_SCREEN_BUFFER_INFO()
            if not k32.GetConsoleScreenBufferInfo(ctypes.c_void_p(h_out), ctypes.byref(csbi)):
                return ""
            cols = max(1, int(csbi.dwSize.X))
            max_row = min(int(csbi.dwSize.Y) - 1, max(int(csbi.dwCursorPosition.Y), int(csbi.srWindow.Bottom)) + 2)
            start_row = max(0, max_row - 2500)
            lines: list[str] = []
            buf = ctypes.create_unicode_buffer(cols + 2)
            n_read = ctypes.c_ulong(0)
            for row in range(start_row, max_row + 1):
                coord_val = (int(row) << 16)
                ok = k32.ReadConsoleOutputCharacterW(
                    ctypes.c_void_p(h_out), buf, ctypes.c_ulong(cols), ctypes.c_uint(coord_val), ctypes.byref(n_read),
                )
                if ok:
                    lines.append(buf.value[: int(n_read.value)].rstrip())
            while lines and not lines[-1].strip():
                lines.pop()
            while lines and not lines[0].strip():
                lines.pop(0)
            return "\n".join(lines)
        except Exception:
            return ""
        finally:
            if close_out and h_out and int(h_out) not in (-1, 0):
                try:
                    k32.CloseHandle(ctypes.c_void_p(h_out))
                except Exception:
                    pass
            try:
                k32.FreeConsole()
            except Exception:
                pass


def _get_wlong(hwnd: int, idx: int) -> int:
    u = _u32()
    return int(getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)(hwnd, idx))


def _set_wlong(hwnd: int, idx: int, val: int) -> int:
    u = _u32()
    return int(getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)(hwnd, idx, val))


def _find_window_for_pids(target_pids: set[int]) -> int:
    """Find a ConsoleWindowClass (or owned top-level) window for target_pids, even while still SW_HIDE."""
    if not IS_WINDOWS or not target_pids:
        return 0
    u = _u32()
    found = [0]
    buf = ctypes.create_unicode_buffer(128)

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd, _lp):
        pid = ctypes.c_ulong(0)
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) in target_pids and u.IsWindow(hwnd):
            u.GetClassNameW(hwnd, buf, 128)
            if buf.value == "ConsoleWindowClass" or u.IsWindowVisible(hwnd):
                found[0] = int(hwnd)
                return False
        return True

    u.EnumWindows(_cb, 0)
    return found[0]


def _g32():
    return ctypes.windll.gdi32


def compute_overlay_geometry(vis_w: int, vis_h: int, min_autoscale_width: int = 0) -> dict[str, int | bool]:
    """Compute target child window size and partial-clipping state for an embedded console pane.

    When vis_w >= min_autoscale_width, the window autoscales to vis_w with no clipping.
    When 8 <= vis_w < min_autoscale_width, the window holds its minimum autoscale width
    and clips cleanly to vis_w so dragging the slider partially hides the pane without mangling text.
    """
    vw, vh = max(0, int(vis_w)), max(0, int(vis_h))
    if vw < 8 or vh < 24:
        return {"visible": False, "win_w": 0, "win_h": 0, "clip_w": 0, "clipped": False}
    min_w = max(0, int(min_autoscale_width or 0))
    win_w = max(vw, min_w) if min_w > 0 else max(120, vw)
    clipped = (min_w > 0) and (vw < win_w)
    return {"visible": True, "win_w": win_w, "win_h": max(40, vh), "clip_w": (vw if clipped else 0), "clipped": clipped}


def _list_console_hwnds() -> set[int]:
    """List all ConsoleWindowClass HWNDs (visible OR hidden) so newly spawned SW_HIDE consoles are detected cleanly."""
    if not IS_WINDOWS:
        return set()
    u = _u32()
    out: set[int] = set()
    buf = ctypes.create_unicode_buffer(128)

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd, _lp):
        if u.IsWindow(hwnd):
            u.GetClassNameW(hwnd, buf, 128)
            if buf.value == "ConsoleWindowClass":
                out.add(int(hwnd))
        return True

    u.EnumWindows(_cb, 0)
    return out


_CLINE_TUI_ERR_BULLET_RE = re.compile(
    r"^\s*[\*\u2022\u2716\u2715\u2717\u274c]\s+"
    r"((?:Error|API Request Failed|Request failed|Connection error|Fatal error|Unhandled error|Provider error)\s*[:\-].+)$",
    re.I,
)
_CLINE_TUI_ERR_PLAIN_RE = re.compile(
    r"^\s*(Error:\s*(?:model\s+'.+?'\s+not found|fetch failed|ECONNREFUSED|ECONNRESET|ETIMEDOUT|"
    r"401|403|404|429|500|502|503|504|Invalid API|Rate limit|Context (?:length|limit)).+)$",
    re.I,
)
_CLINE_DIFF_LINE_RE = re.compile(r"^\s*\d+\s+[+\-|]\s+")
_CLINE_PROMPT_RULE_RE = re.compile(r"^\s*[\u2500\u2501\-]{20,}\s*$")


def extract_cline_console_errors(screen_text: str) -> list[str]:
    """Extract Cline TUI error banner lines (e.g. '* Error: model ... not found') above the composer prompt box."""
    if not screen_text:
        return []
    raw_lines = str(screen_text).splitlines()
    # Stop before the bottom composer divider ('────' + '❯ Ask anything...' / '❯ Plan something...')
    cut = len(raw_lines)
    for idx in range(len(raw_lines) - 1, -1, -1):
        if _CLINE_PROMPT_RULE_RE.match(raw_lines[idx]):
            tail_join = "\n".join(raw_lines[idx:idx + 4])
            if "\u276f" in tail_join or "Ask anything" in tail_join or "Plan something" in tail_join or "Plan" in tail_join:
                cut = idx
                break
    found: list[str] = []
    for ln in raw_lines[:cut]:
        if _CLINE_DIFF_LINE_RE.match(ln):
            continue
        m = _CLINE_TUI_ERR_BULLET_RE.match(ln) or _CLINE_TUI_ERR_PLAIN_RE.match(ln)
        if m:
            msg = re.sub(r"\s+", " ", m.group(1)).strip()
            if msg:
                found.append(msg)
    return found


class EmbeddedClineHost(tk.Frame):
    """Tkinter frame hosting an embedded interactive Cline TUI window with Pop-Out / Re-Embed / Restart."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        command_builder: Callable[[str, str | None], list[str] | None],
        on_status: Callable[[str], None] | None = None,
        hover_binder: Callable[[tk.Misc, str], None] | None = None,
        logs_dir_provider: Callable[[], Path] | None = None,
        root_logs_dir_provider: Callable[[], Path] | None = None,
        context_provider: Callable[[], dict[str, str]] | None = None,
        headless: bool = False,
        min_autoscale_width: int = 0,
        placeholder_text: str = "",
        enable_capture: bool = True,
        enter_inserts_newline: bool = False,
        on_console_error: Callable[[str, str], None] | None = None,
    ) -> None:
        super().__init__(parent, bg="#1e1e1e")
        self._cmd_builder = command_builder
        self._on_status = on_status or (lambda _m: None)
        self._on_console_error = on_console_error
        self._hover = hover_binder
        self._logs_dir_provider = logs_dir_provider
        self._root_logs_dir_provider = root_logs_dir_provider
        self._context_provider = context_provider
        self._headless = headless
        self._min_autoscale_width: int = max(0, int(min_autoscale_width or 0))
        self._enable_capture: bool = bool(enable_capture)
        self._enter_inserts_newline: bool = bool(enter_inserts_newline)
        self._cline_in_instruction_composer: bool = False
        self._console_error_counts: dict[str, int] = {}
        self._console_error_baseline_done: bool = False
        self._composer_poll_stop = threading.Event()
        self._composer_poll_thread: threading.Thread | None = None
        self._console_client_pid: list[int] = [0]
        self._was_clipped: bool = False
        self._proc: subprocess.Popen | None = None
        self._child_hwnd: int = 0
        self._orig_style: int = WS_OVERLAPPEDWINDOW
        self._orig_exstyle: int = WS_EX_APPWINDOW
        self._is_embedded: bool = False
        self._last_rect: tuple[int, int, int, int, bool] | None = None
        self._sync_job: str | None = None
        self._top_bound: bool = False
        self._cwd: str = ""
        self._conv_id: str | None = None
        self._launch_gen: int = 0
        self._attach_q: queue.Queue = queue.Queue()
        self._poll_job: str | None = None
        self._enter_was_down: bool = False
        self._capture_gen: int = 0
        self._active_log_path: Path | None = None
        self._exchange_records: list[dict] = []
        self._capture_lock = threading.Lock()
        self._kbd_hook_handle: int = 0
        self._kbd_hook_proc: Any = None
        self._kbd_hook_thread: threading.Thread | None = None
        self._kbd_hook_tid: int = 0
        self._pending_capture_reason: str = ""
        self.status_var = tk.StringVar(value="Embedded Cline Console (ready)")

        self.host_frame = tk.Frame(self, bg="#111111", takefocus=1)
        self.host_frame.pack(fill="both", expand=True)
        self.placeholder_lbl = tk.Label(
            self.host_frame,
            text=placeholder_text or "Embedded Cline interactive terminal will attach here when Cline is started.",
            bg="#111111", fg="#d0d0d0", font=("Consolas", 9),
        )
        self.placeholder_lbl.place(relx=0.5, rely=0.5, anchor="center")

        self.host_frame.bind("<Configure>", lambda _e: self._sync_overlay())
        self.host_frame.bind("<Map>", lambda _e: self._sync_overlay())
        self.host_frame.bind("<Unmap>", lambda _e: self._sync_overlay())
        self.host_frame.bind("<Button-1>", lambda _e: self.focus_child())

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _start_posix_pty(self, cwd: str, conv_id: str | None = None) -> bool:
        """Pure-stdlib POSIX PTY terminal fallback for macOS & Linux."""
        args = self._cmd_builder(cwd, conv_id)
        if not args:
            self.status_var.set("CLI tool not installed — install via install.sh or Software setup.")
            return False
        try:
            import pty
            import select
        except Exception:
            self.status_var.set("POSIX PTY unavailable on this Python build.")
            return False
        work_dir = cwd if (cwd and Path(cwd).is_dir()) else str(Path.home())
        try:
            import hub_paths as _hp
            cline_home = _hp.ensure_portable_cline_home()
            env = _hp.clean_subprocess_env({"CLINE_DIR": str(cline_home), "TERM": "xterm-256color"})
        except Exception:
            env = dict(os.environ, TERM="xterm-256color")
        master_fd, slave_fd = pty.openpty()
        try:
            self._proc = subprocess.Popen(
                args, cwd=work_dir, env=env,
                stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
                close_fds=True, start_new_session=True,
            )
        except Exception as ex:
            os.close(master_fd)
            os.close(slave_fd)
            self.status_var.set(f"Failed to launch CLI: {ex}")
            return False
        os.close(slave_fd)
        self._posix_master_fd = master_fd
        self._is_embedded = True
        try:
            self.placeholder_lbl.place_forget()
        except tk.TclError:
            pass
        if getattr(self, "_posix_text", None) is None or not self._posix_text.winfo_exists():
            from tkinter import scrolledtext
            self._posix_text = scrolledtext.ScrolledText(
                self.host_frame, bg="#0d1117", fg="#e6edf3", insertbackground="#58a6ff",
                font=("Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono", 11),
                borderwidth=0, highlightthickness=0, wrap="word",
            )
            self._posix_text.pack(fill="both", expand=True)
            self._posix_text.bind("<Key>", self._on_posix_key)
        else:
            self._posix_text.delete("1.0", "end")
        ansi_re = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")
        q_out: queue.Queue[str] = queue.Queue()
        self._posix_q = q_out

        def _reader(fd: int) -> None:
            while True:
                try:
                    r, _, _ = select.select([fd], [], [], 0.25)
                    if not r:
                        if self._proc is None or self._proc.poll() is not None:
                            break
                        continue
                    data = os.read(fd, 4096)
                    if not data:
                        break
                    clean_s = ansi_re.sub("", data.decode("utf-8", errors="replace")).replace("\r\n", "\n").replace("\r", "\n")
                    q_out.put(clean_s)
                except OSError:
                    break

        threading.Thread(target=_reader, args=(master_fd,), daemon=True).start()

        def _drain() -> None:
            if not self.winfo_exists() or getattr(self, "_posix_text", None) is None:
                return
            chunks: list[str] = []
            while True:
                try:
                    chunks.append(q_out.get_nowait())
                except queue.Empty:
                    break
            if chunks:
                try:
                    self._posix_text.insert("end", "".join(chunks))
                    self._posix_text.see("end")
                except tk.TclError:
                    return
            if self._posix_master_fd is not None:
                try:
                    self.after(60, _drain)
                except tk.TclError:
                    pass

        self.after(60, _drain)
        self.status_var.set(f"Embedded CLI running ({Path(work_dir).name})")
        return True

    def _on_posix_key(self, event: tk.Event) -> str | None:
        fd = getattr(self, "_posix_master_fd", None)
        if fd is None:
            return None
        ch = event.char or ""
        if event.keysym in ("Return", "KP_Enter"):
            ch = "\r"
        elif event.keysym == "BackSpace":
            ch = "\x7f"
        elif event.keysym == "Tab":
            ch = "\t"
        elif event.keysym == "Escape":
            ch = "\x1b"
        if ch:
            try:
                os.write(int(fd), ch.encode("utf-8", errors="ignore"))
            except OSError:
                pass
            return "break"
        return None

    def start(self, cwd: str, conv_id: str | None = None, *, force_restart: bool = False) -> bool:
        self._cwd, self._conv_id = cwd, conv_id
        self._console_error_counts.clear()
        self._console_error_baseline_done = False
        if self._headless:
            self.status_var.set(f"Embedded Cline ready (cwd: {Path(cwd).name if cwd else 'default'})")
            return False
        if not IS_WINDOWS:
            if self.is_running and not force_restart:
                return True
            self.stop()
            return self._start_posix_pty(cwd, conv_id)
        if self.is_running and not force_restart:
            self._sync_child_size()
            return True
        self.stop()
        args = self._cmd_builder(cwd, conv_id)
        if not args:
            self.status_var.set("Cline CLI not installed — install Cline in System Admin -> Software.")
            return False
        conhost = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "conhost.exe"
        launch_cmd = ([str(conhost)] + args) if conhost.is_file() else args
        work_dir = cwd if (cwd and Path(cwd).is_dir()) else str(Path.home())
        before_hwnds = _list_console_hwnds()
        self._launch_gen += 1
        gen = self._launch_gen
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = SW_HIDE
        try:
            import hub_paths as _hp
            cline_home = _hp.ensure_portable_cline_home()
            env = _hp.clean_subprocess_env({"CLINE_DIR": str(cline_home)})
            dll_ctx = _hp.isolated_child_dll_dir()
        except Exception:
            from contextlib import nullcontext
            env = os.environ.copy()
            dll_ctx = nullcontext()
        try:
            with dll_ctx:
                self._proc = subprocess.Popen(
                    launch_cmd, cwd=work_dir, env=env, startupinfo=si,
                    close_fds=True,
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10),
                )
        except Exception as ex:
            self.status_var.set(f"Failed to launch Cline: {ex}")
            self._on_status(f"Embedded Cline launch error: {ex}")
            return False
        self.status_var.set("Starting embedded Cline TUI...")
        pid = int(self._proc.pid)

        def _watcher():
            deadline = time.time() + 8.0
            hwnd = 0
            while time.time() < deadline and gen == self._launch_gen:
                hwnd = _find_window_for_pids({pid})
                if not hwnd:
                    diff = _list_console_hwnds() - before_hwnds
                    if diff:
                        hwnd = next(iter(diff))
                if hwnd:
                    break
                time.sleep(0.08)
            if hwnd and gen == self._launch_gen:
                self._attach_q.put((gen, "attach", hwnd))
            elif gen == self._launch_gen:
                self._attach_q.put((gen, "timeout", 0))

        threading.Thread(target=_watcher, daemon=True).start()
        self._schedule_attach_poll()
        return True

    def _schedule_attach_poll(self) -> None:
        if self._poll_job is not None:
            return

        def _poll():
            self._poll_job = None
            keep = False
            while True:
                try:
                    gen, kind, hwnd = self._attach_q.get_nowait()
                except queue.Empty:
                    break
                if gen != self._launch_gen:
                    continue
                if kind == "attach" and hwnd:
                    self._attach_hwnd(hwnd)
                    return
                if kind == "timeout":
                    self.status_var.set("Cline launched (click Re-Embed if floating)")
                    return
            if self.is_running and not self._is_embedded:
                keep = True
            if keep:
                try:
                    self._poll_job = self.after(60, _poll)
                except tk.TclError:
                    pass

        try:
            self._poll_job = self.after(60, _poll)
        except tk.TclError:
            pass


    def _bind_toplevel_hooks(self) -> None:
        if self._top_bound:
            return
        try:
            top = self.winfo_toplevel()
            top.bind("<Configure>", lambda _e: self._sync_overlay(), add="+")
            top.bind("<Unmap>", lambda _e: self._sync_overlay(), add="+")
            top.bind("<Map>", lambda _e: self._sync_overlay(), add="+")
            self._top_bound = True
        except Exception:
            pass

    def _start_sync_loop(self) -> None:
        if self._sync_job is not None:
            return

        def _tick():
            self._sync_job = None
            if not self._is_embedded or not self._child_hwnd:
                return
            self._sync_overlay()
            if self._enable_capture:
                pend = self._pending_capture_reason
                if pend:
                    self._pending_capture_reason = ""
                    self.trigger_capture_session(reason=pend)
                if not self._enter_inserts_newline:
                    self._poll_enter_key()
            try:
                self._sync_job = self.after(80, _tick)
            except tk.TclError:
                pass

        try:
            self._sync_job = self.after(80, _tick)
        except tk.TclError:
            pass

    def _start_composer_state_poller(self) -> None:
        """Sample visible Cline viewport in background (~180ms) so WH_KEYBOARD_LL knows whether Cline is in its composer or prompting for Enter."""
        if not IS_WINDOWS or self._headless or not self._enter_inserts_newline:
            return
        self._stop_composer_state_poller()
        self._composer_poll_stop.clear()
        self._console_client_pid[0] = 0
        self._cline_in_instruction_composer = False

        def _worker() -> None:
            while not self._composer_poll_stop.wait(0.18):
                if not self._is_embedded or not self._child_hwnd or not self._enter_inserts_newline:
                    self._cline_in_instruction_composer = False
                    continue
                proc = self._proc
                if proc is None or proc.poll() is not None:
                    self._cline_in_instruction_composer = False
                    break
                try:
                    tail = capture_console_visible_tail(
                        int(proc.pid),
                        int(self._child_hwnd),
                        max_lines=24,
                        cached_pid_box=self._console_client_pid,
                    )
                    if tail is not None:
                        self._cline_in_instruction_composer = is_cline_in_instruction_composer(tail)
                        self._scan_console_errors(
                            tail,
                            log_path=str(self._active_log_path or ""),
                            is_baseline=(not self._console_error_baseline_done),
                        )
                except Exception:
                    pass

        th = threading.Thread(target=_worker, name="cline-composer-poll", daemon=True)
        self._composer_poll_thread = th
        th.start()

    def _stop_composer_state_poller(self) -> None:
        self._composer_poll_stop.set()
        self._cline_in_instruction_composer = False
        self._console_client_pid[0] = 0
        self._composer_poll_thread = None

    def _install_clipboard_key_hook(self) -> None:
        """Install foreground-only WH_KEYBOARD_LL hook on its own dedicated Win32 message thread (immune to Tk stalls)."""
        if not IS_WINDOWS or self._headless or self._kbd_hook_handle or (self._kbd_hook_thread is not None and self._kbd_hook_thread.is_alive()):
            return
        u = _u32()
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        k32.GetModuleHandleW.restype = ctypes.c_void_p
        k32.GetCurrentThreadId.argtypes = []
        k32.GetCurrentThreadId.restype = ctypes.c_ulong
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)
        ready_ev = threading.Event()

        def _hook_worker() -> None:
            tid = int(k32.GetCurrentThreadId() or 0)
            self._kbd_hook_tid = tid
            hook_h = [0]
            swallowed_enter_down = [False]

            def _proc(n_code: int, w_param: int, l_param: int) -> int:
                if n_code == 0 and self._is_embedded and self._child_hwnd:
                    try:
                        fg = int(u.GetForegroundWindow() or 0)
                        if fg == int(self._child_hwnd):
                            kb = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                            vk_i = int(kb.vkCode)
                            wp_i = int(w_param)
                            if vk_i == VK_RETURN and wp_i in (WM_KEYUP, WM_SYSKEYUP):
                                if swallowed_enter_down[0]:
                                    swallowed_enter_down[0] = False
                                    return 1
                                return int(u.CallNextHookEx(hook_h[0], n_code, w_param, l_param))
                            act = decide_embedded_key_action(
                                vk_i,
                                wp_i,
                                ctrl=bool(int(u.GetAsyncKeyState(VK_CONTROL)) & 0x8000),
                                alt=bool(int(u.GetAsyncKeyState(VK_MENU)) & 0x8000),
                                shift=bool(int(u.GetAsyncKeyState(VK_SHIFT)) & 0x8000),
                                enter_inserts_newline=bool(self._enter_inserts_newline),
                                in_instruction_composer=bool(self._cline_in_instruction_composer),
                            )
                            if act == "copy":
                                u.PostMessageW(self._child_hwnd, WM_COMMAND, CONHOST_CMD_COPY, 0)
                                return 1
                            if act == "paste":
                                u.PostMessageW(self._child_hwnd, WM_COMMAND, CONHOST_CMD_PASTE, 0)
                                return 1
                            if act == "newline":
                                swallowed_enter_down[0] = True
                                u.PostMessageW(self._child_hwnd, WM_CHAR, 0x0A, 0x00000001)
                                return 1
                            if act == "submit":
                                swallowed_enter_down[0] = True
                                u.PostMessageW(self._child_hwnd, WM_KEYDOWN, VK_RETURN, 0x001C0001)
                                u.PostMessageW(self._child_hwnd, WM_KEYUP, VK_RETURN, 0xC01C0001)
                                self._pending_capture_reason = "ctrl_enter"
                                return 1
                            if act == "swallow":
                                return 1
                            if vk_i == VK_RETURN and wp_i in (WM_KEYDOWN, WM_SYSKEYDOWN):
                                swallowed_enter_down[0] = False
                                if self._enable_capture:
                                    self._pending_capture_reason = "enter"
                    except Exception:
                        pass
                return int(u.CallNextHookEx(hook_h[0], n_code, w_param, l_param))

            cb_ref = HOOKPROC(_proc)
            self._kbd_hook_proc = cb_ref
            hmod = k32.GetModuleHandleW(None)
            h_val = u.SetWindowsHookExW(WH_KEYBOARD_LL, cb_ref, hmod, 0)
            if not h_val:
                h_val = u.SetWindowsHookExW(WH_KEYBOARD_LL, cb_ref, None, 0)
            hook_h[0] = int(h_val or 0)
            self._kbd_hook_handle = hook_h[0]
            ready_ev.set()
            if not hook_h[0]:
                self._kbd_hook_tid = 0
                return
            msg = _MSG()
            try:
                while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    u.TranslateMessage(ctypes.byref(msg))
                    u.DispatchMessageW(ctypes.byref(msg))
            except Exception:
                pass
            finally:
                try:
                    u.UnhookWindowsHookEx(ctypes.c_void_p(hook_h[0]))
                except Exception:
                    pass
                self._kbd_hook_handle = 0
                self._kbd_hook_tid = 0
                self._kbd_hook_proc = None

        th = threading.Thread(target=_hook_worker, name="cline-kbd-hook", daemon=True)
        self._kbd_hook_thread = th
        th.start()
        ready_ev.wait(timeout=1.0)

    def _uninstall_clipboard_key_hook(self) -> None:
        if IS_WINDOWS:
            tid = int(getattr(self, "_kbd_hook_tid", 0) or 0)
            th = getattr(self, "_kbd_hook_thread", None)
            if tid:
                try:
                    _u32().PostThreadMessageW(tid, WM_QUIT, 0, 0)
                except Exception:
                    pass
            if th is not None and th.is_alive():
                try:
                    th.join(timeout=0.5)
                except Exception:
                    pass
            if self._kbd_hook_handle:
                try:
                    _u32().UnhookWindowsHookEx(ctypes.c_void_p(self._kbd_hook_handle))
                except Exception:
                    pass
        self._kbd_hook_handle = 0
        self._kbd_hook_tid = 0
        self._kbd_hook_proc = None
        self._kbd_hook_thread = None

    def copy_selection(self) -> bool:
        """Send native Edit -> Copy to the embedded Cline console (never kills Cline)."""
        if not IS_WINDOWS or self._headless or not self._is_embedded or not self._child_hwnd:
            return False
        try:
            return bool(_u32().PostMessageW(self._child_hwnd, WM_COMMAND, CONHOST_CMD_COPY, 0))
        except Exception:
            return False

    def paste_clipboard(self) -> bool:
        """Send native Edit -> Paste to the embedded Cline console prompt."""
        if not IS_WINDOWS or self._headless or not self._is_embedded or not self._child_hwnd:
            return False
        try:
            return bool(_u32().PostMessageW(self._child_hwnd, WM_COMMAND, CONHOST_CMD_PASTE, 0))
        except Exception:
            return False

    def _attach_hwnd(self, hwnd: int) -> None:
        """Dock conhost.exe as an owned borderless window (100% native keyboard input on Windows 11)."""
        if not IS_WINDOWS or not hwnd:
            return
        u = _u32()
        if not u.IsWindow(hwnd):
            return
        self.update_idletasks()
        self._bind_toplevel_hooks()
        top_hwnd = int(u.GetAncestor(int(self.winfo_toplevel().winfo_id()), GA_ROOT) or self.winfo_toplevel().winfo_id())
        self._child_hwnd = int(hwnd)
        self._orig_style = _get_wlong(hwnd, GWL_STYLE)
        self._orig_exstyle = _get_wlong(hwnd, GWL_EXSTYLE)
        _set_wlong(hwnd, GWL_STYLE, WS_POPUP | WS_THICKFRAME)
        _set_wlong(hwnd, GWL_EXSTYLE, (self._orig_exstyle & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW)
        _set_wlong(hwnd, GWLP_HWNDPARENT, top_hwnd)
        self._is_embedded = True
        self._last_rect = None
        self.placeholder_lbl.place_forget()
        self.status_var.set(f"Cline Embedded (Interactive) — {Path(self._cwd).name if self._cwd else 'Workspace'}")
        self._install_clipboard_key_hook()
        self._start_composer_state_poller()
        if self._proc is not None and self._proc.poll() is None:
            pid_now = int(self._proc.pid)
            threading.Thread(
                target=lambda p=pid_now, h=int(hwnd): (time.sleep(0.8), enable_console_quick_edit(p, h)),
                daemon=True,
            ).start()
        self._sync_overlay(force=True)
        try:
            self.after(180, lambda: self._sync_overlay(force=True))
            self.after(500, lambda: self._sync_overlay(force=True))
            self.after(1100, lambda: self._sync_overlay(force=True))
        except tk.TclError:
            pass
        self._start_sync_loop()
        self._on_status("Cline TUI embedded in Console (interactive).")

    def _sync_overlay(self, force: bool = False) -> None:
        if not IS_WINDOWS or not self._is_embedded or not self._child_hwnd:
            return
        u = _u32()
        if not u.IsWindow(self._child_hwnd):
            self._is_embedded = False
            self._child_hwnd = 0
            return
        try:
            top = self.winfo_toplevel()
            top_hwnd = int(u.GetAncestor(int(top.winfo_id()), GA_ROOT) or top.winfo_id())
            visible = bool(self.host_frame.winfo_ismapped()) and bool(top.winfo_viewable()) and (not bool(u.IsIconic(top_hwnd)))
            rx = int(self.host_frame.winfo_rootx())
            ry = int(self.host_frame.winfo_rooty())
            vis_w = int(self.host_frame.winfo_width())
            vis_h = int(self.host_frame.winfo_height())
        except tk.TclError:
            return
        geom = compute_overlay_geometry(vis_w, vis_h, self._min_autoscale_width)
        visible = visible and bool(geom["visible"])
        rw = int(geom["win_w"])
        rh = int(geom["win_h"])
        clip_w = int(geom["clip_w"])
        clipped = bool(geom["clipped"])
        drifted = False
        if visible:
            rc = _RECT()
            if u.GetWindowRect(self._child_hwnd, ctypes.byref(rc)):
                aw, ah = rc.right - rc.left, rc.bottom - rc.top
                if abs(rc.left - rx) > 2 or abs(rc.top - ry) > 2 or abs(aw - rw) > 4 or abs(ah - rh) > 4:
                    drifted = True
            if not u.IsWindowVisible(self._child_hwnd):
                drifted = True
        state = (rx, ry, rw, rh, clip_w, visible)
        if not force and not drifted and state == self._last_rect:
            return
        size_changed = (self._last_rect is None) or (self._last_rect[2] != rw) or (self._last_rect[3] != rh) or drifted
        self._last_rect = state
        if not visible:
            u.ShowWindow(self._child_hwnd, SW_HIDE)
            return
        flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW | (SWP_FRAMECHANGED if (force or size_changed) else 0)
        u.SetWindowPos(self._child_hwnd, 0, rx, ry, rw, rh, flags)
        try:
            if clipped:
                rgn = _g32().CreateRectRgn(0, 0, clip_w, rh)
                if rgn:
                    u.SetWindowRgn(self._child_hwnd, rgn, True)
                    self._was_clipped = True
            elif self._was_clipped:
                u.SetWindowRgn(self._child_hwnd, 0, True)
                self._was_clipped = False
        except Exception:
            pass
        if not u.IsWindowVisible(self._child_hwnd):
            u.ShowWindow(self._child_hwnd, SW_SHOWNOACTIVATE)

    def _sync_child_size(self) -> None:
        self._sync_overlay(force=True)

    def focus_child(self) -> None:
        if IS_WINDOWS and self._child_hwnd and _u32().IsWindow(self._child_hwnd):
            _u32().SetForegroundWindow(self._child_hwnd)

    def set_enter_inserts_newline(self, enabled: bool) -> None:
        """Toggle whether Shift+Enter inserts a newline (0x0A) inside the embedded Cline TUI composer."""
        self._enter_inserts_newline = bool(enabled)

    def submit_current_input(self) -> bool:
        """Submit the text currently typed in the embedded Cline prompt by posting Return (\\r) directly to conhost."""
        if self._headless:
            return True
        if not IS_WINDOWS:
            fd = getattr(self, "_posix_master_fd", None)
            if fd is not None:
                try:
                    os.write(int(fd), b"\r")
                    return True
                except OSError:
                    return False
            return False
        if not self._is_embedded or not self._child_hwnd:
            return False
        u = _u32()
        if not u.IsWindow(self._child_hwnd):
            return False
        try:
            u.SetForegroundWindow(self._child_hwnd)
            u.PostMessageW(self._child_hwnd, WM_KEYDOWN, VK_RETURN, 0x001C0001)
            u.PostMessageW(self._child_hwnd, WM_KEYUP, VK_RETURN, 0xC01C0001)
            self.trigger_capture_session(reason="send_btn")
            return True
        except Exception:
            return False

    def send_toggle_mode_key(self) -> bool:
        """Send Tab to the embedded Cline TUI console window to toggle Plan/Act mode live without restarting."""
        if not IS_WINDOWS or self._headless or not self._is_embedded or not self._child_hwnd:
            return False
        u = _u32()
        if not u.IsWindow(self._child_hwnd):
            return False
        try:
            u.PostMessageW(self._child_hwnd, WM_KEYDOWN, VK_TAB, 0x000F0001)
            u.PostMessageW(self._child_hwnd, WM_KEYUP, VK_TAB, 0xC00F0001)
            return True
        except Exception:
            return False

    def send_prompt_text(
        self,
        prompt: str,
        *,
        auto_submit: bool = True,
        settle_ms: int = 450,
        max_wait_ms: int = 12000,
    ) -> bool:
        """Paste a single-line prompt into the embedded Cline TUI and press Enter to start processing automatically."""
        clean = " ".join((prompt or "").replace("\r", " ").replace("\n", " ").split()).strip()
        if not clean:
            return False
        self._last_sent_prompt = clean
        if self._headless:
            return True
        if not IS_WINDOWS:
            fd = getattr(self, "_posix_master_fd", None)
            if fd is not None:
                try:
                    os.write(int(fd), (clean + ("\r" if auto_submit else "")).encode("utf-8", errors="ignore"))
                    return True
                except OSError:
                    return False
            return True

        deadline = time.monotonic() + (max(1000, int(max_wait_ms)) / 1000.0)

        def _put_clipboard(text: str) -> None:
            try:
                top = self.winfo_toplevel()
                top.clipboard_clear()
                top.clipboard_append(text)
            except Exception:
                pass

        def _dispatch() -> None:
            if not self.winfo_exists():
                return
            if not (self._is_embedded and self._child_hwnd and _u32().IsWindow(self._child_hwnd)):
                if time.monotonic() < deadline and self.is_running:
                    try:
                        self.after(200, _dispatch)
                    except tk.TclError:
                        pass
                return
            _put_clipboard(clean)
            u = _u32()
            hwnd = int(self._child_hwnd)
            try:
                self._sync_overlay(force=True)
                u.SetForegroundWindow(hwnd)
            except Exception:
                pass
            try:
                u.PostMessageW(hwnd, WM_COMMAND, CONHOST_CMD_PASTE, 0)
            except Exception:
                return
            if auto_submit:
                def _submit() -> None:
                    if not self.winfo_exists() or not self._child_hwnd:
                        return
                    try:
                        u.SetForegroundWindow(hwnd)
                        u.PostMessageW(hwnd, WM_KEYDOWN, VK_RETURN, 0x001C0001)
                        u.PostMessageW(hwnd, WM_KEYUP, VK_RETURN, 0xC01C0001)
                        self.trigger_capture_session(reason="send_to_cline")
                    except Exception:
                        pass

                try:
                    self.after(320, _submit)
                except tk.TclError:
                    pass

        try:
            self.after(max(120, int(settle_ms)), _dispatch)
            return True
        except tk.TclError:
            return False

    def _resolve_logs_dir(self) -> Path:
        if callable(self._logs_dir_provider):
            try:
                p = Path(self._logs_dir_provider())
                p.mkdir(parents=True, exist_ok=True)
                return p
            except Exception:
                pass
        base = Path(self._cwd) if (self._cwd and Path(self._cwd).is_dir()) else Path.cwd()
        logs_dir = base / "Logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        return logs_dir

    def _poll_enter_key(self) -> None:
        if not IS_WINDOWS or self._headless or not self._is_embedded or not self._child_hwnd:
            return
        try:
            u = _u32()
            fg = int(u.GetForegroundWindow() or 0)
            if fg == int(self._child_hwnd):
                down = bool(int(u.GetAsyncKeyState(VK_RETURN)) & 0x8000)
                if down and not self._enter_was_down:
                    self.trigger_capture_session(reason="enter")
                self._enter_was_down = down
            else:
                self._enter_was_down = False
        except Exception:
            pass

    def _resolve_root_logs_dir(self) -> Path | None:
        if callable(self._root_logs_dir_provider):
            try:
                p = Path(self._root_logs_dir_provider())
                p.mkdir(parents=True, exist_ok=True)
                return p
            except Exception:
                return None
        try:
            import hub_paths as _hp
            p = _hp.get_app_root() / "Logs"
            p.mkdir(parents=True, exist_ok=True)
            return p
        except Exception:
            return None

    def _mirror_log_to_root(self, target: Path, content: str) -> Path | None:
        """Ensure an identical copy of every Cline log is stored in the root Logs\\ folder as well as the project Logs\\ folder."""
        root_dir = self._resolve_root_logs_dir()
        if root_dir is None:
            return None
        try:
            if root_dir.resolve() == target.parent.resolve():
                return target
            mirror = root_dir / target.name
            mirror.write_text(content, encoding="utf-8")
            return mirror
        except Exception:
            return None

    def _format_exchanges_section(self) -> str:
        """Render complete chronological Cline <-> LLM HTTP exchanges & error payloads (secret-redacted)."""
        if not self._exchange_records:
            return ""
        import json as _json
        parts = [
            "",
            "================================================================================",
            f"Cline <-> LLM Exchange & Debug Log ({len(self._exchange_records)} request(s))",
            "================================================================================",
        ]
        for idx, rec in enumerate(self._exchange_records, start=1):
            st_lbl = f"HTTP {rec.get('status')}" if rec.get("status") else "ERROR/TIMEOUT"
            ok_lbl = "OK" if rec.get("ok") else "FAIL"
            req = rec.get("request") or {}
            parts.append(
                f"\n--- Exchange #{idx} | {rec.get('ts', '')} | [{ok_lbl}] {st_lbl} | "
                f"LLM {rec.get('slot', '?')}: {rec.get('name', '')} ({rec.get('model', '')}) | "
                f"{rec.get('elapsed_ms', 0)}ms | ~{req.get('est_tokens', 0)} tok ---"
            )
            parts.append(
                f"Route   : provider={rec.get('provider', '')} | base_url={rec.get('base_url', '')} | reason={rec.get('reason', '')}"
            )
            parts.append(
                f"Request : msgs={req.get('message_count', 0)} roles={req.get('roles', {})} "
                f"tools={req.get('tool_count', 0)} stream={req.get('stream', False)} keys={req.get('top_keys', [])}"
            )
            if req.get("last_user_preview"):
                parts.append(f"Prompt  : {req['last_user_preview']}")
            if rec.get("response_preview"):
                parts.append(f"Response: {rec['response_preview']}")
            if rec.get("think_chars"):
                parts.append(f"Thinking: {rec['think_chars']} chars streamed")
            if not rec.get("ok"):
                if rec.get("error_body"):
                    parts.append(f"ERROR BODY:\n{rec['error_body']}")
                diag_payload = {
                    k: req[k] for k in ("non_message_params", "tool_names", "tail_messages")
                    if k in req
                }
                if diag_payload:
                    parts.append("REQUEST PAYLOAD DIAGNOSTIC (redacted):\n" + _json.dumps(diag_payload, indent=2, ensure_ascii=False))
        return _redact_screen_text("\n".join(parts)) + "\n"

    def record_llm_exchange(self, record: dict) -> Path | None:
        """Record a Cline <-> LLM HTTP exchange (request/response/error) and immediately update the active log files."""
        with self._capture_lock:
            self._exchange_records.append(dict(record or {}))
            if len(self._exchange_records) > 100:
                self._exchange_records = self._exchange_records[-100:]
            target = self._active_log_path
        if target is None:
            return self.trigger_capture_session(reason="exchange")
        try:
            return self.capture_to_log_file(target.parent, log_path=target, reason=("error" if not record.get("ok") else "exchange"))
        except Exception:
            return target

    def _scan_console_errors(self, screen_text: str, *, log_path: str = "", is_baseline: bool = False) -> list[str]:
        """Detect newly appearing Cline TUI error lines and invoke on_console_error callback."""
        errs = extract_cline_console_errors(screen_text)
        counts: dict[str, int] = {}
        for e in errs:
            counts[e] = counts.get(e, 0) + 1
        newly_detected: list[str] = []
        with self._capture_lock:
            if is_baseline and not self._console_error_baseline_done:
                self._console_error_counts = dict(counts)
                self._console_error_baseline_done = True
                return []
            self._console_error_baseline_done = True
            for e, cnt in counts.items():
                if cnt > int(self._console_error_counts.get(e, 0)):
                    self._console_error_counts[e] = cnt
                    newly_detected.append(e)
        if newly_detected and callable(self._on_console_error):
            for e in newly_detected:
                try:
                    self._on_console_error(e, log_path)
                except Exception:
                    pass
        return newly_detected

    def capture_to_log_file(
        self,
        logs_dir: str | Path | None = None,
        *,
        log_path: Path | None = None,
        reason: str = "enter",
        fallback_text: str = "",
    ) -> Path:
        """Write current redacted Cline console screen contents + full LLM exchange log to Project Logs\\ AND Root Logs\\."""
        out_dir = Path(logs_dir) if logs_dir is not None else self._resolve_logs_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        now = _dt.datetime.now()
        target = log_path or (out_dir / f"cline_{now.strftime('%Y%m%d_%H%M%S')}.log")
        pid = int(self._proc.pid) if (self._proc is not None and self._proc.poll() is None) else 0
        screen_txt = capture_console_screen_text(pid, hwnd=self._child_hwnd) if pid else ""
        if screen_txt:
            self._cline_in_instruction_composer = is_cline_in_instruction_composer(screen_txt)
        if not screen_txt and fallback_text:
            screen_txt = fallback_text
        ctx = {}
        if callable(self._context_provider):
            try:
                ctx = dict(self._context_provider() or {})
            except Exception:
                ctx = {}
        header_lines = [
            "================================================================================",
            f"Cline Screen Capture Log | Started: {now.isoformat(timespec='seconds')} | Trigger: {reason}",
            f"Project   : {ctx.get('project') or self._cwd or '(None)'}",
            f"Workspace : {ctx.get('workspace') or 'localhost (127.0.0.1)'}",
            f"Active LLM: {ctx.get('llm') or '(Unknown)'}",
            f"LLM Status: {ctx.get('llm_statuses') or '(Unknown)'}",
            f"Mode      : {ctx.get('mode') or 'Act'}",
            "================================================================================",
            "",
        ]
        body = _redact_screen_text(screen_txt or "(Cline screen buffer initializing — awaiting output)")
        exchanges_block = self._format_exchanges_section()
        with self._capture_lock:
            root_dir = self._resolve_root_logs_dir()
            mirror_cand = (root_dir / target.name) if (root_dir is not None and root_dir.resolve() != target.parent.resolve()) else None
            events_block = ""
            try:
                import hub_logger as _hlog
                events_block = _hlog.format_preserved_events_section([target, mirror_cand])
            except Exception:
                events_block = ""
            content = "\n".join(header_lines) + body + "\n" + exchanges_block + events_block
            target.write_text(content, encoding="utf-8")
            mirror_done = self._mirror_log_to_root(target, content)
            self._active_log_path = target
            try:
                import hub_logger as _hlog
                _hlog.register_active_cline_log(target, mirror_path=mirror_done)
            except Exception:
                pass
        if screen_txt:
            self._scan_console_errors(screen_txt, log_path=str(target), is_baseline=False)
        return target

    def trigger_capture_session(self, *, reason: str = "enter", fallback_text: str = "") -> Path | None:
        """Start (or refresh) a datetime-stamped Cline screen capture log after the user presses Enter."""
        try:
            logs_dir = self._resolve_logs_dir()
        except Exception:
            return None
        now = _dt.datetime.now()
        # Reuse active log file on subsequent turns/exchanges of the same session; start fresh only on Enter after idle
        with self._capture_lock:
            existing = self._active_log_path
            if existing is not None and existing.is_file():
                try:
                    age = time.time() - existing.stat().st_mtime
                    if reason != "enter" or age < 2.0:
                        log_path = existing
                        self._capture_gen += 1
                        gen = self._capture_gen
                    else:
                        self._exchange_records.clear()
                        log_path = logs_dir / f"cline_{now.strftime('%Y%m%d_%H%M%S')}.log"
                        self._capture_gen += 1
                        gen = self._capture_gen
                        self._active_log_path = log_path
                except OSError:
                    log_path = logs_dir / f"cline_{now.strftime('%Y%m%d_%H%M%S')}.log"
                    self._capture_gen += 1
                    gen = self._capture_gen
                    self._active_log_path = log_path
            else:
                self._exchange_records.clear()
                log_path = logs_dir / f"cline_{now.strftime('%Y%m%d_%H%M%S')}.log"
                self._capture_gen += 1
                gen = self._capture_gen
                self._active_log_path = log_path

        self.capture_to_log_file(logs_dir, log_path=log_path, reason=reason, fallback_text=fallback_text)
        if self._headless or not self.is_running:
            return log_path

        def _watch():
            last_text = ""
            stable_ticks = 0
            deadline = time.time() + 900.0
            while time.time() < deadline and gen == self._capture_gen and self.is_running:
                time.sleep(1.2)
                if gen != self._capture_gen:
                    break
                pid = int(self._proc.pid) if (self._proc is not None and self._proc.poll() is None) else 0
                if not pid:
                    break
                txt = capture_console_screen_text(pid, hwnd=self._child_hwnd)
                if txt and txt != last_text:
                    last_text = txt
                    stable_ticks = 0
                    try:
                        self.capture_to_log_file(logs_dir, log_path=log_path, reason=reason, fallback_text=txt)
                    except Exception:
                        pass
                else:
                    stable_ticks += 1
                    if stable_ticks >= 25 and last_text:
                        break

        threading.Thread(target=_watch, daemon=True).start()
        return log_path

    def flush_active_screen_log(self, *, delay_sec: float = 0.65) -> Path | None:
        """Capture one final screen snapshot (after brief TUI paint settle) + full exchange log into active Cline log."""
        with self._capture_lock:
            target = self._active_log_path
        if target is None:
            return None
        if self._headless or delay_sec <= 0:
            try:
                return self.capture_to_log_file(target.parent, log_path=target, reason="completed")
            except Exception:
                return target

        def _delayed_flush():
            time.sleep(float(delay_sec))
            try:
                self.capture_to_log_file(target.parent, log_path=target, reason="completed")
            except Exception:
                pass

        threading.Thread(target=_delayed_flush, daemon=True).start()
        return target

    def get_last_screen_log_path(self) -> Path | None:
        with self._capture_lock:
            return self._active_log_path

    def restart(self) -> None:
        if self._cwd:
            self.start(self._cwd, self._conv_id, force_restart=True)

    def stop(self) -> None:
        self._launch_gen += 1
        self._is_embedded = False
        self._last_rect = None
        self._stop_composer_state_poller()
        self._uninstall_clipboard_key_hook()
        if self._sync_job is not None:
            try:
                self.after_cancel(self._sync_job)
            except Exception:
                pass
            self._sync_job = None
        child_pid = 0
        if IS_WINDOWS and self._child_hwnd and _u32().IsWindow(self._child_hwnd):
            try:
                c_pid = ctypes.c_ulong(0)
                _u32().GetWindowThreadProcessId(self._child_hwnd, ctypes.byref(c_pid))
                child_pid = int(c_pid.value or 0)
                _u32().ShowWindow(self._child_hwnd, SW_HIDE)
            except Exception:
                pass
        self._child_hwnd = 0
        if getattr(self, "_posix_master_fd", None) is not None:
            try:
                os.close(int(self._posix_master_fd))
            except OSError:
                pass
            self._posix_master_fd = None
        kill_pids: set[int] = set()
        if child_pid > 0:
            kill_pids.add(child_pid)
        if self._proc is not None:
            kill_pids.add(int(self._proc.pid))
        if IS_WINDOWS and kill_pids:
            for root_p in list(kill_pids):
                for dp in _find_descendant_pids(root_p):
                    kill_pids.add(dp)
            for kpid in sorted(kill_pids, reverse=True):
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(kpid)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except Exception:
                    pass
        if self._proc is not None:
            try:
                if IS_WINDOWS:
                    try:
                        self._proc.wait(timeout=2.0)
                    except Exception:
                        pass
                elif self._proc.poll() is None:
                    self._proc.terminate()
                    try:
                        self._proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
                        try:
                            self._proc.wait(timeout=1.0)
                        except Exception:
                            pass
            except Exception:
                pass
            self._proc = None
        try:
            self.placeholder_lbl.configure(text="Embedded Cline interactive terminal will attach here when Cline is started.")
            self.placeholder_lbl.place(relx=0.5, rely=0.5, anchor="center")
        except tk.TclError:
            pass


    @property
    def is_embedded(self) -> bool:
        return self._is_embedded and bool(self._child_hwnd)


class EmbeddedFolderPane(ttk.Frame):
    """Live Project / Task Folder browser + read-only text preview for the right-hand Console split pane."""

    _PREVIEW_EXTS = frozenset({
        ".txt", ".md", ".py", ".ps1", ".sh", ".bash", ".bat", ".cmd", ".json", ".jsonl",
        ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".env", ".php", ".js", ".ts",
        ".tsx", ".jsx", ".cjs", ".mjs", ".html", ".htm", ".css", ".scss", ".sql", ".xml",
        ".csv", ".log", ".c", ".cpp", ".h", ".hpp", ".cs", ".vb", ".bas", ".cls", ".frm",
        ".gitignore", ".clinerules", ".clineignore", ".ignore",
    })
    _SKIP_DIRS = frozenset({"__pycache__", ".git", "node_modules"})

    def __init__(
        self,
        parent: tk.Widget,
        *,
        on_status: Callable[[str], None] | None = None,
        hover_binder: Callable[[tk.Widget, str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_status = on_status
        self._root_dir: Path | None = None
        self._cur_dir: Path | None = None
        self._title_prefix: str = "Folder"
        self._item_paths: dict[str, Path] = {}

        hdr = tk.Frame(self, bg="#f3f4f6", bd=1, relief="groove")
        hdr.pack(fill="x")
        self.path_var = tk.StringVar(value="Folder: (none)")
        self.path_lbl = tk.Label(
            hdr, textvariable=self.path_var, bg="#f3f4f6", fg="#111827",
            font=("Segoe UI", 8, "bold"), anchor="w", padx=6, pady=2,
        )
        self.path_lbl.pack(side="left", fill="x", expand=True)
        for attr, txt, cmd, tip in (
            ("open_btn", "Open", self.open_selected, "Open selected file or current folder in File Explorer / default app."),
            ("refresh_btn", "\u21bb", self.refresh, "Refresh folder contents."),
            ("up_btn", "\u2b06 Up", self.go_up, "Navigate up one folder (within the active root)."),
        ):
            btn = tk.Button(
                hdr, text=txt, command=cmd, font=("Segoe UI", 8, "bold"),
                relief="raised", bd=1, cursor="hand2", bg="#e5e7eb", fg="#111827", padx=6, pady=0,
            )
            btn.pack(side="right", padx=(2, 3), pady=1)
            setattr(self, attr, btn)
            if hover_binder:
                hover_binder(btn, tip)

        self.body_split = tk.PanedWindow(self, orient="vertical", sashwidth=5, sashrelief="raised", bg="#d1d5db")
        self.body_split.pack(fill="both", expand=True)

        tree_wrap = ttk.Frame(self.body_split)
        self.tree = ttk.Treeview(tree_wrap, columns=("size", "mtime"), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Name", anchor="w")
        self.tree.heading("size", text="Size", anchor="e")
        self.tree.heading("mtime", text="Modified", anchor="w")
        self.tree.column("#0", width=220, stretch=True)
        self.tree.column("size", width=72, anchor="e", stretch=False)
        self.tree.column("mtime", width=116, anchor="w", stretch=False)
        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", self._on_double_click)
        self.body_split.add(tree_wrap, minsize=90, stretch="always")

        from tkinter import scrolledtext
        prev_wrap = ttk.Frame(self.body_split)
        self.preview_lbl = tk.Label(
            prev_wrap, text="Preview (select a file)", bg="#f9fafb", fg="#4b5563",
            font=("Segoe UI", 8, "bold"), anchor="w", padx=6, pady=1,
        )
        self.preview_lbl.pack(fill="x")
        self.preview_txt = scrolledtext.ScrolledText(
            prev_wrap, state="disabled", wrap="none", font=("Consolas", 9),
            bg="#ffffff", fg="#111827", height=8, borderwidth=0, highlightthickness=0, padx=6, pady=4,
        )
        self.preview_txt.pack(fill="both", expand=True)
        self.body_split.add(prev_wrap, minsize=60, stretch="never")

    @staticmethod
    def _fmt_size(n: int) -> str:
        if n < 1024:
            return f"{n} B"
        if n < 1024 * 1024:
            return f"{n / 1024:.1f} KB"
        return f"{n / (1024 * 1024):.1f} MB"

    def set_root(self, folder_path: str | Path, *, title_prefix: str = "Folder") -> bool:
        p = Path(folder_path) if folder_path else Path()
        if not folder_path or not p.is_dir():
            return False
        rp = p.resolve()
        self._title_prefix = title_prefix or "Folder"
        if self._root_dir != rp:
            self._root_dir = rp
            self._cur_dir = rp
        elif self._cur_dir is None or not self._cur_dir.is_dir():
            self._cur_dir = rp
        self.refresh()
        return True

    def refresh(self) -> None:
        self._item_paths.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        cur = self._cur_dir or self._root_dir
        if cur is None or not cur.is_dir():
            self.path_var.set(f"{self._title_prefix}: (not found)")
            self._set_preview("Preview", "Folder not found.")
            return
        self.path_var.set(f"{self._title_prefix}: {cur}")
        try:
            can_up = (self._root_dir is not None) and (cur.resolve() != self._root_dir.resolve())
            self.up_btn.configure(state=("normal" if can_up else "disabled"))
        except Exception:
            pass
        try:
            entries = list(cur.iterdir())
        except OSError as ex:
            self._set_preview("Error", str(ex))
            return
        dirs = sorted([e for e in entries if e.is_dir() and e.name not in self._SKIP_DIRS], key=lambda x: x.name.lower())
        files = sorted([e for e in entries if e.is_file()], key=lambda x: x.name.lower())
        for d in dirs[:300]:
            try:
                mt = _dt.datetime.fromtimestamp(d.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            except OSError:
                mt = ""
            iid = self.tree.insert("", "end", text=f"\U0001f4c1 {d.name}", values=("<DIR>", mt))
            self._item_paths[iid] = d
        for f in files[:500]:
            try:
                st = f.stat()
                sz = self._fmt_size(st.st_size)
                mt = _dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            except OSError:
                sz, mt = "", ""
            iid = self.tree.insert("", "end", text=f.name, values=(sz, mt))
            self._item_paths[iid] = f
        self._set_preview(f"Preview ({len(dirs)} folder(s), {len(files)} file(s))", "Select a file to preview, or double-click a folder to open it.")

    def go_up(self) -> None:
        if self._cur_dir is None or self._root_dir is None:
            return
        try:
            if self._cur_dir.resolve() != self._root_dir.resolve():
                self._cur_dir = self._cur_dir.parent
                self.refresh()
        except OSError:
            pass

    def selected_path(self) -> Path | None:
        sel = self.tree.selection()
        return self._item_paths.get(sel[0]) if sel else self._cur_dir

    def _set_preview(self, title: str, body: str) -> None:
        try:
            self.preview_lbl.configure(text=title)
            self.preview_txt.configure(state="normal")
            self.preview_txt.delete("1.0", "end")
            self.preview_txt.insert("1.0", body)
            self.preview_txt.configure(state="disabled")
        except tk.TclError:
            pass

    def _on_select(self, _evt=None) -> None:
        p = self.selected_path()
        if p is None or p.is_dir():
            if p is not None:
                self._set_preview(f"Folder: {p.name}", "Double-click to browse this folder, or click Open to view in File Explorer.")
            return
        ext = p.suffix.lower() or p.name.lower()
        if ext not in self._PREVIEW_EXTS and p.name.lower() not in self._PREVIEW_EXTS:
            try:
                sz = self._fmt_size(p.stat().st_size)
            except OSError:
                sz = "?"
            self._set_preview(f"File: {p.name} ({sz})", f"Binary / non-text file ({p.suffix or 'no extension'}). Click Open or double-click to launch in default app.")
            return
        try:
            raw = p.read_bytes()[:65536]
            txt = raw.decode("utf-8", errors="replace")
            if p.stat().st_size > 65536:
                txt += "\n\n... [preview truncated at 64 KB — click Open to view full file]"
            self._set_preview(f"Preview: {p.name}", txt)
        except OSError as ex:
            self._set_preview(f"Preview error: {p.name}", str(ex))

    def _on_double_click(self, _evt=None) -> None:
        p = self.selected_path()
        if p is None:
            return
        if p.is_dir():
            self._cur_dir = p
            self.refresh()
        else:
            self.open_selected()

    def open_selected(self) -> bool:
        p = self.selected_path() or self._cur_dir
        if p is None or not p.exists():
            return False
        try:
            if IS_WINDOWS:
                os.startfile(str(p))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
            if self._on_status:
                self._on_status(f"Opened {p.name}")
            return True
        except Exception as ex:
            if self._on_status:
                self._on_status(f"Failed to open {p.name}: {ex}")
            return False
