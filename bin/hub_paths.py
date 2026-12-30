"""Frozen-safe path resolution for AI Primer Agent (source .py and compiled .exe).

Separates:
- APP_ROOT    : Writable portable workspace root (folder containing AI_Primer_Agent.exe
                when frozen, or C:\\Development\\AI\\AI Agents\\AI Primer Agent when run from source).
- BUNDLE_ROOT : Read-only bundled assets root (sys._MEIPASS when frozen, or APP_ROOT
                when run from source) holding helper scripts & Project templates.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

_DLL_DIR_LOCK = threading.Lock()
_TEMP_PATHS_LOCK = threading.Lock()
_REGISTERED_TEMP_PATHS: set[Path] = set()
_MEI_MARKER_NAME = ".ai_primer_agent_mei"
_APP_TEMP_PREFIXES: tuple[str, ...] = (
    "devhub_ch_",
    "hub_llm_disc_",
    "hub_npm_tb_",
    "hub_unzip_",
    "aaa_smoke_",
    "ai_primer_tmp_",
)
_APP_TEMP_EXACT: tuple[str, ...] = ("DevHub_Installers",)
_LEGACY_MEI_LOCK_FILES: frozenset[str] = frozenset({"vcruntime140.dll", "vcruntime140_1.dll"})
STARTF_TITLEISLINKNAME = 0x00000800
_SHORTCUT_DIR_CACHE: list[Path | None] = []
_LNK_TARGET_CACHE: dict[tuple[str, int, int], Path | None] = {}


def resolve_shortcut_dir_from_startup(flags: int, title: str | None) -> Path | None:
    """Return the parent directory of a Windows .lnk shortcut from STARTUPINFOW flags/title, or None."""
    if not (int(flags or 0) & STARTF_TITLEISLINKNAME):
        return None
    raw = str(title or "").strip().strip('"')
    if not raw or not raw.lower().endswith(".lnk"):
        return None
    try:
        parent = Path(raw).expanduser().resolve().parent
        return parent if parent.is_dir() else None
    except OSError:
        return None


def _read_self_startup_link_win32() -> tuple[int, str]:
    from ctypes import wintypes

    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
        ]

    si = _STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    ctypes.windll.kernel32.GetStartupInfoW(ctypes.byref(si))
    return int(si.dwFlags or 0), str(si.lpTitle or "")


def _read_parent_bootloader_link_win32(expected_exe_name: str) -> tuple[int, str]:
    """Read STARTF_TITLEISLINKNAME + lpTitle from our PyInstaller --onefile parent bootloader's PEB."""
    from ctypes import wintypes

    ppid = int(os.getppid() or 0)
    if ppid <= 0:
        return 0, ""
    k32 = ctypes.windll.kernel32
    ntdll = ctypes.windll.ntdll
    h_proc = k32.OpenProcess(0x0400 | 0x0010, False, ppid)  # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
    if not h_proc:
        return 0, ""
    try:
        # Only inspect our own parent bootloader executable (never unrelated processes)
        img_buf = ctypes.create_unicode_buffer(1024)
        img_sz = wintypes.DWORD(len(img_buf))
        if not k32.QueryFullProcessImageNameW(h_proc, 0, img_buf, ctypes.byref(img_sz)):
            return 0, ""
        if Path(img_buf.value).name.lower() != expected_exe_name.lower():
            return 0, ""

        class _PBI(ctypes.Structure):
            _fields_ = [
                ("Reserved1", ctypes.c_void_p), ("PebBaseAddress", ctypes.c_void_p),
                ("Reserved2", ctypes.c_void_p * 2), ("UniqueProcessId", ctypes.c_void_p),
                ("InheritedFromUniqueProcessId", ctypes.c_void_p),
            ]

        class _USTR(ctypes.Structure):
            _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

        pbi = _PBI()
        ret_len = wintypes.ULONG(0)
        if ntdll.NtQueryInformationProcess(h_proc, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), ctypes.byref(ret_len)) != 0:
            return 0, ""
        if not pbi.PebBaseAddress:
            return 0, ""
        is_64 = (ctypes.sizeof(ctypes.c_void_p) == 8)
        pp_off, wf_off, wt_off = (0x20, 0xA4, 0xB0) if is_64 else (0x10, 0x68, 0x70)
        pp_ptr = ctypes.c_uint64(0) if is_64 else ctypes.c_uint32(0)
        nread = ctypes.c_size_t(0)
        if not k32.ReadProcessMemory(
            h_proc, ctypes.c_void_p(int(pbi.PebBaseAddress) + pp_off),
            ctypes.byref(pp_ptr), ctypes.sizeof(pp_ptr), ctypes.byref(nread),
        ) or not pp_ptr.value:
            return 0, ""
        wflags = wintypes.ULONG(0)
        k32.ReadProcessMemory(
            h_proc, ctypes.c_void_p(int(pp_ptr.value) + wf_off),
            ctypes.byref(wflags), ctypes.sizeof(wflags), ctypes.byref(nread),
        )
        us = _USTR()
        if not k32.ReadProcessMemory(
            h_proc, ctypes.c_void_p(int(pp_ptr.value) + wt_off),
            ctypes.byref(us), ctypes.sizeof(us), ctypes.byref(nread),
        ):
            return int(wflags.value), ""
        if not us.Length or not us.Buffer or us.Length > 4096:
            return int(wflags.value), ""
        tbuf = ctypes.create_string_buffer(int(us.Length))
        if not k32.ReadProcessMemory(h_proc, ctypes.c_void_p(int(us.Buffer)), tbuf, int(us.Length), ctypes.byref(nread)):
            return int(wflags.value), ""
        return int(wflags.value), tbuf.raw.decode("utf-16-le", errors="ignore")
    except Exception:
        return 0, ""
    finally:
        try:
            k32.CloseHandle(h_proc)
        except Exception:
            pass


def _cli_work_dir_arg() -> Path | None:
    """Parse optional --work-dir <path> from sys.argv early (before argparse runs)."""
    argv = list(sys.argv[1:])
    for i, tok in enumerate(argv):
        raw = ""
        if tok == "--work-dir" and i + 1 < len(argv):
            raw = argv[i + 1]
        elif tok.startswith("--work-dir="):
            raw = tok.split("=", 1)[1]
        raw = str(raw or "").strip().strip('"')
        if raw:
            try:
                p = Path(raw).expanduser().resolve()
                if p.is_dir():
                    return p
            except OSError:
                pass
    return None


def get_launch_shortcut_dir(*, refresh: bool = False) -> Path | None:
    """Return the folder storing the .lnk shortcut used to launch the app (or None for direct launch)."""
    env_ov = str(os.environ.get("AI_PRIMER_SHORTCUT_DIR") or "").strip().strip('"')
    if env_ov:
        try:
            p_ov = Path(env_ov).expanduser().resolve()
            if p_ov.is_dir():
                return p_ov
        except OSError:
            pass
    cli_wd = _cli_work_dir_arg()
    if cli_wd is not None:
        return cli_wd
    if _SHORTCUT_DIR_CACHE and not refresh:
        return _SHORTCUT_DIR_CACHE[0]
    found: Path | None = None
    if sys.platform == "win32":
        try:
            fl, ti = _read_self_startup_link_win32()
            found = resolve_shortcut_dir_from_startup(fl, ti)
            if found is None and is_frozen():
                pfl, pti = _read_parent_bootloader_link_win32(Path(sys.executable).name)
                found = resolve_shortcut_dir_from_startup(pfl, pti)
        except Exception:
            found = None
    if _SHORTCUT_DIR_CACHE:
        _SHORTCUT_DIR_CACHE[0] = found
    else:
        _SHORTCUT_DIR_CACHE.append(found)
    return found


def resolve_windows_lnk_target(lnk_path: str | Path) -> Path | None:
    """Resolve a Windows .lnk shortcut's TargetPath (cached by path/mtime/size; returns Path or None)."""
    if sys.platform != "win32":
        return None
    try:
        p = Path(lnk_path).expanduser().resolve()
        if not p.is_file() or p.suffix.lower() != ".lnk":
            return None
        st = p.stat()
        ck = (str(p).lower(), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None
    if ck in _LNK_TARGET_CACHE:
        return _LNK_TARGET_CACHE[ck]
    import subprocess
    ps_q = "'" + str(p).replace("'", "''") + "'"
    ps_cmd = f"$w = New-Object -ComObject WScript.Shell; $s = $w.CreateShortcut({ps_q}); Write-Output $s.TargetPath"
    res_p: Path | None = None
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw_t = (r.stdout or "").strip().strip('"')
        if r.returncode == 0 and raw_t:
            cand = Path(raw_t).expanduser()
            if cand.exists():
                res_p = cand.resolve()
    except Exception:
        res_p = None
    _LNK_TARGET_CACHE[ck] = res_p
    return res_p


def is_frozen() -> bool:
    """Return True when executing from a compiled PyInstaller/Nuitka executable."""
    return bool(getattr(sys, "frozen", False))


def ensure_app_launch_shortcut(
    app_root: str | Path,
    *,
    exe_name: str = "AI_Primer_Agent.exe",
    shortcut_name: str = "AI_Primer_Agent.lnk",
) -> Path | None:
    """Create or refresh a copyable Windows .lnk shortcut alongside AI_Primer_Agent.exe.

    Users can copy this shortcut into any project folder; launching it opens that folder as the
    working folder (process CWD + Active Project) while keeping Software/Data/LocalLLM at app_root.
    """
    if sys.platform != "win32":
        return None
    root = Path(app_root).expanduser().resolve()
    exe_path = root / exe_name
    if not exe_path.is_file():
        return None
    lnk_path = root / shortcut_name
    import subprocess

    def _ps_q(s: str) -> str:
        return "'" + str(s).replace("'", "''") + "'"

    ps_cmd = (
        "$w = New-Object -ComObject WScript.Shell; "
        f"$s = $w.CreateShortcut({_ps_q(str(lnk_path))}); "
        f"$s.TargetPath = {_ps_q(str(exe_path))}; "
        "$s.WorkingDirectory = ''; "
        f"$s.IconLocation = {_ps_q(str(exe_path) + ',0')}; "
        "$s.Description = 'Launch AI Primer Agent in the folder where this shortcut is stored (copy to any project folder).'; "
        "$s.Save()"
    )
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return lnk_path if (r.returncode == 0 and lnk_path.is_file()) else None
    except Exception:
        return None


def get_install_root() -> Path:
    """Return the executable/repo installation directory (where AI_Primer_Agent.exe & shared Software/LocalLLM live)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_app_root() -> Path:
    """Return the active working root: shortcut's folder when launched via .lnk/--work-dir, else install root."""
    sc_dir = get_launch_shortcut_dir()
    if sc_dir is not None and sc_dir.is_dir():
        return sc_dir
    return get_install_root()


def get_bundle_root() -> Path:
    """Return the read-only bundled assets root (sys._MEIPASS when frozen)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bin_dir() -> Path:
    """Return directory containing bin/ helper scripts (prefers APP_ROOT\\bin, then install root, then sys._MEIPASS)."""
    for base in (get_app_root(), get_install_root(), get_bundle_root()):
        cand = base / "bin"
        if cand.is_dir():
            return cand
    return get_bundle_root()


def resolve_runtime_helper(filename: str) -> Path:
    """Resolve a helper script (e.g. gemini_relay_node.cjs) OUTSIDE sys._MEIPASS so child processes never lock _MEI*."""
    app_cand = get_app_root() / "bin" / filename
    if app_cand.is_file():
        return app_cand
    inst_cand = get_install_root() / "bin" / filename
    if inst_cand.is_file():
        return inst_cand
    bun_cand = get_bundle_root() / "bin" / filename
    if not bun_cand.is_file():
        return app_cand
    if not is_frozen():
        return bun_cand
    import os
    cache_dir = get_portable_data_dir() / "runtime" if is_portable_install() else (
        Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "DevHub" / "runtime"
    )
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        dst = cache_dir / filename
        if (not dst.is_file()) or (dst.stat().st_size != bun_cand.stat().st_size):
            shutil.copy2(bun_cand, dst)
        return dst
    except OSError:
        return bun_cand


def clean_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build a child-process environment free of PyInstaller sys._MEIPASS paths to prevent _MEI* cleanup locks."""
    import os
    env = os.environ.copy()
    meipass = str(getattr(sys, "_MEIPASS", "") or "").strip()
    if meipass:
        mei_norm = os.path.normcase(os.path.normpath(meipass))
        for k in ("_MEIPASS2", "PYI_APPLICATION_HOME_DIR", "TCL_LIBRARY", "TK_LIBRARY"):
            val = env.get(k, "")
            if k in ("_MEIPASS2", "PYI_APPLICATION_HOME_DIR") or (val and os.path.normcase(os.path.normpath(val)).startswith(mei_norm)):
                env.pop(k, None)
        for path_var in ("PATH", "Path", "PYTHONPATH"):
            if path_var in env and env[path_var]:
                parts = [
                    p for p in env[path_var].split(os.pathsep)
                    if p and not os.path.normcase(os.path.normpath(p)).startswith(mei_norm)
                ]
                env[path_var] = os.pathsep.join(parts)
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if extra:
        env.update(extra)
    return env


@contextmanager
def isolated_child_dll_dir():
    """Temporarily clear Windows SetDllDirectoryW(sys._MEIPASS) while spawning a child process.

    Prevents detached/long-lived children (e.g. llama-server.exe, node.exe, conhost.exe) from
    inheriting PyInstaller's _MEI* DLL search directory and locking VCRUNTIME140*.dll on exit.
    """
    if sys.platform != "win32" or not is_frozen():
        yield
        return
    with _DLL_DIR_LOCK:
        prev_dir = ""
        restored = False
        k32 = None
        try:
            k32 = ctypes.windll.kernel32
            buf = ctypes.create_unicode_buffer(1024)
            n = int(k32.GetDllDirectoryW(len(buf), buf) or 0)
            if 0 < n < len(buf):
                prev_dir = buf.value
            k32.SetDllDirectoryW(None)
            restored = True
        except Exception:
            k32 = None
        try:
            yield
        finally:
            if restored and k32 is not None:
                try:
                    k32.SetDllDirectoryW(prev_dir or None)
                except Exception:
                    pass


def _is_pid_alive(pid: int) -> bool:
    if int(pid or 0) <= 0:
        return False
    if sys.platform == "win32":
        try:
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return int(code.value) == 259  # STILL_ACTIVE
                return True
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def mark_current_meipass() -> Path | None:
    """Stamp the active PyInstaller sys._MEIPASS directory with our PID marker for safe orphan cleanup."""
    if not is_frozen():
        return None
    meipass = str(getattr(sys, "_MEIPASS", "") or "").strip()
    if not meipass:
        return None
    marker = Path(meipass) / _MEI_MARKER_NAME
    try:
        marker.write_text(str(os.getpid()), encoding="utf-8")
        return marker
    except OSError:
        return None


def register_temp_path(path: str | Path) -> Path:
    """Register a session-created temporary file or folder for automatic removal on app exit."""
    p = Path(path)
    with _TEMP_PATHS_LOCK:
        _REGISTERED_TEMP_PATHS.add(p)
    return p


def _remove_path_best_effort(p: Path) -> bool:
    try:
        if p.is_symlink() or p.is_file():
            p.unlink(missing_ok=True)
            return not p.exists()
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
            return not p.exists()
    except OSError:
        return False
    return False


def cleanup_temp_artifacts(
    *,
    temp_dir: str | Path | None = None,
    include_stale_mei: bool = True,
    min_age_sec: float = 60.0,
) -> dict[str, int]:
    """Remove session-registered temp files/folders plus stale unlocked AI Primer Agent temp & _MEI* orphans."""
    removed_session = 0
    removed_app = 0
    removed_mei = 0
    now = time.time()

    with _TEMP_PATHS_LOCK:
        reg = list(_REGISTERED_TEMP_PATHS)
        _REGISTERED_TEMP_PATHS.clear()
    for p in reg:
        if _remove_path_best_effort(p):
            removed_session += 1

    tbase = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    if not tbase.is_dir():
        return {"session": removed_session, "app": removed_app, "mei": removed_mei}

    cur_mei = ""
    if is_frozen():
        mp = str(getattr(sys, "_MEIPASS", "") or "").strip()
        if mp:
            cur_mei = os.path.normcase(os.path.normpath(mp))

    try:
        entries = list(tbase.iterdir())
    except OSError:
        entries = []

    for ent in entries:
        name = ent.name
        low = name.lower()
        try:
            age = max(0.0, now - ent.stat().st_mtime)
        except OSError:
            continue

        if any(low.startswith(pref) for pref in _APP_TEMP_PREFIXES) or name in _APP_TEMP_EXACT:
            if age >= min_age_sec and _remove_path_best_effort(ent):
                removed_app += 1
            continue

        if include_stale_mei and name.startswith("_MEI") and ent.is_dir():
            if cur_mei and os.path.normcase(os.path.normpath(str(ent))) == cur_mei:
                continue
            marker = ent / _MEI_MARKER_NAME
            should_prune = False
            if marker.is_file():
                try:
                    owner_pid = int(marker.read_text(encoding="utf-8").strip() or "0")
                except Exception:
                    owner_pid = 0
                if owner_pid != os.getpid() and not _is_pid_alive(owner_pid):
                    should_prune = True
            elif age >= min_age_sec:
                # Legacy orphan signature from prior builds: empty _MEI* or only VCRUNTIME140*.dll left behind
                try:
                    children = [c.name.lower() for c in ent.iterdir()]
                except OSError:
                    children = None
                if children is not None and (len(children) == 0 or set(children).issubset(_LEGACY_MEI_LOCK_FILES)):
                    should_prune = True
            if should_prune and _remove_path_best_effort(ent):
                removed_mei += 1

    return {"session": removed_session, "app": removed_app, "mei": removed_mei}


def get_sysadmin_bin_dir() -> Path:
    """Return directory containing SysAdmin helper scripts (sysadmin-run.ps1, ssh-dpapi.ps1, etc.)."""
    for base in (get_app_root(), get_install_root()):
        cand = base / "SysAdmin" / "bin"
        if (cand / "sysadmin-run.ps1").is_file():
            return cand
    bun_cand = get_bundle_root() / "SysAdmin" / "bin"
    if bun_cand.is_dir():
        return bun_cand
    return get_app_root() / "SysAdmin" / "bin"


def get_templates_root() -> Path:
    """Return Templates root (<APP_ROOT>\\Templates), falling back to install root then bundled templates."""
    for base in (get_app_root(), get_install_root(), get_bundle_root()):
        tpl = base / "Templates"
        if (tpl / "_Common").is_dir():
            return tpl
    bun_tpl = get_bundle_root() / "Templates"
    if bun_tpl.is_dir():
        return bun_tpl
    for base in (get_app_root(), get_install_root(), get_bundle_root()):
        leg = base / "Projects" / "Templates"
        if (leg / "_Common").is_dir() or leg.is_dir():
            return leg
    return get_app_root() / "Templates"


SOFTWARE_DIRNAME = "Software"
THIRD_PARTY_TOOL_DIRS: tuple[str, ...] = (
    "Cline",
    "DebugTools",
    "ExcelCLI",
    "Git",
    "NodeJS",
    "OpenSSH",
    "Python",
    "Thonny",
    "WP-CLI",
    "XAMPP",
)


def get_software_dir(portable_root: Path | None = None) -> Path:
    """Return <APP_ROOT>\\Software containing bundled 3rd-party software (LocalLLM stays at root)."""
    root = Path(portable_root) if portable_root else get_app_root()
    return root / SOFTWARE_DIRNAME


def is_shortcut_work_root(root: Path | None = None) -> bool:
    """Return True strictly when launched via a .lnk/--work-dir shortcut into a folder other than install root."""
    sc = get_launch_shortcut_dir()
    if sc is None:
        return False
    inst = get_install_root().resolve()
    eff = Path(root).resolve() if root is not None else get_app_root().resolve()
    return eff == sc.resolve() and eff != inst


def _search_roots(portable_root: Path | None = None) -> list[Path]:
    """Return [active_root] plus [install_root] strictly when active_root is a shortcut work root."""
    root = Path(portable_root).resolve() if portable_root else get_app_root().resolve()
    if is_shortcut_work_root(root):
        return [root, get_install_root().resolve()]
    return [root]


def resolve_software_path(rel_path: str | Path, portable_root: Path | None = None) -> Path:
    """Resolve a 3rd-party tool path under <APP_ROOT>\\Software\\<rel>, falling back to <EXE_ROOT>\\Software\\<rel>."""
    roots = _search_roots(portable_root)
    rel = Path(rel_path)
    for r in roots:
        sw_cand = r / SOFTWARE_DIRNAME / rel
        if sw_cand.exists():
            return sw_cand
        leg_cand = r / rel
        if leg_cand.exists():
            return leg_cand
    return roots[0] / SOFTWARE_DIRNAME / rel


def find_portable_python(portable_root: Path | None = None, require_venv: bool = False) -> str:
    """Locate a real python.exe (never a frozen GUI .exe) checking APP_ROOT\\Software\\ then install root."""
    roots = _search_roots(portable_root)
    candidates: list[Path] = []
    for r in roots:
        candidates.extend([
            r / SOFTWARE_DIRNAME / "Thonny" / "python.exe",
            r / "Thonny" / "python.exe",
        ])
    if not require_venv:
        for r in roots:
            candidates.extend([
                r / SOFTWARE_DIRNAME / "Python" / "python.exe",
                r / "Python" / "python.exe",
            ])
    if not is_frozen():
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            candidates.append(exe.with_name("python.exe"))
        else:
            candidates.append(exe)
    for c in candidates:
        if c.is_file():
            return str(c)
    for name in ("python", "python3"):
        w = shutil.which(name)
        if w:
            return w
    if require_venv:
        for r in roots:
            for cand in (r / SOFTWARE_DIRNAME / "Python" / "python.exe", r / "Python" / "python.exe"):
                if cand.is_file():
                    return str(cand)
    return ""


def find_portable_node(portable_root: Path | None = None) -> str:
    """Locate portable Software\\NodeJS\\node.exe across active root & install root, falling back to PATH node."""
    for r in _search_roots(portable_root):
        for cand in (r / SOFTWARE_DIRNAME / "NodeJS" / "node.exe", r / "NodeJS" / "node.exe"):
            if cand.is_file():
                return str(cand)
    return shutil.which("node") or ""


def get_portable_cline_home(portable_root: Path | None = None) -> Path:
    """Return the portable Cline CLI home (checks <APP_ROOT>\\Software\\Cline then <EXE_ROOT>\\Software\\Cline)."""
    return resolve_software_path("Cline", portable_root)


def get_portable_cline_data_dir(portable_root: Path | None = None) -> Path:
    """Return project-isolated Cline data dir (prefers <root>\\Software\\Cline\\data, else <root>\\Data\\cline_data when shortcut-launched)."""
    root = Path(portable_root).resolve() if portable_root else get_app_root().resolve()
    sw_d = root / SOFTWARE_DIRNAME / "Cline" / "data"
    if sw_d.is_dir():
        return sw_d
    leg_d = root / "Cline" / "data"
    if leg_d.is_dir():
        return leg_d
    if root != get_install_root().resolve():
        return root / "Data" / "cline_data"
    return sw_d


def is_portable_install(app_root: Path | None = None) -> bool:
    """Return True when running as a frozen setup or self-contained portable install."""
    root = Path(app_root) if app_root else get_app_root()
    if is_frozen():
        return True
    if (root / ".portable_install").is_file():
        return True
    if (root / "Data" / "hub.db").is_file():
        return True
    return False


def get_portable_data_dir(app_root: Path | None = None) -> Path:
    """Return <APP_ROOT>\\Data for self-contained portable installations."""
    root = Path(app_root) if app_root else get_app_root()
    return root / "Data"


def get_default_db_path(app_root: Path | None = None) -> Path:
    """Return SQLite DB path: <APP_ROOT>\\Data\\hub.db for self-contained installs, else %LOCALAPPDATA%\\DevHub\\hub.db."""
    import os
    root = Path(app_root) if app_root else get_app_root()
    if is_portable_install(root):
        return get_portable_data_dir(root) / "hub.db"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DevHub" / "hub.db"


def get_default_vault_path(app_root: Path | None = None) -> Path:
    """Return DPAPI vault path: <APP_ROOT>\\Data\\vault.dpapi for self-contained installs, else %LOCALAPPDATA%\\DevHub\\vault.dpapi."""
    import os
    root = Path(app_root) if app_root else get_app_root()
    if is_portable_install(root):
        return get_portable_data_dir(root) / "vault.dpapi"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DevHub" / "vault.dpapi"


def ensure_portable_cline_home(portable_root: Path | None = None) -> Path:
    """Ensure isolated Cline data/settings & skills exist and mirror bundled Skills non-destructively."""
    root = Path(portable_root) if portable_root else get_app_root()
    data_d = get_portable_cline_data_dir(root)
    home = data_d.parent
    (data_d / "settings").mkdir(parents=True, exist_ok=True)
    sk_dst = home / "skills"
    sk_dst.mkdir(parents=True, exist_ok=True)
    sk_src = next((r / "Skills" for r in _search_roots(root) if (r / "Skills").is_dir()), root / "Skills")
    if sk_src.is_dir():
        for ent in sk_src.iterdir():
            if ent.is_dir() and (ent / "SKILL.md").is_file():
                dst = sk_dst / ent.name
                if not dst.exists():
                    try:
                        shutil.copytree(ent, dst)
                    except OSError:
                        pass
    return home
