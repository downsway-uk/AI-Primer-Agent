"""Cross-platform software catalog, status detector, and Portable/Install runner
for SysAdmin Hub (WinUtil-inspired Setup tab). Pure Python 3 stdlib."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
import zipfile
from pathlib import Path
from typing import Callable

IS_WINDOWS = platform.system() == "Windows"
if IS_WINDOWS:
    import winreg
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_UA = {"User-Agent": "SysAdminHub/1.0", "Accept": "application/vnd.github+json"}


def _find_system_curl() -> str:
    """Locate Microsoft-signed System32 curl.exe first on Windows (Schannel, AV-safe)."""
    if IS_WINDOWS:
        sys_curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        if sys_curl.is_file():
            return str(sys_curl)
        w = shutil.which("curl.exe")
        if w:
            return w
    return shutil.which("curl") or ""


def _is_external_https(url: str) -> bool:
    low = (url or "").strip().lower()
    return low.startswith("https://") and not low.startswith(("https://127.0.0.1", "https://localhost"))


def _curl_base_args(curl_exe: str, timeout: float = 20.0, headers: dict[str, str] | None = None) -> list[str]:
    args = [
        curl_exe, "-sSL", "--fail",
        "--retry", "2", "--retry-delay", "1",
        "--connect-timeout", str(min(15, max(5, int(timeout)))),
        "--max-time", str(max(10, int(timeout))),
    ]
    if IS_WINDOWS:
        args.append("--ssl-no-revoke")
    for k, v in (headers or {}).items():
        args.extend(["-H", f"{k}: {v}"])
    return args


def _curl_get_bytes(url: str, headers: dict[str, str] | None = None, timeout: float = 20.0) -> bytes:
    curl_exe = _find_system_curl()
    if not curl_exe:
        raise RuntimeError("curl executable not available.")
    args = _curl_base_args(curl_exe, timeout=timeout, headers=headers) + [url]
    res = subprocess.run(args, capture_output=True, timeout=max(15, int(timeout) + 10), creationflags=_NO_WIN)
    if res.returncode != 0:
        err = (res.stderr or b"").decode("utf-8", errors="replace").strip()
        raise RuntimeError(err or f"curl exited with code {res.returncode}")
    return bytes(res.stdout or b"")


def http_get_bytes(url: str, headers: dict[str, str] | None = None, timeout: float = 20.0) -> bytes:
    """Fetch bytes via Windows Schannel curl.exe for external HTTPS (AV-safe) with urllib fallback."""
    hdrs = dict(headers or {})
    if not any(k.lower() == "user-agent" for k in hdrs):
        hdrs["User-Agent"] = _BROWSER_UA
    if IS_WINDOWS and _is_external_https(url) and _find_system_curl():
        try:
            return _curl_get_bytes(url, headers=hdrs, timeout=timeout)
        except Exception as curl_ex:
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=hdrs), timeout=timeout) as resp:
                    return resp.read()
            except Exception:
                raise RuntimeError(f"HTTPS request failed for {url}: {curl_ex}") from curl_ex

    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdrs), timeout=timeout) as resp:
            return resp.read()
    except Exception:
        if _is_external_https(url) and _find_system_curl():
            return _curl_get_bytes(url, headers=hdrs, timeout=timeout)
        raise


def http_get_text(url: str, headers: dict[str, str] | None = None, timeout: float = 20.0) -> str:
    return http_get_bytes(url, headers=headers, timeout=timeout).decode("utf-8", errors="replace")


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 20.0):
    return json.loads(http_get_text(url, headers=headers, timeout=timeout))


def http_get_final_url(url: str, headers: dict[str, str] | None = None, timeout: float = 12.0) -> str:
    """Follow redirects (HEAD) and return the final effective URL (AV-safe)."""
    hdrs = dict(headers or {})
    if not any(k.lower() == "user-agent" for k in hdrs):
        hdrs["User-Agent"] = _BROWSER_UA
    curl_exe = _find_system_curl()
    if IS_WINDOWS and _is_external_https(url) and curl_exe:
        args = _curl_base_args(curl_exe, timeout=timeout, headers=hdrs) + ["-I", "-o", os.devnull, "-w", "%{url_effective}", url]
        res = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=max(12, int(timeout) + 5), creationflags=_NO_WIN)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers=hdrs), timeout=timeout) as r:
            return str(r.geturl() or url)
    except Exception:
        if curl_exe and _is_external_https(url):
            args = _curl_base_args(curl_exe, timeout=timeout, headers=hdrs) + ["-I", "-o", os.devnull, "-w", "%{url_effective}", url]
            res = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 timeout=max(12, int(timeout) + 5), creationflags=_NO_WIN)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        raise

CATEGORIES = [
    "Core Dependencies",
    "SysAdmin Companion Apps",
    "Open-Source Alternatives",
    "Local LLM Servers",
]

CATALOG: list[dict] = [
    {"id": "python", "cat": "Core Dependencies", "name": "Python 3", "cmd": "python",
     "portable_rel": r"Thonny\python.exe", "winget": "Python.Python.3.12",
     "installer_resolver": "python_win",
     "modes": ["install"], "url": "https://www.python.org/downloads/"},
    {"id": "nodejs", "cat": "Core Dependencies", "name": "Node.js LTS", "cmd": "node",
     "reg_name": r"^Node\.js", "winget": "OpenJS.NodeJS.LTS",
     "installer_resolver": "nodejs_lts",
     "modes": ["install"], "url": "https://nodejs.org/"},
    {"id": "cline", "cat": "Core Dependencies", "name": "Cline CLI (npm)", "cmd": "cline",
     "npm": "cline", "modes": ["install", "portable"]},
    {"id": "git", "cat": "Core Dependencies", "name": "Git / Git Bash", "cmd": "git",
     "reg_name": r"^Git\b", "github": "git-for-windows/git",
     "installer_re": r"^Git-.*-64-bit\.exe$", "winget": "Git.Git",
     "modes": ["install"], "url": "https://git-scm.com/downloads"},
    {"id": "openssh", "cat": "Core Dependencies", "name": "OpenSSH Client (ssh/scp)", "cmd": "ssh",
     "extra_paths": [r"C:\Windows\System32\OpenSSH\ssh.exe"], "modes": ["install"]},

    {"id": "vscodium", "cat": "SysAdmin Companion Apps", "name": "VSCodium", "cmd": "codium",
     "portable_rel": r"VSCodium\VSCodium.exe", "portable_dir": "VSCodium", "reg_name": r"VSCodium",
     "github": "VSCodium/vscodium", "asset_re": r"VSCodium-win32-x64-.*\.zip$",
     "installer_re": r"^VSCodiumUserSetup-x64-.*\.exe$",
     "winget": "VSCodium.VSCodium", "modes": ["portable", "install"]},
    {"id": "notepadpp", "cat": "SysAdmin Companion Apps", "name": "Notepad++", "cmd": "notepad++",
     "portable_rel": r"Notepad++\notepad++.exe", "portable_dir": "Notepad++", "reg_name": r"Notepad\+\+",
     "github": "notepad-plus-plus/notepad-plus-plus", "asset_re": r"npp\..*\.portable\.x64\.zip$",
     "installer_re": r"^npp\..*\.Installer\.x64\.exe$",
     "winget": "Notepad++.Notepad++", "modes": ["portable", "install"]},
    {"id": "pwsh", "cat": "SysAdmin Companion Apps", "name": "PowerShell 7", "cmd": "pwsh",
     "portable_rel": r"PowerShell7\pwsh.exe", "portable_dir": "PowerShell7", "reg_name": r"^PowerShell 7",
     "github": "PowerShell/PowerShell", "asset_re": r"PowerShell-.*-win-x64\.zip$",
     "installer_re": r"^PowerShell-.*(?:-win-x64\.msi|\.msixbundle)$",
     "winget": "Microsoft.PowerShell", "modes": ["portable", "install"]},
    {"id": "winscp", "cat": "SysAdmin Companion Apps", "name": "WinSCP (GUI SFTP)", "cmd": "winscp",
     "portable_rel": r"WinSCP\WinSCP.exe", "portable_dir": "WinSCP", "reg_name": r"WinSCP", "winget": "WinSCP.WinSCP",
     "installer_url": "https://sourceforge.net/projects/winscp/files/latest/download",
     "installer_name": "WinSCP-Setup.exe",
     "modes": ["portable", "install"], "url": "https://winscp.net/eng/download.php"},
    {"id": "wt", "cat": "SysAdmin Companion Apps", "name": "Windows Terminal", "cmd": "wt",
     "portable_rel": r"WindowsTerminal\wt.exe", "portable_dir": "WindowsTerminal",
     "github": "microsoft/terminal", "asset_re": r"Microsoft\.WindowsTerminal_.*_x64\.zip$",
     "installer_re": r"^Microsoft\.WindowsTerminal_.*8wekyb3d8bbwe\.msixbundle$",
     "winget": "Microsoft.WindowsTerminal", "modes": ["portable", "install"]},

    {"id": "zed", "cat": "Open-Source Alternatives", "name": "Zed Editor (vs VSCodium)", "cmd": "zed",
     "extra_paths": [r"%LOCALAPPDATA%\Programs\Zed\Zed.exe"], "reg_name": r"^Zed\b", "github": "zed-industries/zed",
     "installer_re": r"^Zed-x86_64\.exe$",
     "winget": "ZedIndustries.Zed", "modes": ["install"], "url": "https://zed.dev/download"},
    {"id": "neovim", "cat": "Open-Source Alternatives", "name": "Neovim (vs VSCodium)", "cmd": "nvim",
     "portable_rel": r"Neovim\nvim-win64\bin\nvim.exe", "portable_dir": "Neovim",
     "github": "neovim/neovim", "asset_re": r"nvim-win64\.zip$",
     "installer_re": r"^nvim-win64\.msi$",
     "winget": "Neovim.Neovim", "modes": ["portable", "install"]},
    {"id": "opencode", "cat": "Open-Source Alternatives", "name": "OpenCode CLI (vs Cline)", "cmd": "opencode",
     "npm": "@opencode/cli@latest", "modes": ["install", "portable"]},
    {"id": "aider", "cat": "Open-Source Alternatives", "name": "Aider CLI (vs Cline)", "cmd": "aider",
     "pip": "aider-chat", "modes": ["install", "portable"]},

    {"id": "jan", "cat": "Local LLM Servers", "name": "Jan (Native Web Search :1337)", "cmd": "jan",
     "extra_paths": [r"%LOCALAPPDATA%\Programs\Jan\Jan-Desktop.exe", r"%LOCALAPPDATA%\Programs\jan\Jan.exe"],
     "reg_name": r"^Jan\b", "port": 1337, "github": "menloresearch/jan",
     "installer_re": r"^Jan_.*_x64-setup\.exe$", "winget": "Jan.Jan",
     "modes": ["install"], "url": "https://jan.ai/download"},
    {"id": "anythingllm", "cat": "Local LLM Servers", "name": "AnythingLLM (Native Web :3001)", "cmd": "anythingllm",
     "extra_paths": [r"%LOCALAPPDATA%\Programs\anythingllm-desktop\AnythingLLM.exe"],
     "reg_name": r"AnythingLLM", "port": 3001, "github": "Mintplex-Labs/anything-llm",
     "installer_re": r"^AnythingLLMDesktop\.exe$", "winget": "MintplexLabs.AnythingLLM",
     "modes": ["install"], "url": "https://anythingllm.com/desktop"},
    {"id": "openwebui", "cat": "Local LLM Servers", "name": "Open WebUI (Native Web :8080)", "cmd": "open-webui",
     "pip": "open-webui", "reg_name": r"Open WebUI", "port": 8080,
     "modes": ["install", "portable"], "url": "https://github.com/open-webui/open-webui"},
]

# (pre_install_note, post_install_note) per software item
NOTES: dict[str, tuple[str, str]] = {
    "python": (
        "No prerequisites. Portable Thonny bundles Python 3; for system-wide install, check 'Add python.exe to PATH' in the installer.",
        "Ready to use. SysAdmin Hub runs automatically on portable Thonny Python 3 or system Python 3.",
    ),
    "nodejs": (
        "Required before installing Cline CLI or OpenCode CLI. Restart SysAdmin Hub after installing Node.js so PATH updates.",
        "Ready to use. Node.js/npm powers Cline CLI, OpenCode CLI, and local MCP servers (DuckDuckGo).",
    ),
    "cline": (
        "Requires Node.js LTS (npm) installed first. Installs globally via 'npm install -g cline'.",
        "Ready to use in Console (Cline) and Native TUI. Use 'Switch LLM...' in the header to choose a local or cloud model.",
    ),
    "git": (
        "No prerequisites. During install, keep 'Git Bash Here' enabled for VSCodium/Cline terminal compatibility.",
        "Ready to use. Git Bash is automatically detected by SysAdmin scripts and VSCodium.",
    ),
    "openssh": (
        "Built into Windows 10 1809+ / Windows 11. If missing, enable Optional Feature 'OpenSSH Client' in Windows Settings (Admin).",
        "Ready to use. Built-in ssh.exe/scp.exe/sftp.exe power zero-key DPAPI Linux & macOS connections.",
    ),
    "vscodium": (
        "Portable mode extracts cleanly into Target Folder with zero admin rights. Install mode uses winget or portable ZIP fallback.",
        "Launch via the header 'VSCodium' button or launch_codium.bat. Reload VSCodium after switching LLMs.",
    ),
    "notepadpp": (
        "Portable mode extracts directly into Target Folder with zero admin rights.",
        "Ready to use for fast config/log editing without launching a full IDE.",
    ),
    "pwsh": (
        "Portable mode extracts PowerShell 7 into Target Folder. Windows PowerShell 5.1 is already built into Windows.",
        "Ready to use. SysAdmin scripts support both Windows PowerShell 5.1 and PowerShell 7.",
    ),
    "winscp": (
        "Optional GUI SFTP/SCP client (CLI scp.exe/sftp.exe are already built into Windows). Without winget, opens winscp.net.",
        "Ready to use for visual drag-and-drop SFTP transfers to Linux/macOS targets.",
    ),
    "wt": (
        "Pre-installed on standard Windows 11; optional on Windows 10/Server/LTSC. Portable ZIP extracts into Target Folder.",
        "Ready to use. 'Native TUI' automatically launches inside Windows Terminal when available.",
    ),
    "zed": (
        "Open-source (GPL-3.0) Rust editor alternative to VSCodium. Without winget, opens zed.dev/download.",
        "Ready to use as a fast, lightweight editor alongside SysAdmin Hub.",
    ),
    "neovim": (
        "Open-source (Apache-2.0) terminal editor alternative to VSCodium. Portable ZIP extracts cleanly into Target Folder.",
        "Ready to use in terminal or over SSH sessions.",
    ),
    "opencode": (
        "Requires Node.js LTS (npm) installed first. Installs via 'npm install -g @opencode/cli@latest'.",
        "Select 'OpenCode' in the Console tab Agent dropdown to switch tab to Console (OpenCode) or open Native TUI.",
    ),
    "aider": (
        "Requires Python 3 with pip. Installs to user site-packages via 'pip install --user aider-chat'.",
        "Select 'Aider' in the Console tab Agent dropdown to use Aider or launch its Native TUI.",
    ),
    "jan": (
        "Open-source local LLM server with native web search. Without winget, opens jan.ai/download for the desktop installer.",
        "First-time setup inside Jan: download/load a model, open Settings -> Local API Server (:1337), turn ON auto-start & Start Server, then select Jan in 'Switch LLM...'.",
    ),
    "anythingllm": (
        "Open-source (MIT) local LLM desktop app with built-in Agent web search. Without winget, opens anythingllm.com/desktop.",
        "First-time setup inside AnythingLLM: load a local model, enable Developer API (:3001) & copy API key into 'Switch LLM...' -> AnythingLLM Desktop.",
    ),
    "openwebui": (
        "Requires Python 3 (3.11/3.12 recommended) with pip. Installs via 'pip install --user open-webui' (large download).",
        "Click 'Start' (or enable Auto-Start) to run 'open-webui serve' on :8080, enable Web Search in Admin Settings, then select Open WebUI in 'Switch LLM...'.",
    ),
}


def get_item_note(item: dict, state: str) -> str:
    """Return formatted Pre-Install or Post-Install guidance based on current state."""
    pre, post = NOTES.get(item["id"], ("No special prerequisites.", "Installed and ready to use."))
    if state == "missing":
        return f"[Pre-Install - {item['name']}]  {pre}"
    return f"[Post-Install - {item['name']}]  {post}"


def has_winget() -> bool:
    return bool(shutil.which("winget"))


def _in_win_registry(pattern: str) -> str:
    """Return matching executable/icon path (or '1') if installed in Windows Uninstall registry."""
    if not IS_WINDOWS or not pattern:
        return ""
    rx = re.compile(pattern, re.I)
    subkeys = (
        r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
        r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
    )
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in subkeys:
            try:
                with winreg.OpenKey(hive, sub) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sk:
                                name, _ = winreg.QueryValueEx(sk, "DisplayName")
                                if name and rx.search(str(name)):
                                    try:
                                        icon, _ = winreg.QueryValueEx(sk, "DisplayIcon")
                                        exe = str(icon).split(",")[0].strip().strip('"')
                                        if exe and Path(exe).is_file():
                                            return exe
                                    except OSError:
                                        pass
                                    return "1"
                        except OSError:
                            continue
            except OSError:
                continue
    return ""


def resolve_executable(item: dict, portable_root: Path) -> str:
    """Resolve an installed component's executable path across portable/PATH/registry."""
    rel = item.get("portable_rel")
    if rel and (portable_root / rel).is_file():
        return str(portable_root / rel)
    for ep in item.get("extra_paths", []):
        p = Path(os.path.expandvars(ep))
        if p.is_file():
            return str(p)
    if item.get("cmd"):
        w = shutil.which(item["cmd"])
        if w:
            return w
    if item.get("reg_name"):
        reg_hit = _in_win_registry(item["reg_name"])
        if reg_hit and reg_hit != "1":
            return reg_hit
    return ""


def start_server(item: dict, portable_root: Path) -> str:
    """Launch an installed local LLM server detached."""
    exe = resolve_executable(item, portable_root)
    if not exe:
        raise RuntimeError(f"Could not locate executable for {item['name']}.")
    if item["id"] == "openwebui":
        subprocess.Popen([exe, "serve"], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    else:
        subprocess.Popen([exe], cwd=str(Path(exe).parent))
    return f"Launched {Path(exe).name} (port :{item.get('port', '')})."


_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def get_autostart(item_id: str) -> bool:
    """Return True if SysAdmin_LLM_<id> is registered in Windows per-user Startup."""
    if not IS_WINDOWS:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, f"SysAdmin_LLM_{item_id}")
            return bool(str(val).strip())
    except OSError:
        return False


def _find_pythonw(portable_root: Path) -> str:
    cands = [portable_root / r"Thonny\pythonw.exe", portable_root / r"Python\pythonw.exe"]
    if not getattr(sys, "frozen", False):
        cands.append(Path(sys.executable).with_name("pythonw.exe"))
    for cand in cands:
        if cand.is_file():
            return str(cand)
    return shutil.which("pythonw") or ("" if getattr(sys, "frozen", False) else sys.executable)


def set_autostart(item: dict, enabled: bool, portable_root: Path) -> bool:
    """Enable or disable silent/minimized Windows per-user Startup for a local LLM server."""
    if not IS_WINDOWS:
        raise RuntimeError("Auto-start toggle is currently implemented for Windows.")
    val_name = f"SysAdmin_LLM_{item['id']}"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            exe = resolve_executable(item, portable_root)
            if not exe:
                raise RuntimeError(f"Cannot enable Auto-Start: executable not found for {item['name']}.")
            pyw = _find_pythonw(portable_root)
            launcher = Path(__file__).resolve().parent / "launch_llm_silent.py"
            port_arg = str(item.get("port") or 0)
            cmd_line = f'"{pyw}" "{launcher}" {item["id"]} "{exe}" {port_arg}'
            winreg.SetValueEx(k, val_name, 0, winreg.REG_SZ, cmd_line)
        else:
            try:
                winreg.DeleteValue(k, val_name)
            except FileNotFoundError:
                pass
    return get_autostart(item["id"])


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


def _proc_running(exe_name: str) -> bool:
    if not IS_WINDOWS or not exe_name:
        return False
    res = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/NH"],
        text=True, capture_output=True, creationflags=_NO_WIN,
    )
    return exe_name.lower() in (res.stdout or "").lower()


def check_item(item: dict, portable_root: Path) -> tuple[str, str]:
    """Return (state, label) where state is 'ok', 'stopped', or 'missing'."""
    found_where = ""
    rel = item.get("portable_rel")
    if rel and (portable_root / rel).is_file():
        folder = (portable_root / rel).parent.name
        same = folder.lower() in item["name"].lower()
        found_where = "OK: Portable" if same else f"OK: Portable ({folder})"
    if not found_where and item.get("cmd"):
        if shutil.which(item["cmd"]):
            found_where = "Installed"
        elif IS_WINDOWS and item.get("npm"):
            if (Path(os.environ.get("APPDATA", "")) / "npm" / f"{item['cmd']}.cmd").is_file():
                found_where = "Installed"
    if not found_where:
        for ep in item.get("extra_paths", []):
            if Path(os.path.expandvars(ep)).is_file():
                found_where = "Installed"
                break
    if not found_where and item.get("reg_name") and _in_win_registry(item["reg_name"]):
        found_where = "Installed"

    if not found_where:
        return "missing", "Not Installed"

    port = item.get("port")
    if port:
        if _port_open(int(port)):
            return "ok", f"Running :{port}"
        exe = resolve_executable(item, portable_root)
        if exe and _proc_running(Path(exe).name):
            return "stopped", "App Open - API Off"
        return "stopped", "Not Running"
    return "ok", found_where


def _run_cmd(args: list[str], log: Callable[[str], None]) -> int:
    log(f"  > {' '.join(args)}")
    res = subprocess.run(args, text=True, encoding="utf-8", errors="replace",
                         capture_output=True, creationflags=_NO_WIN)
    for line in (res.stdout + "\n" + res.stderr).splitlines():
        s = line.strip()
        if s:
            log(f"    {s[:140]}")
    return res.returncode


def resolve_github_release_asset(repo: str, asset_re: str) -> tuple[str, str]:
    """Return (download_url, asset_name) for the latest stable GitHub release asset matching asset_re."""
    rx = re.compile(asset_re, re.I)
    any_fetched = False
    last_err: Exception | None = None
    for api in (
        f"https://api.github.com/repos/{repo}/releases/latest",
        f"https://api.github.com/repos/{repo}/releases?per_page=8",
    ):
        try:
            data = http_get_json(api, headers=_UA, timeout=20)
            any_fetched = True
        except Exception as ex:
            last_err = ex
            continue
        rels = [data] if isinstance(data, dict) else list(data or [])
        for rel in rels:
            if not isinstance(rel, dict) or rel.get("draft"):
                continue
            if rel.get("prerelease") and len(rels) > 1:
                continue
            asset = next((a for a in rel.get("assets", []) if rx.search(a.get("name", ""))), None)
            if asset and asset.get("browser_download_url"):
                return str(asset["browser_download_url"]), str(asset["name"])
    # Zero-API-quota fallback: resolve latest tag via /releases/latest redirect & parse expanded_assets HTML
    try:
        final_u = http_get_final_url(f"https://github.com/{repo}/releases/latest", headers={"User-Agent": _BROWSER_UA}, timeout=15)
        if "/releases/tag/" in final_u:
            tag = final_u.split("/releases/tag/", 1)[1].split("?", 1)[0].strip("/")
            if tag:
                exp_html = http_get_text(
                    f"https://github.com/{repo}/releases/expanded_assets/{tag}",
                    headers={"User-Agent": _BROWSER_UA},
                    timeout=15,
                )
                for m in re.finditer(r'href="(/' + re.escape(repo) + r'/releases/download/[^"]+)"', exp_html, re.I):
                    rel_href = m.group(1)
                    fname = Path(rel_href.split("?", 1)[0]).name
                    if rx.search(fname):
                        return f"https://github.com{rel_href}", fname
    except Exception as ex_fb:
        if last_err is None:
            last_err = ex_fb
    if not any_fetched and last_err is not None:
        raise RuntimeError(f"Unable to reach GitHub releases for {repo}: {last_err}")
    raise RuntimeError(f"No release asset matching '{asset_re}' in {repo}.")


def _resolve_dynamic_installer(resolver_name: str) -> tuple[str, str]:
    """Resolve official direct Windows installer URL + filename for dynamic vendor endpoints."""
    ua = {"User-Agent": _BROWSER_UA}
    if resolver_name == "nodejs_lts":
        idx = http_get_json("https://nodejs.org/dist/index.json", headers=ua, timeout=20)
        lts = next((x for x in idx if x.get("lts")), None)
        if not lts or not lts.get("version"):
            raise RuntimeError("Unable to resolve latest Node.js LTS release.")
        ver = str(lts["version"])
        fname = f"node-{ver}-x64.msi"
        return f"https://nodejs.org/dist/{ver}/{fname}", fname

    if resolver_name == "dotnet_9":
        rel = http_get_json("https://builds.dotnet.microsoft.com/dotnet/release-metadata/9.0/releases.json", headers=ua, timeout=20)
        files = ((rel.get("releases") or [{}])[0].get("sdk") or {}).get("files") or []
        hit = next((f for f in files if f.get("rid") == "win-x64" and str(f.get("name", "")).lower().endswith(".exe")), None)
        if not hit or not hit.get("url"):
            raise RuntimeError("Unable to resolve latest .NET 9 SDK Windows x64 installer.")
        url = str(hit["url"])
        return url, Path(url.split("?")[0]).name or "dotnet-sdk-win-x64.exe"

    if resolver_name == "python_win":
        html = http_get_text("https://www.python.org/downloads/windows/", headers=ua, timeout=20)
        matches = re.findall(r"https://www\.python\.org/ftp/python/3\.\d+\.\d+/python-3\.\d+\.\d+-amd64\.exe", html)
        if not matches:
            raise RuntimeError("Unable to resolve Python 3 Windows amd64 installer.")
        url = matches[0]
        return url, Path(url).name

    if resolver_name == "xampp_win":
        html = http_get_text("https://www.apachefriends.org/download.html", headers=ua, timeout=20)
        matches = re.findall(r"https?://downloads\.sourceforge\.net/project/xampp/XAMPP[^\"'<> ]+installer\.exe", html, re.I)
        if not matches:
            raise RuntimeError("Unable to resolve XAMPP Windows installer URL.")
        url = matches[0].replace("http://", "https://", 1)
        return url, Path(url.split("?")[0]).name or "xampp-windows-installer.exe"

    raise RuntimeError(f"Unknown installer resolver '{resolver_name}'.")


def resolve_direct_installer(item: dict) -> tuple[str, str] | None:
    """Resolve a direct downloadable Windows installer (url, filename) without opening a webpage."""
    if item.get("github") and item.get("installer_re"):
        return resolve_github_release_asset(item["github"], item["installer_re"])
    if item.get("installer_resolver"):
        return _resolve_dynamic_installer(str(item["installer_resolver"]))
    if item.get("installer_url"):
        url = str(item["installer_url"])
        fname = str(item.get("installer_name") or "").strip() or Path(url.split("?")[0]).name or f"{item['id']}-setup.exe"
        return url, fname
    return None


def _probe_content_length(url: str, headers: dict[str, str] | None = None, timeout: float = 10.0) -> int:
    """Best-effort Content-Length probe via curl HEAD so streamed downloads can show % progress."""
    curl_exe = _find_system_curl()
    if not curl_exe:
        return 0
    try:
        args = _curl_base_args(curl_exe, timeout=timeout, headers=headers) + ["-I", url]
        res = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=max(10, int(timeout) + 4), creationflags=_NO_WIN)
        if res.returncode == 0:
            lengths = re.findall(r"(?im)^content-length:\s*(\d+)\s*$", res.stdout or "")
            if lengths:
                return int(lengths[-1])
    except Exception:
        pass
    return 0


def _curl_download_file(
    url: str,
    dest: Path,
    log: Callable[[str], None] | None = None,
    label: str = "",
    headers: dict[str, str] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event=None,
    timeout: int = 1800,
) -> Path:
    """Download a binary file atomically via Windows Schannel curl.exe with progress & cancellation."""
    curl_exe = _find_system_curl()
    if not curl_exe:
        raise RuntimeError("curl executable not available.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    if part.exists():
        try:
            part.unlink()
        except OSError:
            pass

    total = _probe_content_length(url, headers=headers, timeout=10.0) if (log or progress_cb) else 0
    args = _curl_base_args(curl_exe, timeout=timeout, headers=headers) + ["-o", str(part), url]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=_NO_WIN)
    next_mark = 10 * 1024 * 1024
    try:
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                try:
                    proc.terminate()
                    proc.wait(timeout=4)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                raise RuntimeError("Download cancelled by user.")
            if part.is_file():
                try:
                    sz = part.stat().st_size
                except OSError:
                    sz = 0
                if progress_cb:
                    progress_cb(sz, total)
                if log and sz >= next_mark:
                    mb = sz / (1024 * 1024)
                    pct = f" ({min(100, int(sz * 100 / total))}%)" if total else ""
                    log(f"    ... {mb:.1f} MB{pct}")
                    next_mark += 10 * 1024 * 1024
            time.sleep(0.25)

        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        if proc.returncode != 0:
            err_txt = stderr_bytes.decode("utf-8", errors="replace").strip()
            raise RuntimeError(err_txt or f"curl download failed (exit {proc.returncode})")
        if not part.is_file():
            raise RuntimeError(f"Download completed but output file is missing for {label or dest.name}.")
        final_sz = part.stat().st_size
        if progress_cb:
            progress_cb(final_sz, total or final_sz)
        part.replace(dest)
        return dest
    except Exception:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        raise


def _download_file_stream(url: str, dest: Path, log: Callable[[str], None], label: str = "") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"  Downloading {label or dest.name}...")
    if IS_WINDOWS and _is_external_https(url) and _find_system_curl():
        try:
            _curl_download_file(url, dest, log=log, label=label or dest.name, timeout=1800)
            sz = dest.stat().st_size if dest.is_file() else 0
            log(f"  Downloaded {dest.name} ({sz / (1024 * 1024):.1f} MB).")
            return dest
        except Exception as curl_ex:
            log(f"  [WARN] Primary curl download failed ({curl_ex}); retrying via urllib...")

    req = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA})
    downloaded = 0
    next_mark = 10 * 1024 * 1024
    try:
        with urllib.request.urlopen(req, timeout=180) as resp, open(dest, "wb") as f:
            total_hdr = resp.headers.get("Content-Length")
            total = int(total_hdr) if (total_hdr and total_hdr.isdigit()) else 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if downloaded >= next_mark:
                    mb = downloaded / (1024 * 1024)
                    pct = f" ({min(100, int(downloaded * 100 / total))}%)" if total else ""
                    log(f"    ... {mb:.1f} MB{pct}")
                    next_mark += 10 * 1024 * 1024
        log(f"  Downloaded {dest.name} ({downloaded / (1024 * 1024):.1f} MB).")
        return dest
    except Exception:
        if _is_external_https(url) and _find_system_curl():
            _curl_download_file(url, dest, log=log, label=label or dest.name, timeout=1800)
            sz = dest.stat().st_size if dest.is_file() else 0
            log(f"  Downloaded {dest.name} ({sz / (1024 * 1024):.1f} MB).")
            return dest
        raise


def _validate_installer_binary(path: Path) -> None:
    """Reject HTML landing/error pages before attempting to execute a downloaded installer."""
    size = path.stat().st_size if path.is_file() else 0
    if size < 4096:
        raise RuntimeError(f"Downloaded file '{path.name}' is too small ({size} bytes) to be a valid installer.")
    head = path.read_bytes()[:64]
    low = head.lstrip().lower()
    if low.startswith((b"<!doctype", b"<html", b"<head", b"<script")):
        raise RuntimeError(f"Download for '{path.name}' returned an HTML webpage instead of a binary installer.")
    ext = path.suffix.lower()
    if ext == ".exe" and not head.startswith(b"MZ"):
        raise RuntimeError(f"Downloaded file '{path.name}' is not a valid Windows executable (missing MZ header).")
    if ext == ".msi" and not head.startswith(b"\xd0\xcf\x11\xe0"):
        raise RuntimeError(f"Downloaded file '{path.name}' is not a valid Windows MSI package.")
    if ext in (".zip", ".msixbundle") and not head.startswith(b"PK"):
        raise RuntimeError(f"Downloaded file '{path.name}' is not a valid archive/bundle.")


def _launch_installer(path: Path, log: Callable[[str], None], portable_root: Path | None = None) -> None:
    """Initiate installation for a downloaded Windows installer or deploy a PHAR tool."""
    ext = path.suffix.lower()
    if ext == ".phar":
        target_dir = (portable_root or Path.cwd()) / "WP-CLI"
        target_dir.mkdir(parents=True, exist_ok=True)
        dest_phar = target_dir / "wp-cli.phar"
        shutil.copy2(path, dest_phar)
        (target_dir / "wp.bat").write_text(f'@echo off\r\nphp "{dest_phar}" %*\r\n', encoding="ascii")
        log(f"  [PASS] Deployed WP-CLI to {dest_phar} (+ wp.bat).")
        return
    if not IS_WINDOWS:
        log(f"  [INFO] Installer saved to {path} (manual launch required on non-Windows).")
        return
    if ext == ".msi":
        log(f"  Launching Windows Installer: msiexec /i {path.name}...")
        subprocess.Popen(["msiexec", "/i", str(path)])
    else:
        log(f"  Launching installer: {path.name}...")
        os.startfile(str(path))
    log(f"  [PASS] Installer initiated ({path}). Complete setup prompts, then click Refresh.")


def _download_and_launch_installer(
    url: str,
    filename: str,
    log: Callable[[str], None],
    portable_root: Path | None = None,
    launch: bool = True,
) -> Path:
    dl_dir = Path(tempfile.gettempdir()) / "DevHub_Installers"
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name) or "installer.exe"
    dest = dl_dir / safe_name
    _download_file_stream(url, dest, log, label=safe_name)
    _validate_installer_binary(dest)
    if launch:
        _launch_installer(dest, log, portable_root=portable_root)
    return dest


def _download_zip_url(url: str, dest_dir: Path, log: Callable[[str], None], filename: str = "portable.zip") -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sysadmin_dl_") as td:
        zpath = Path(td) / filename
        _download_file_stream(url, zpath, log, label=filename)
        _validate_installer_binary(zpath)
        log(f"  Extracting to {dest_dir}...")
        with zipfile.ZipFile(zpath) as zf:
            zf.extractall(dest_dir)


def _download_github_zip(repo: str, asset_re: str, dest_dir: Path, log: Callable[[str], None]) -> None:
    url, name = resolve_github_release_asset(repo, asset_re)
    _download_zip_url(url, dest_dir, log, filename=name)


def install_item(item: dict, mode: str, portable_root: Path, log: Callable[[str], None]) -> bool:
    """Install or deploy a single catalog component in Portable or Install mode."""
    name = item["name"]
    log(f"\n[*] {name} ({mode})...")
    if item.get("npm"):
        npm = shutil.which("npm") or shutil.which("npm.cmd")
        if not npm:
            raise RuntimeError("npm not found. Install Node.js LTS first.")
        rc = _run_cmd([npm, "install", "-g", item["npm"]], log)
        if rc != 0:
            raise RuntimeError(f"npm install failed (exit {rc}).")
        return True

    if item.get("pip"):
        rc = _run_cmd([sys.executable, "-m", "pip", "install", "--user", "--upgrade", item["pip"]], log)
        if rc != 0:
            raise RuntimeError(f"pip install failed (exit {rc}).")
        return True

    if mode == "portable":
        if item.get("github") and item.get("asset_re"):
            target_dir = portable_root / (item.get("portable_dir") or item["id"])
            _download_github_zip(item["github"], item["asset_re"], target_dir, log)
            log(f"  [PASS] Portable {name} extracted to {target_dir}.")
            return True
        if item.get("portable_zip_url"):
            target_dir = portable_root / (item.get("portable_dir") or item["id"])
            _download_zip_url(str(item["portable_zip_url"]), target_dir, log, filename=f"{item['id']}-portable.zip")
            log(f"  [PASS] Portable {name} extracted to {target_dir}.")
            return True

    if mode == "install" and item.get("winget") and has_winget():
        rc = _run_cmd([
            "winget", "install", "--id", item["winget"], "-e",
            "--accept-package-agreements", "--accept-source-agreements",
        ], log)
        if rc == 0:
            return True
        log(f"  [WARN] winget install exited {rc}; attempting direct installer download...")

    if mode == "install":
        direct = resolve_direct_installer(item)
        if direct:
            url, fname = direct
            _download_and_launch_installer(url, fname, log, portable_root=portable_root, launch=True)
            return True

    if item.get("github") and item.get("asset_re"):
        target_dir = portable_root / (item.get("portable_dir") or item["id"])
        log("  [INFO] No direct installer configured; deploying portable GitHub ZIP.")
        _download_github_zip(item["github"], item["asset_re"], target_dir, log)
        log(f"  [PASS] Extracted {name} to {target_dir}.")
        return True

    url = item.get("url")
    if url:
        log(f"  [INFO] Vendor requires interactive download page; opening: {url}")
        webbrowser.open(url)
        return True
    raise RuntimeError(f"No automated installer available for '{name}' on this machine.")


_VER_RE = re.compile(r"\d+(?:\.\d+){1,3}")
_VER_CACHE: dict[str, tuple[float, str]] = {}


def version_tuple(v: str) -> tuple[int, ...]:
    m = _VER_RE.search(v or "")
    return tuple(int(p) for p in m.group(0).split(".")) if m else ()


def _win_reg_version(pattern: str) -> str:
    if not IS_WINDOWS or not pattern:
        return ""
    rx = re.compile(pattern, re.I)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in (r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                    r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                with winreg.OpenKey(hive, sub) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sk:
                                name, _ = winreg.QueryValueEx(sk, "DisplayName")
                                if name and rx.search(str(name)):
                                    ver, _ = winreg.QueryValueEx(sk, "DisplayVersion")
                                    m = _VER_RE.search(str(ver))
                                    if m:
                                        return m.group(0)
                        except OSError:
                            continue
            except OSError:
                continue
    return ""


def get_installed_version(item: dict, portable_root: Path) -> str:
    """Detect installed version cleanly (cached 60s)."""
    iid = item["id"]
    now = time.time()
    cached = _VER_CACHE.get(iid)
    if cached and (now - cached[0]) < 60:
        return cached[1]

    ver = ""
    if iid == "vscodium":
        pkg = portable_root / r"VSCodium\resources\app\package.json"
        if pkg.is_file():
            try:
                ver = str(json.loads(pkg.read_text(encoding="utf-8")).get("version") or "")
            except Exception:
                pass
    elif iid == "notepadpp":
        ch = portable_root / r"Notepad++\change.log"
        if ch.is_file():
            m = _VER_RE.search(ch.read_text(encoding="utf-8", errors="ignore")[:200])
            ver = m.group(0) if m else ""
    elif item.get("npm") and IS_WINDOWS:
        pkg_name = item["npm"].split("@latest")[0]
        pkg_json = Path(os.environ.get("APPDATA", "")) / "npm/node_modules" / pkg_name / "package.json"
        if pkg_json.is_file():
            try:
                ver = str(json.loads(pkg_json.read_text(encoding="utf-8")).get("version") or "")
            except Exception:
                pass

    cli_flags = {
        "python": ["--version"], "nodejs": ["--version"], "cline": ["--version"],
        "git": ["--version"], "openssh": ["-V"], "pwsh": ["--version"],
        "neovim": ["--version"], "opencode": ["--version"], "aider": ["--version"],
    }
    if not ver and iid in cli_flags:
        exe = resolve_executable(item, portable_root)
        if not exe and IS_WINDOWS and item.get("npm"):
            cand = Path(os.environ.get("APPDATA", "")) / "npm" / f"{item['cmd']}.cmd"
            exe = str(cand) if cand.is_file() else ""
        if exe:
            try:
                res = subprocess.run([exe] + cli_flags[iid], text=True, capture_output=True,
                                     timeout=3, creationflags=_NO_WIN)
                m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                if m:
                    ver = m.group(0)
            except Exception:
                pass

    if not ver and item.get("reg_name"):
        ver = _win_reg_version(item["reg_name"])

    _VER_CACHE[iid] = (now, ver)
    return ver


def fetch_latest_version(item: dict, timeout: float = 5.0) -> str:
    """Fetch latest release version (npm / PyPI / zero-rate-limit GitHub redirect)."""
    try:
        if item.get("npm"):
            pkg = item["npm"].split("@latest")[0]
            url = f"https://registry.npmjs.org/{pkg}/latest"
            return str((http_get_json(url, headers=_UA, timeout=timeout) or {}).get("version") or "")
        if item.get("pip"):
            url = f"https://pypi.org/pypi/{item['pip']}/json"
            return str(((http_get_json(url, headers=_UA, timeout=timeout) or {}).get("info") or {}).get("version") or "")
        if item.get("github"):
            url = f"https://github.com/{item['github']}/releases/latest"
            final = http_get_final_url(url, headers={"User-Agent": _BROWSER_UA}, timeout=timeout)
            tag = final.rstrip("/").split("/")[-1]
            m = _VER_RE.search(tag)
            return m.group(0) if m else ""
    except Exception:
        return ""
    return ""


def _update_cache_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Temp" if IS_WINDOWS else (Path.home() / ".cache")
    return base / "SysAdmin_Sessions" / "update_cache.json"


def check_updates(portable_root: Path, force: bool = False) -> dict[str, dict]:
    """Check installed items for newer versions (6h local cache unless force=True)."""
    cpath = _update_cache_path()
    latest_cache: dict[str, str] = {}
    if not force and cpath.is_file():
        try:
            doc = json.loads(cpath.read_text(encoding="utf-8"))
            if (time.time() - float(doc.get("ts", 0))) < 21600:
                latest_cache = doc.get("latest") or {}
        except Exception:
            pass

    out: dict[str, dict] = {}
    fetched_any = False
    for item in CATALOG:
        iid = item["id"]
        st, _ = check_item(item, portable_root)
        if st == "missing":
            continue
        cur = get_installed_version(item, portable_root)
        lat = latest_cache.get(iid, "")
        if not lat and (item.get("npm") or item.get("pip") or item.get("github")):
            lat = fetch_latest_version(item)
            if lat:
                latest_cache[iid] = lat
                fetched_any = True
        has_upd = bool(cur and lat and version_tuple(lat) > version_tuple(cur))
        out[iid] = {"current": cur, "latest": lat, "has_update": has_upd}

    if fetched_any or force:
        try:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(json.dumps({"ts": time.time(), "latest": latest_cache}, indent=2), encoding="utf-8")
        except Exception:
            pass
    return out


_HEALTH_CACHE: dict[str, tuple[float, list[str]]] = {}


def get_item_health(item: dict, portable_root: Path, upd: dict | None = None) -> list[str]:
    """Return concise health diagnostics (version, warnings, errors) for an installed item."""
    iid = item["id"]
    now = time.time()
    cached = _HEALTH_CACHE.get(iid)
    if cached and (now - cached[0]) < 20 and not (upd and upd.get("has_update")):
        return cached[1]

    state, label = check_item(item, portable_root)
    exe = resolve_executable(item, portable_root)
    ver = (upd or {}).get("current") or get_installed_version(item, portable_root) or "unknown"
    lines = [f"[HEALTH] {item['name']} | Status: {label} | Version: {ver}" + (f" | {exe}" if exe else "")]

    if upd and upd.get("has_update"):
        lines.append(f"  [UPDATE] Newer release available: {upd['current']} -> {upd['latest']} (select checkbox & click 'Install / Update Selected')")
    elif upd and upd.get("latest"):
        lines.append(f"  [OK] Up to date (latest: {upd['latest']}).")

    if iid == "jan":
        if state == "stopped" and label == "App Open - API Off":
            lines.append("  [WARN] Jan-Desktop.exe is open, but Local API Server (:1337) is NOT listening. Enable Settings -> Local API Server in Jan.")
        elif state == "stopped":
            lines.append("  [WARN] Jan is not running. Click 'Start' or enable Auto-Start.")
        app_log = Path(os.environ.get("APPDATA", "")) / "Jan/data/logs/app.log"
        if app_log.is_file():
            try:
                tail = app_log.read_text(encoding="utf-8", errors="ignore").splitlines()[-80:]
                issues = [ln.strip() for ln in tail if any(k in ln for k in ("[ERROR]", "[WARN]", "app-ready not received"))]
                for iss in issues[-3:]:
                    lines.append(f"  [LOG] {iss[:150]}")
            except OSError:
                pass
    elif iid == "cline":
        for fn in ("globalState.json", "settings/cline_mcp_settings.json"):
            p = Path.home() / ".cline/data" / fn
            if not p.is_file():
                lines.append(f"  [WARN] Missing Cline config file: {p}")
            else:
                try:
                    json.loads(p.read_text(encoding="utf-8"))
                except Exception as ex:
                    lines.append(f"  [ERR] Invalid JSON in {p.name}: {ex}")
    elif item.get("port"):
        if state == "stopped":
            lines.append(f"  [WARN] Local API port :{item['port']} is not listening ({label}).")
        else:
            lines.append(f"  [OK] Local API port :{item['port']} is listening.")

    _HEALTH_CACHE[iid] = (now, lines)
    return lines

