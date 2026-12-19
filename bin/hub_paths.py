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


def is_frozen() -> bool:
    """Return True when executing from a compiled PyInstaller/Nuitka executable."""
    return bool(getattr(sys, "frozen", False))


def get_app_root() -> Path:
    """Return the writable portable root directory (sibling to the .exe when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bundle_root() -> Path:
    """Return the read-only bundled assets root (sys._MEIPASS when frozen)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bin_dir() -> Path:
    """Return directory containing bin/ helper scripts (prefers writable APP_ROOT\\bin over sys._MEIPASS)."""
    app_bin = get_app_root() / "bin"
    if app_bin.is_dir():
        return app_bin
    cand = get_bundle_root() / "bin"
    if cand.is_dir():
        return cand
    return get_bundle_root()


def resolve_runtime_helper(filename: str) -> Path:
    """Resolve a helper script (e.g. gemini_relay_node.cjs) OUTSIDE sys._MEIPASS so child processes never lock _MEI*."""
    app_cand = get_app_root() / "bin" / filename
    if app_cand.is_file():
        return app_cand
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
    app_cand = get_app_root() / "SysAdmin" / "bin"
    if (app_cand / "sysadmin-run.ps1").is_file():
        return app_cand
    bun_cand = get_bundle_root() / "SysAdmin" / "bin"
    if bun_cand.is_dir():
        return bun_cand
    return app_cand


def get_templates_root() -> Path:
    """Return Templates root (<APP_ROOT>\\Templates), preferring user-editable APP_ROOT over bundled/legacy fallbacks."""
    app_tpl = get_app_root() / "Templates"
    if (app_tpl / "_Common").is_dir():
        return app_tpl
    bun_tpl = get_bundle_root() / "Templates"
    if (bun_tpl / "_Common").is_dir() or bun_tpl.is_dir():
        return bun_tpl
    leg_app = get_app_root() / "Projects" / "Templates"
    if (leg_app / "_Common").is_dir():
        return leg_app
    leg_bun = get_bundle_root() / "Projects" / "Templates"
    if leg_bun.is_dir():
        return leg_bun
    return app_tpl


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


def resolve_software_path(rel_path: str | Path, portable_root: Path | None = None) -> Path:
    """Resolve a 3rd-party tool path under <APP_ROOT>\\Software\\<rel> first, falling back to legacy <APP_ROOT>\\<rel>."""
    root = Path(portable_root) if portable_root else get_app_root()
    rel = Path(rel_path)
    sw_cand = root / SOFTWARE_DIRNAME / rel
    if sw_cand.exists():
        return sw_cand
    leg_cand = root / rel
    if leg_cand.exists():
        return leg_cand
    return sw_cand


def find_portable_python(portable_root: Path | None = None, require_venv: bool = False) -> str:
    """Locate a real python.exe (never a frozen GUI .exe) checking Software\\ first, then legacy root."""
    root = Path(portable_root) if portable_root else get_app_root()
    candidates = [
        root / SOFTWARE_DIRNAME / "Thonny" / "python.exe",
        root / "Thonny" / "python.exe",
    ]
    if not require_venv:
        candidates.extend([
            root / SOFTWARE_DIRNAME / "Python" / "python.exe",
            root / "Python" / "python.exe",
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
        for cand in (root / SOFTWARE_DIRNAME / "Python" / "python.exe", root / "Python" / "python.exe"):
            if cand.is_file():
                return str(cand)
    return ""


def find_portable_node(portable_root: Path | None = None) -> str:
    """Locate portable <Target>\\Software\\NodeJS\\node.exe (or legacy NodeJS\\node.exe), falling back to PATH node."""
    root = Path(portable_root) if portable_root else get_app_root()
    for cand in (root / SOFTWARE_DIRNAME / "NodeJS" / "node.exe", root / "NodeJS" / "node.exe"):
        if cand.is_file():
            return str(cand)
    return shutil.which("node") or ""


def get_portable_cline_home(portable_root: Path | None = None) -> Path:
    """Return the 100% isolated portable Cline config home (<APP_ROOT>\\Software\\Cline or legacy <APP_ROOT>\\Cline)."""
    return resolve_software_path("Cline", portable_root)


def get_portable_cline_data_dir(portable_root: Path | None = None) -> Path:
    """Return the 100% isolated portable Cline data dir (<ClineHome>\\data)."""
    return get_portable_cline_home(portable_root) / "data"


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
    """Ensure <APP_ROOT>\\Cline\\{data\\settings,skills} exists and mirror bundled Skills non-destructively."""
    root = Path(portable_root) if portable_root else get_app_root()
    home = get_portable_cline_home(root)
    (home / "data" / "settings").mkdir(parents=True, exist_ok=True)
    sk_dst = home / "skills"
    sk_dst.mkdir(parents=True, exist_ok=True)
    sk_src = root / "Skills"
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
