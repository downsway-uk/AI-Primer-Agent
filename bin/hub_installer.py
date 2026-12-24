"""Portable-only software catalog and installer for AI Primer Agent.
Installs all supported components cleanly into Software\\ sub-folders under the selected
Target directory with zero system-wide installers or admin elevation required."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

import hub_paths as _hp

IDE_ROOT = _hp.get_app_root()
SYSADMIN_BIN = _hp.get_sysadmin_bin_dir()
if str(SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(SYSADMIN_BIN))

import sysadmin_installer as si  # noqa: E402
import hub_portable_llm as pllm  # noqa: E402
import hub_debug_tools as dbg_tools  # noqa: E402

register_portable_debug_mcps = dbg_tools.register_portable_debug_mcps

IS_WINDOWS = si.IS_WINDOWS
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_UA = {"User-Agent": si._BROWSER_UA}

CATEGORIES = [
    "Core Components",
    "Mandatory Tools & AI",
    "Cline Debugging Tools",
]

# Unified single-pane Software grouping & optimal display order
SOFTWARE_GROUPS: list[tuple[str, tuple[str, ...]]] = [
    ("AI Assistant & Local LLM Engine", ("cline", "portable_llm")),
    ("Core Runtimes & Services", ("git", "github_cli", "nodejs", "openssh", "python", "thonny", "xampp")),
    ("Debugging & Platform CLI Tools", ("chrome_devtools_mcp", "excel_cli", "mcp_debugger", "wp_cli", "xdebug_mcp")),
]

ALL = ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET")

CATALOG: list[dict] = [
    # 1. Core Components (Portable Only under <Target>\<SubFolder>\, alphabetical)
    {
        "id": "git",
        "cat": "Core Components",
        "name": "Git / Git Bash",
        "platforms": ALL,
        "cmd": "git",
        "portable_dir": "Git",
        "portable_rel": r"Git\cmd\git.exe",
        "alt_portable_rels": [r"Git\bin\git.exe"],
        "github": "git-for-windows/git",
        "asset_re": r"^PortableGit-.*-64-bit\.7z\.exe$",
        "fallback_zip_re": r"^MinGit-.*-64-bit\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/git-for-windows/git/releases",
    },
    {
        "id": "github_cli",
        "cat": "Core Components",
        "name": "GitHub CLI (gh)",
        "platforms": ALL,
        "cmd": "gh",
        "portable_dir": "GitHubCLI",
        "portable_rel": r"GitHubCLI\bin\gh.exe",
        "github": "cli/cli",
        "asset_re": r"^gh_.*_windows_amd64\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/cli/cli/releases",
    },
    {
        "id": "nodejs",
        "cat": "Core Components",
        "name": "Node.js LTS",
        "platforms": ALL,
        "cmd": "node",
        "portable_dir": "NodeJS",
        "portable_rel": r"NodeJS\node.exe",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://nodejs.org/dist/",
    },
    {
        "id": "openssh",
        "cat": "Core Components",
        "name": "OpenSSH Client (ssh/scp)",
        "platforms": ALL,
        "cmd": "ssh",
        "portable_dir": "OpenSSH",
        "portable_rel": r"OpenSSH\ssh.exe",
        "extra_paths": [r"C:\Windows\System32\OpenSSH\ssh.exe"],
        "github": "PowerShell/Win32-OpenSSH",
        "asset_re": r"^OpenSSH-Win64\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/PowerShell/Win32-OpenSSH/releases",
    },
    {
        "id": "python",
        "cat": "Core Components",
        "name": "Python 3",
        "platforms": ALL,
        "cmd": "python",
        "portable_dir": "Python",
        "portable_rel": r"Python\python.exe",
        "alt_portable_rels": [r"Thonny\python.exe"],
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://www.python.org/downloads/windows/",
    },
    # 2. Mandatory Tools & AI (Portable Only under <Target>\<SubFolder>\, alphabetical)
    {
        "id": "cline",
        "cat": "Mandatory Tools & AI",
        "name": "Cline CLI (npm)",
        "platforms": ALL,
        "cmd": "cline",
        "npm": "cline",
        "portable_dir": "Cline",
        "portable_rel": r"Cline\cline.cmd",
        "alt_portable_rels": [r"Cline\node_modules\.bin\cline.cmd"],
        "modes": ["portable"],
        "portable_only": True,
    },
    {
        "id": "portable_llm",
        "cat": "Mandatory Tools & AI",
        "name": "Portable LLM + DDG Search (llama-server :11438, Portable Only)",
        "platforms": ALL,
        "cmd": "llama-server",
        "portable_rel": r"LocalLLM\llama\llama-server.exe",
        "portable_dir": "LocalLLM",
        "port": pllm.DEFAULT_PORT,
        "modes": ["portable"],
        "portable_only": True,
        "github": "ggml-org/llama.cpp",
        "url": "https://github.com/ggml-org/llama.cpp/releases",
    },
    {
        "id": "thonny",
        "cat": "Mandatory Tools & AI",
        "name": "Thonny",
        "platforms": ALL,
        "cmd": "thonny",
        "portable_dir": "Thonny",
        "portable_rel": r"Thonny\thonny.exe",
        "github": "thonny/thonny",
        "asset_re": r"^thonny-.*-windows-portable(?:-x64)?\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/thonny/thonny/releases",
    },
    {
        "id": "xampp",
        "cat": "Mandatory Tools & AI",
        "name": "XAMPP (Apache / PHP / MariaDB)",
        "platforms": ALL,
        "portable_dir": "XAMPP",
        "portable_rel": r"XAMPP\xampp-control.exe",
        "alt_portable_rels": [r"XAMPP\php\php.exe", r"XAMPP\apache\bin\httpd.exe"],
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://sourceforge.net/projects/xampp/files/XAMPP%20Windows/",
    },
    # 3. Cline Debugging Tools (Portable Only under <Target>\<SubFolder>\, alphabetical)
    {
        "id": "chrome_devtools_mcp",
        "cat": "Cline Debugging Tools",
        "name": "Chrome DevTools MCP (Web / DOM)",
        "platforms": ALL,
        "npm": "chrome-devtools-mcp",
        "portable_dir": r"DebugTools\chrome-devtools-mcp",
        "portable_rel": r"DebugTools\chrome-devtools-mcp\node_modules\chrome-devtools-mcp\package.json",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/ChromeDevTools/chrome-devtools-mcp",
    },
    {
        "id": "excel_cli",
        "cat": "Cline Debugging Tools",
        "name": "Excel CLI (VBA / Workbook Automation)",
        "platforms": ALL,
        "cmd": "excelcli",
        "portable_dir": "ExcelCLI",
        "portable_rel": r"ExcelCLI\excelcli.exe",
        "github": "sbroenne/mcp-server-excel",
        "asset_re": r"^ExcelMcp-CLI-.*-windows\.zip$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/sbroenne/mcp-server-excel/releases",
    },
    {
        "id": "mcp_debugger",
        "cat": "Cline Debugging Tools",
        "name": "MCP Debugger (Python/JS/C#/C++/Java)",
        "platforms": ALL,
        "npm": "@debugmcp/mcp-debugger",
        "portable_dir": r"DebugTools\mcp-debugger",
        "portable_rel": r"DebugTools\mcp-debugger\node_modules\@debugmcp\mcp-debugger\package.json",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/debugmcp/mcp-debugger",
    },
    {
        "id": "wp_cli",
        "cat": "Cline Debugging Tools",
        "name": "WP-CLI (WordPress CLI)",
        "platforms": ALL,
        "cmd": "wp",
        "portable_dir": "WP-CLI",
        "portable_rel": r"WP-CLI\wp-cli.phar",
        "github": "wp-cli/wp-cli",
        "asset_re": r"^wp-cli-.*\.phar$",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/wp-cli/wp-cli/releases",
    },
    {
        "id": "xdebug_mcp",
        "cat": "Cline Debugging Tools",
        "name": "Xdebug 3 + MCP (PHP / WordPress)",
        "platforms": ALL,
        "npm": "xdebug-mcp",
        "portable_dir": r"DebugTools\xdebug-mcp",
        "portable_rel": r"DebugTools\xdebug-mcp\node_modules\xdebug-mcp\package.json",
        "modes": ["portable"],
        "portable_only": True,
        "url": "https://github.com/kpanuragh/xdebug-mcp",
    },
]

NOTES: dict[str, tuple[str, str]] = {
    "python": (
        "PORTABLE ONLY. Extracts official Python 3 Windows x64 embeddable ZIP into <Target>\\Python\\ (or reuses portable <Target>\\Thonny\\python.exe if already installed).",
        "Ready to use. Runs cleanly from portable Python / Thonny without modifying system PATH.",
    ),
    "nodejs": (
        "PORTABLE ONLY. Downloads official Node.js LTS win-x64 ZIP and extracts node.exe + npm.cmd directly into <Target>\\NodeJS\\. Required before installing Cline CLI.",
        "Ready to use. Portable Node.js/npm powers Cline CLI and MCP tooling.",
    ),
    "git": (
        "PORTABLE ONLY. Downloads PortableGit (64-bit) from git-for-windows and extracts Git + Git Bash into <Target>\\Git\\ with zero system changes.",
        "Ready to use. Portable Git and Git Bash are detected automatically by Hub scripts.",
    ),
    "openssh": (
        "PORTABLE ONLY. Downloads official Win32-OpenSSH (OpenSSH-Win64.zip) into <Target>\\OpenSSH\\ (or uses built-in Windows OpenSSH if present).",
        "Ready to use. ssh.exe and scp.exe power zero-key DPAPI Linux & macOS remote sessions (PuTTY/Plink retired).",
    ),
    "portable_llm": (
        "PORTABLE ONLY (zero admin, zero system-wide install). Deploys llama.cpp llama-server (Vulkan GPU / CPU) + isolated Python DuckDuckGo MCP venv into <Target>\\LocalLLM\\. After install, click 'Models' to pull a hardware-matched GGUF model.",
        "Click 'Models' to pull/switch hardware-compatible GGUF models or assign Slot 1 (http://127.0.0.1:11438/v1). Use Start/Stop here and toggle DuckDuckGo search via Console -> Web Search.",
    ),
    "thonny": (
        "PORTABLE ONLY. Downloads official Thonny Windows portable ZIP and extracts it into <Target>\\Thonny\\ (includes bundled Python 3 + Tkinter).",
        "Ready to use for fast Python editing/debugging; shares the portable Python 3 runtime in <Target>\\Thonny\\.",
    ),
    "xampp": (
        "PORTABLE ONLY. Downloads official XAMPP Windows x64 portable ZIP from SourceForge and extracts Apache, PHP, MariaDB & phpMyAdmin into <Target>\\XAMPP\\ (updates preserve existing htdocs\\ and mysql\\data\\).",
        "Ready to use. Launch <Target>\\XAMPP\\xampp-control.exe for local WordPress & web development.",
    ),
    "cline": (
        "PORTABLE ONLY. Requires Node.js LTS (portable <Target>\\NodeJS\\ or PATH). Installs Cline CLI locally into <Target>\\Cline\\ via 'npm install --prefix'.",
        "Ready to use in Console (Cline) and Native TUI. Switch LLMs anytime from Console or System Administration -> LLM Servers.",
    ),
    "mcp_debugger": (
        "PORTABLE ONLY. Installs @debugmcp/mcp-debugger (DAP step-through debugger MCP for Python, JS/TS, C#/.NET, C/C++ via CodeLLDB, Java, Go, Rust) into <Target>\\DebugTools\\mcp-debugger\\ + installs debugpy into portable Thonny Python and registers it in Cline MCP settings.",
        "Ready for Cline. Provides breakpoints, stepping, stack traces, and variable inspection across Python (debugpy), JS/TS, C#/.NET, C/C++, and Java.",
    ),
    "xdebug_mcp": (
        "PORTABLE ONLY. Installs xdebug-mcp (DBGp port 9003 MCP bridge) into <Target>\\DebugTools\\xdebug-mcp\\, downloads the matching Xdebug 3 DLL into <Target>\\XAMPP\\php\\ext\\php_xdebug.dll, configures XAMPP php.ini (trigger mode, port 9003), and registers 'xdebug' in Cline MCP settings.",
        "Ready for Cline. Set breakpoints via xdebug MCP and trigger PHP/WordPress requests with ?XDEBUG_TRIGGER=1.",
    ),
    "chrome_devtools_mcp": (
        "PORTABLE ONLY. Installs chrome-devtools-mcp locally into <Target>\\DebugTools\\chrome-devtools-mcp\\ and wires it to built-in Microsoft Edge (--slim --headless) in Cline MCP settings for DOM/CSS/console debugging alongside Xdebug.",
        "Ready for Cline. Inspect live rendered WordPress/web pages, CSS, network requests, and browser console errors.",
    ),
    "wp_cli": (
        "PORTABLE ONLY. Downloads official wp-cli.phar into <Target>\\WP-CLI\\ and creates a relocatable wp.bat bound to portable <Target>\\XAMPP\\php\\php.exe.",
        "Ready for Cline. Run <Target>\\WP-CLI\\wp.bat to inspect/debug WordPress plugins, themes, cron jobs, and databases.",
    ),
    "excel_cli": (
        "PORTABLE ONLY. Downloads standalone ExcelMcp CLI (excelcli.exe, zero .NET runtime required) into <Target>\\ExcelCLI\\ so Cline can read, write, and execute Excel VBA macros & inspect live workbook cells with minimal context tokens.",
        "Ready for Cline. Run <Target>\\ExcelCLI\\excelcli.exe for Excel VBA macro automation & live workbook verification.",
    ),
}


def items_for_platform(platform: str = "") -> list[dict]:
    """Return the simplified portable-only catalog (identical across all platforms)."""
    return list(CATALOG)


def get_item_note(item: dict, state: str) -> str:
    pre, post = NOTES.get(item["id"], ("Portable-only component installed under Target.", "Installed and ready to use."))
    return f"[Pre-Install - {item['name']}]  {pre}" if state == "missing" else f"[Post-Install - {item['name']}]  {post}"


def target_subdir(item: dict, portable_root: Path) -> Path:
    """Return the exact portable sub-folder under portable_root (3rd-party tools under Software\\; LocalLLM at root)."""
    root = Path(portable_root)
    pdir = str(item.get("portable_dir") or item["id"])
    if item.get("id") == "portable_llm" or pdir.lower() == "localllm":
        return root / pdir
    return _hp.get_software_dir(root) / pdir


def _resolve_item_rel(portable_root: Path, rel: str, item_id: str = "") -> Path:
    """Resolve a catalog relative path checking Software\\<rel> first (except LocalLLM), falling back to legacy <root>\\<rel>."""
    root = Path(portable_root)
    if item_id == "portable_llm" or str(rel).lower().startswith("localllm"):
        return root / rel
    return _hp.resolve_software_path(rel, root)


def resolve_executable(item: dict, portable_root: Path) -> str:
    """Resolve executable path prioritizing <Target>\\Software\\<Tool> (LocalLLM at root), with legacy fallback."""
    root = Path(portable_root)
    iid = str(item.get("id") or "")
    rel = item.get("portable_rel")
    if rel:
        cand = _resolve_item_rel(root, rel, iid)
        if cand.is_file():
            return str(cand)
    for alt in item.get("alt_portable_rels", []):
        cand = _resolve_item_rel(root, alt, iid)
        if cand.is_file():
            return str(cand)
    for ep in item.get("extra_paths", []):
        p = Path(os.path.expandvars(ep))
        if p.is_file():
            return str(p)
    # Bundled Cline must strictly stay portable inside <Target>\\Software\\Cline (or legacy <Target>\\Cline)
    if iid == "cline":
        return ""
    if item.get("cmd"):
        w = shutil.which(item["cmd"])
        if w:
            return w
        if IS_WINDOWS and item.get("npm"):
            cand = Path(os.environ.get("APPDATA", "")) / "npm" / f"{item['cmd']}.cmd"
            if cand.is_file():
                return str(cand)
    return ""


def check_item(item: dict, portable_root: Path) -> tuple[str, str]:
    """Return (state, label) where state is 'ok', 'stopped', or 'missing'."""
    root = Path(portable_root)
    iid = item["id"]
    if iid == "portable_llm":
        return pllm.get_portable_llm_status(root)

    rel = item.get("portable_rel")
    if rel and _resolve_item_rel(root, rel, iid).is_file():
        return "ok", "OK: Portable"

    if item.get("cat") == "Cline Debugging Tools" or iid == "cline":
        return "missing", "Not Installed"

    for alt in item.get("alt_portable_rels", []):
        if _resolve_item_rel(root, alt, iid).is_file():
            folder = Path(alt).parts[0]
            same = folder.lower() in item["name"].lower()
            return "ok", ("OK: Portable" if same else f"OK: Portable ({folder})")

    if item.get("cmd"):
        if shutil.which(item["cmd"]):
            return "ok", "Installed"
        if IS_WINDOWS and item.get("npm"):
            if (Path(os.environ.get("APPDATA", "")) / "npm" / f"{item['cmd']}.cmd").is_file():
                return "ok", "Installed"

    for ep in item.get("extra_paths", []):
        if Path(os.path.expandvars(ep)).is_file():
            return "ok", "Installed"

    return "missing", "Not Installed"


def _resolve_python_embed_zip() -> tuple[str, str]:
    """Resolve official Python 3 Windows x64 embeddable portable ZIP URL + filename."""
    html = si.http_get_text("https://www.python.org/downloads/windows/", headers=_UA, timeout=20)
    matches = re.findall(r"https://www\.python\.org/ftp/python/3\.\d+\.\d+/python-3\.\d+\.\d+-embed-amd64\.zip", html)
    if not matches:
        exe_matches = re.findall(r"https://www\.python\.org/ftp/python/(3\.\d+\.\d+)/python-(3\.\d+\.\d+)-amd64\.exe", html)
        if exe_matches:
            ver = exe_matches[0][0]
            fname = f"python-{ver}-embed-amd64.zip"
            return f"https://www.python.org/ftp/python/{ver}/{fname}", fname
        raise RuntimeError("Unable to resolve official Python 3 Windows x64 embeddable ZIP.")
    url = matches[0]
    return url, Path(url).name


def _resolve_nodejs_lts_zip() -> tuple[str, str]:
    """Resolve latest official Node.js LTS Windows x64 portable ZIP URL + filename."""
    idx = si.http_get_json("https://nodejs.org/dist/index.json", headers=_UA, timeout=20)
    lts = next((x for x in idx if x.get("lts") and "win-x64-zip" in (x.get("files") or [])), None)
    if not lts or not lts.get("version"):
        raise RuntimeError("Unable to resolve latest Node.js LTS win-x64 portable ZIP.")
    ver = str(lts["version"])
    fname = f"node-{ver}-win-x64.zip"
    return f"https://nodejs.org/dist/{ver}/{fname}", fname


def _resolve_xampp_portable_zip() -> tuple[str, str]:
    """Resolve latest official XAMPP Windows x64 portable ZIP URL + filename from SourceForge RSS."""
    rss_url = "https://sourceforge.net/projects/xampp/rss?path=/XAMPP%20Windows"
    xml_txt = si.http_get_text(rss_url, headers=_UA, timeout=20)
    matches = re.findall(
        r"https://sourceforge\.net/projects/xampp/files/XAMPP%20Windows/(\d+\.\d+\.\d+)/(xampp-portable-windows-x64-[^\"<\s]+\.zip)/download",
        xml_txt,
    )
    if not matches:
        raise RuntimeError("Unable to resolve official XAMPP Windows x64 portable ZIP from SourceForge.")
    best_ver, best_fname = max(matches, key=lambda pair: version_tuple(pair[0]))
    # Direct downloads.sourceforge.net mirror endpoint returns 302 -> binary ZIP (avoids HTML/403 landing page)
    url = f"https://downloads.sourceforge.net/project/xampp/XAMPP%20Windows/{best_ver}/{best_fname}"
    return url, best_fname


def resolve_portable_asset(item: dict) -> tuple[str, str] | None:
    """Resolve the direct portable archive URL + filename for a catalog item."""
    iid = item["id"]
    if iid == "python":
        return _resolve_python_embed_zip()
    if iid == "nodejs":
        return _resolve_nodejs_lts_zip()
    if iid == "xampp":
        return _resolve_xampp_portable_zip()
    if iid == "git":
        try:
            return si.resolve_github_release_asset(item["github"], item["asset_re"])
        except Exception:
            if item.get("fallback_zip_re"):
                return si.resolve_github_release_asset(item["github"], item["fallback_zip_re"])
            raise
    if item.get("github") and item.get("asset_re"):
        return si.resolve_github_release_asset(item["github"], item["asset_re"])
    return None


def _extract_zip_fast(zpath: Path, dest_dir: Path) -> None:
    """Extract a validated ZIP archive via Windows tar.exe -xf (fast, handles large archives) with zipfile fallback."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    tar_exe = shutil.which("tar.exe") if IS_WINDOWS else shutil.which("tar")
    if tar_exe:
        try:
            res = subprocess.run(
                [tar_exe, "-xf", str(zpath), "-C", str(dest_dir)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=600, creationflags=_NO_WIN,
            )
            if res.returncode == 0 and any(dest_dir.iterdir()):
                return
        except Exception:
            pass
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(dest_dir)


def _safe_extract_zip(
    zpath: Path,
    dest_dir: Path,
    flatten_single_dir: bool = True,
    preserve_existing: tuple[str, ...] = (),
) -> None:
    """Extract a ZIP archive safely into dest_dir using fast tar.exe + same-volume staging,
    optionally flattening a single wrapper folder and preserving user data sub-paths on updates."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    preserve_norm = {p.replace("\\", "/").strip("/").lower() for p in preserve_existing}

    # Validate all member paths against ZipSlip up front (fast header-only scan)
    top_names: set[str] = set()
    has_root_files = False
    probe_root = dest_dir.resolve()
    with zipfile.ZipFile(zpath) as zf:
        for member in zf.infolist():
            norm = (member.filename or "").replace("\\", "/").lstrip("/")
            if not norm:
                continue
            target = (probe_root / norm).resolve()
            if probe_root != target and probe_root not in target.parents:
                raise RuntimeError(f"Unsafe ZIP entry path rejected: {member.filename}")
            parts = [p for p in norm.split("/") if p]
            if parts:
                top_names.add(parts[0])
                if len(parts) == 1 and not member.is_dir():
                    has_root_files = True

    single_wrapper = flatten_single_dir and (len(top_names) == 1) and (not has_root_files)
    needs_preserve = any((dest_dir / Path(p)).exists() for p in preserve_norm)

    # Fast direct path: empty destination, no wrapper folder to flatten, and no pre-existing user data to protect
    if (not single_wrapper) and (not needs_preserve) and (not any(dest_dir.iterdir())):
        _extract_zip_fast(zpath, dest_dir)
        return

    # Stage on the SAME volume as dest_dir so moving extracted folders/files is an instant O(1) rename
    stage = dest_dir.parent / f".hub_stage_{dest_dir.name}_{os.getpid()}_{int(time.time() * 1000) % 100000}"
    stage.mkdir(parents=True, exist_ok=True)
    try:
        _extract_zip_fast(zpath, stage)
        entries = list(stage.iterdir())
        src_root = entries[0] if (flatten_single_dir and len(entries) == 1 and entries[0].is_dir()) else stage

        def _move_or_merge(src_path: Path, dst_path: Path, rel_posix: str) -> None:
            key = rel_posix.lower().strip("/")
            if key in preserve_norm and dst_path.exists():
                return
            if src_path.is_dir():
                if not dst_path.exists():
                    dst_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src_path), str(dst_path))
                    return
                dst_path.mkdir(parents=True, exist_ok=True)
                for sub in list(src_path.iterdir()):
                    sub_rel = f"{rel_posix}/{sub.name}" if rel_posix else sub.name
                    _move_or_merge(sub, dst_path / sub.name, sub_rel)
            else:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(str(src_path), str(dst_path))
                except OSError:
                    shutil.copy2(src_path, dst_path)

        for child in list(src_root.iterdir()):
            _move_or_merge(child, dest_dir / child.name, child.name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _download_and_extract_zip(
    url: str,
    filename: str,
    dest_dir: Path,
    log: Callable[[str], None],
    flatten: bool = True,
    preserve_existing: tuple[str, ...] = (),
) -> None:
    with tempfile.TemporaryDirectory(prefix="hub_port_dl_") as td:
        zpath = Path(td) / (Path(filename).name or "portable.zip")
        si._download_file_stream(url, zpath, log, label=zpath.name)
        si._validate_installer_binary(zpath)
        log(f"  Extracting to {dest_dir}...")
        _safe_extract_zip(zpath, dest_dir, flatten_single_dir=flatten, preserve_existing=preserve_existing)


def _find_npm(portable_root: Path) -> tuple[str, dict[str, str]]:
    """Find portable <Target>\\NodeJS\\npm.cmd first, falling back to PATH npm."""
    env = dict(os.environ)
    node_dir = Path(portable_root) / "NodeJS"
    port_npm = node_dir / ("npm.cmd" if IS_WINDOWS else "npm")
    if port_npm.is_file():
        env["PATH"] = str(node_dir) + os.pathsep + env.get("PATH", "")
        return str(port_npm), env
    w = shutil.which("npm") or shutil.which("npm.cmd")
    return (w or ""), env


def _install_portable_cline(portable_root: Path, log: Callable[[str], None]) -> None:
    npm_cmd, env = _find_npm(portable_root)
    if not npm_cmd:
        raise RuntimeError("Node.js (npm) not found. Install 'Node.js LTS' first.")
    dest_dir = Path(portable_root) / "Software" / "Cline"
    dest_dir.mkdir(parents=True, exist_ok=True)
    args = [npm_cmd, "install", "--prefix", str(dest_dir), "cline@latest"]
    log(f"  > {' '.join(args)}")
    res = subprocess.run(
        args, env=env, text=True, encoding="utf-8", errors="replace",
        capture_output=True, creationflags=_NO_WIN,
    )
    for line in ((res.stdout or "") + "\n" + (res.stderr or "")).splitlines():
        s = line.strip()
        if s:
            log(f"    {s[:140]}")
    if res.returncode != 0:
        raise RuntimeError(f"Portable npm install failed (exit {res.returncode}).")
    if IS_WINDOWS:
        shim = dest_dir / "cline.cmd"
        shim.write_text(
            "@echo off\r\n"
            'if exist "%~dp0..\\NodeJS\\node.exe" set "PATH=%~dp0..\\NodeJS;%PATH%"\r\n'
            '"%~dp0node_modules\\.bin\\cline.cmd" %*\r\n',
            encoding="ascii",
        )
    log(f"  [PASS] Portable Cline CLI installed in {dest_dir}.")


def _install_portable_git(item: dict, portable_root: Path, log: Callable[[str], None]) -> None:
    dest_dir = target_subdir(item, portable_root)
    url, fname = resolve_portable_asset(item)
    if fname.lower().endswith(".zip"):
        _download_and_extract_zip(url, fname, dest_dir, log, flatten=True)
        log(f"  [PASS] Portable Git extracted to {dest_dir}.")
        return
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hub_git_dl_") as td:
        sfx = Path(td) / (Path(fname).name or "PortableGit.7z.exe")
        si._download_file_stream(url, sfx, log, label=sfx.name)
        si._validate_installer_binary(sfx)
        log(f"  Extracting PortableGit archive silently into {dest_dir}...")
        res = subprocess.run(
            [str(sfx), f"-o{dest_dir}", "-y"],
            text=True, encoding="utf-8", errors="replace",
            capture_output=True, creationflags=_NO_WIN,
        )
        if res.returncode != 0:
            detail = ((res.stderr or "") + " " + (res.stdout or "")).strip()[:200]
            raise RuntimeError(f"PortableGit extraction failed (exit {res.returncode}): {detail}")
    log(f"  [PASS] Portable Git / Git Bash extracted to {dest_dir}.")


def _install_portable_xampp(item: dict, portable_root: Path, log: Callable[[str], None]) -> None:
    dest_dir = target_subdir(item, portable_root)
    url, fname = resolve_portable_asset(item)
    _download_and_extract_zip(
        url, fname, dest_dir, log, flatten=True,
        preserve_existing=("htdocs", "mysql/data"),
    )
    setup_bat = dest_dir / "setup_xampp.bat"
    if IS_WINDOWS and setup_bat.is_file():
        log("  Configuring portable XAMPP paths via setup_xampp.bat...")
        try:
            subprocess.run(
                ["cmd.exe", "/c", str(setup_bat), "-refresh"],
                cwd=str(dest_dir), input="\r\n", text=True, encoding="utf-8",
                errors="replace", capture_output=True, timeout=60, creationflags=_NO_WIN,
            )
        except Exception as ex:
            log(f"  [WARN] setup_xampp.bat path refresh skipped: {ex}")
    log(f"  [PASS] Portable XAMPP extracted to {dest_dir}.")


def _clear_ver_cache(item_id: str) -> None:
    for k in [k for k in _VER_CACHE if k.endswith(f"|{item_id}")]:
        _VER_CACHE.pop(k, None)


def install_item(item: dict, mode: str, portable_root: Path, log: Callable[[str], None]) -> bool:
    """Install a catalog component strictly in Portable-Only mode under portable_root."""
    root = Path(portable_root)
    iid = item["id"]
    name = item["name"]
    log(f"\n[*] {name} (Portable -> {target_subdir(item, root)})...")
    if str(mode or "portable").strip().lower() != "portable":
        log("  [INFO] Portable-only mode: deploying into Target sub-folder.")

    if iid == "portable_llm":
        pllm.install_portable_llm_bundle(root, log)
        _clear_ver_cache(iid)
        return True
    if iid == "cline":
        _install_portable_cline(root, log)
        _clear_ver_cache(iid)
        return True
    if iid == "git":
        _install_portable_git(item, root, log)
        _clear_ver_cache(iid)
        return True
    if iid == "xampp":
        _install_portable_xampp(item, root, log)
        _clear_ver_cache(iid)
        return True
    if iid in ("mcp_debugger", "xdebug_mcp", "chrome_devtools_mcp"):
        npm_cmd, env = _find_npm(root)
        if not npm_cmd:
            raise RuntimeError("Node.js (npm) not found. Install 'Node.js LTS' first.")
        dbg_tools.install_portable_npm_tool(
            item, target_subdir(item, root), npm_cmd, env, log, run_fn=subprocess.run,
        )
        if iid == "mcp_debugger":
            dbg_tools.ensure_portable_debugpy(root, log)
        elif iid == "xdebug_mcp":
            dbg_tools.configure_xampp_xdebug(root, log)
        try:
            dbg_tools.register_portable_debug_mcps(root)
            log("  [PASS] Updated Cline MCP settings with portable debug server path.")
        except Exception as ex:
            log(f"  [WARN] Cline MCP registration skipped: {ex}")
        _clear_ver_cache(iid)
        return True
    if iid == "wp_cli":
        url, fname = resolve_portable_asset(item)
        dbg_tools.install_portable_wp_cli(url, fname, target_subdir(item, root), log)
        _clear_ver_cache(iid)
        return True
    if iid == "excel_cli":
        url, fname = resolve_portable_asset(item)
        dbg_tools.install_portable_excel_cli(url, fname, target_subdir(item, root), _download_and_extract_zip, log)
        _clear_ver_cache(iid)
        return True

    resolved = resolve_portable_asset(item)
    if not resolved:
        raise RuntimeError(f"No portable archive configured for '{name}'.")
    url, fname = resolved
    dest_dir = target_subdir(item, root)
    _download_and_extract_zip(url, fname, dest_dir, log, flatten=True)
    _clear_ver_cache(iid)
    log(f"  [PASS] Portable {name} extracted to {dest_dir}.")
    return True


def update_item(item: dict, portable_root: Path, log: Callable[[str], None]) -> bool:
    """Update an installed mandatory component in-place under portable_root (Portable-Only)."""
    root = Path(portable_root)
    iid = item["id"]
    log(f"\n[*] Updating {item['name']} in {target_subdir(item, root)}...")
    ok = install_item(item, "portable", root, log)
    _clear_ver_cache(iid)
    return ok


def start_server(item: dict, portable_root: Path) -> str:
    if item["id"] == "portable_llm":
        return pllm.start_portable_llm(portable_root)
    return si.start_server(item, portable_root)


def stop_server(item: dict, portable_root: Path) -> bool:
    if item["id"] == "portable_llm":
        return pllm.stop_portable_llm(portable_root)
    return False


def get_autostart(iid: str) -> bool:
    if iid == "portable_llm":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as k:
                winreg.QueryValueEx(k, "AIDevOpsAgent_PortableLLM")
                return True
        except Exception:
            return False
    return si.get_autostart(iid)


def set_autostart(item: dict, enable: bool, portable_root: Path) -> bool:
    if item["id"] == "portable_llm":
        import winreg
        run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        val_name = "AIDevOpsAgent_PortableLLM"
        if enable:
            exe = pllm.llama_server_exe(portable_root)
            man = pllm.load_manifest(portable_root)
            fname = (man.get("active_model") or "").strip()
            if not exe.is_file() or not fname:
                raise RuntimeError("Install Portable LLM and download/select an active GGUF model before enabling Auto-Start.")
            mpath = pllm.models_dir(portable_root) / fname
            port = int(man.get("port") or pllm.DEFAULT_PORT)
            ctx = int(man.get("ctx_size") or pllm.DEFAULT_CTX_SIZE)
            alias = man.get("active_alias") or mpath.stem
            dev_args = " ".join(pllm.build_llama_device_args(str(man.get("gpu_device") or ""), pllm.detect_all_gpus(portable_root)))
            sup = pllm._detect_llama_server_flags(exe)
            if "--models-preset" in sup:
                preset_p, _ = pllm.write_models_preset_ini(
                    portable_root, active_alias=alias, ctx_size=ctx, sup_flags=sup,
                    gpu_device=str(man.get("gpu_device") or ""),
                )
                cmd = f'"{exe}" --host 127.0.0.1 --port {port} --models-preset "{preset_p}" --models-max 1 --models-autoload'
            else:
                opt = []
                if "--flash-attn" in sup:
                    opt.append("-fa on")
                if "--cache-type-k" in sup and "--cache-type-v" in sup:
                    opt.append("-ctk q8_0 -ctv q8_0")
                if "--fit" in sup:
                    opt.append("--fit on")
                if "--no-reasoning-preserve" in sup:
                    opt.append("--no-reasoning-preserve")
                opt_s = (" " + " ".join(opt)) if opt else ""
                cmd = f'"{exe}" --host 127.0.0.1 --port {port} -m "{mpath}" --alias "{alias}" --ctx-size {ctx} --parallel 1 --jinja{opt_s} {dev_args}'
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, run_key) as k:
                winreg.SetValueEx(k, val_name, 0, winreg.REG_SZ, cmd)
            return True
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, val_name)
        except OSError:
            pass
        return False
    return si.set_autostart(item, enable, portable_root)


_VER_RE = re.compile(r"\d+\.\d+(?:\.\d+)?")
_VER_CACHE: dict[str, tuple[float, str]] = {}


def get_installed_version(item: dict, portable_root: Path, use_cache: bool = True) -> str:
    """Detect installed version for any mandatory portable component."""
    root = Path(portable_root)
    iid = item["id"]
    cache_key = f"{root.resolve()}|{iid}"
    now = time.time()
    if use_cache:
        cached = _VER_CACHE.get(cache_key)
        if cached and (now - cached[0]) < 60:
            return cached[1]

    ver = ""
    if iid == "portable_llm":
        ver = str(pllm.load_manifest(root).get("llama_tag") or "").strip()
    elif iid == "cline":
        p = root / "Cline" / "node_modules" / "cline" / "package.json"
        if p.is_file():
            try:
                ver = str(json.loads(p.read_text(encoding="utf-8")).get("version") or "")
            except Exception:
                pass
    elif iid in ("mcp_debugger", "xdebug_mcp", "chrome_devtools_mcp"):
        p = root / str(item.get("portable_rel") or "")
        if p.is_file():
            try:
                ver = str(json.loads(p.read_text(encoding="utf-8")).get("version") or "")
            except Exception:
                pass
    elif iid in ("wp_cli", "excel_cli"):
        vfile = target_subdir(item, root) / "version.txt"
        if vfile.is_file():
            m = _VER_RE.search(vfile.read_text(encoding="utf-8", errors="ignore"))
            if m:
                ver = m.group(0)
        if not ver:
            exe = resolve_executable(item, root)
            if exe:
                try:
                    cmd = [str(target_subdir(item, root) / "wp.bat"), "--version"] if iid == "wp_cli" else [exe, "--version"]
                    res = subprocess.run(cmd, text=True, capture_output=True, timeout=6, creationflags=_NO_WIN)
                    m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                    if m:
                        ver = m.group(0)
                except Exception:
                    pass
    elif iid == "thonny":
        vfile = root / "Thonny" / "Lib" / "site-packages" / "thonny" / "VERSION"
        if vfile.is_file():
            m = _VER_RE.search(vfile.read_text(encoding="utf-8", errors="ignore"))
            if m:
                ver = m.group(0)
        if not ver and (root / "Thonny" / "python.exe").is_file():
            try:
                res = subprocess.run(
                    [str(root / "Thonny" / "python.exe"), "-c", "import thonny; print(thonny.__version__)"],
                    text=True, capture_output=True, timeout=4, creationflags=_NO_WIN,
                )
                m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                if m:
                    ver = m.group(0)
            except Exception:
                pass
    elif iid == "xampp":
        for vpath in (root / "XAMPP" / "version.txt", root / "XAMPP" / "readme_en.txt"):
            if vpath.is_file():
                m = _VER_RE.search(vpath.read_text(encoding="utf-8", errors="ignore")[:400])
                if m:
                    ver = m.group(0)
                    break
        if not ver and (root / "XAMPP" / "php" / "php.exe").is_file():
            try:
                res = subprocess.run(
                    [str(root / "XAMPP" / "php" / "php.exe"), "--version"],
                    text=True, capture_output=True, timeout=4, creationflags=_NO_WIN,
                )
                m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                if m:
                    ver = m.group(0)
            except Exception:
                pass

    cli_flags = {
        "python": ["--version"], "nodejs": ["--version"],
        "git": ["--version"], "openssh": ["-V"], "cline": ["--version"],
    }
    if not ver and iid in cli_flags:
        exe = resolve_executable(item, root)
        if exe:
            try:
                res = subprocess.run(
                    [exe] + cli_flags[iid], text=True, capture_output=True,
                    timeout=4, creationflags=_NO_WIN,
                )
                m = _VER_RE.search((res.stdout or "") + " " + (res.stderr or ""))
                if m:
                    ver = m.group(0)
            except Exception:
                pass

    _VER_CACHE[cache_key] = (now, ver)
    return ver


def get_item_health(item: dict, portable_root: Path, upd: dict | None = None) -> str:
    if item["id"] == "portable_llm":
        return pllm.get_portable_llm_health(portable_root, upd=upd)
    state, label = check_item(item, portable_root)
    exe = resolve_executable(item, portable_root)
    ver = (upd or {}).get("current") or get_installed_version(item, portable_root) or "unknown"
    lines = [f"[HEALTH] {item['name']} | Status: {label} | Version: {ver}" + (f" | {exe}" if exe else "")]
    if upd and upd.get("has_update"):
        lines.append(f"  [UPDATE] Newer release available: {upd['current']} -> {upd['latest']} (click 'Update All' in the update banner).")
    elif upd and upd.get("latest"):
        lines.append(f"  [OK] Up to date (latest: {upd['latest']}).")
    return "\n".join(lines)


version_tuple = si.version_tuple


def fetch_latest_version(item: dict, timeout: float = 10.0) -> str:
    """Fetch latest release version for any mandatory portable component (AV-safe)."""
    iid = item["id"]
    try:
        if iid == "python":
            m = _VER_RE.search(_resolve_python_embed_zip()[1])
            return m.group(0) if m else ""
        if iid == "nodejs":
            m = _VER_RE.search(_resolve_nodejs_lts_zip()[1])
            return m.group(0) if m else ""
        if iid == "xampp":
            m = _VER_RE.search(_resolve_xampp_portable_zip()[1])
            return m.group(0) if m else ""
        if iid == "portable_llm":
            tag, _, _ = pllm.resolve_llama_release_asset()
            return str(tag or "")
        if item.get("npm"):
            pkg = item["npm"].split("@latest")[0]
            url = f"https://registry.npmjs.org/{pkg}/latest"
            return str((si.http_get_json(url, headers=_UA, timeout=timeout) or {}).get("version") or "")
        if item.get("github"):
            url = f"https://github.com/{item['github']}/releases/latest"
            final = si.http_get_final_url(url, headers=_UA, timeout=timeout)
            tag = final.rstrip("/").split("/")[-1]
            m = _VER_RE.search(tag)
            return m.group(0) if m else ""
    except Exception:
        return ""
    return ""


def _is_newer_version(current: str, latest: str, item_id: str = "") -> bool:
    if not current or not latest:
        return False
    if item_id == "portable_llm":
        c_num = re.search(r"\d+", current)
        l_num = re.search(r"\d+", latest)
        if c_num and l_num:
            return int(l_num.group(0)) > int(c_num.group(0))
        return current.strip() != latest.strip()
    return version_tuple(latest) > version_tuple(current)


def clear_update_cache(item_ids: list[str] | None = None) -> None:
    """Clear in-memory version cache and on-disk latest-version cache for specific items (or all)."""
    if item_ids:
        id_set = set(item_ids)
        for k in list(_VER_CACHE.keys()):
            if k.split("|")[-1] in id_set:
                _VER_CACHE.pop(k, None)
    else:
        _VER_CACHE.clear()
    cpath = si._update_cache_path()
    if cpath.is_file():
        try:
            if not item_ids:
                cpath.unlink()
            else:
                doc = json.loads(cpath.read_text(encoding="utf-8"))
                lat = doc.get("latest")
                if isinstance(lat, dict):
                    for iid in item_ids:
                        lat.pop(iid, None)
                    cpath.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        except Exception:
            pass


def check_updates(portable_root: Path, force: bool = False) -> dict[str, dict]:
    """Check all installed mandatory portable items for newer releases (6h cache unless force=True)."""
    root = Path(portable_root)
    cpath = si._update_cache_path()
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
        st, _ = check_item(item, root)
        if st == "missing":
            continue
        if iid == "portable_llm":
            try:
                u = pllm.check_portable_llm_update(root)
                out[iid] = u
                if u.get("latest"):
                    latest_cache[iid] = str(u["latest"])
                    fetched_any = True
            except Exception:
                pass
            continue
        cur = get_installed_version(item, root, use_cache=not force)
        lat = latest_cache.get(iid, "") if not force else ""
        if not lat:
            lat = fetch_latest_version(item)
            if lat:
                latest_cache[iid] = lat
                fetched_any = True
        out[iid] = {"current": cur, "latest": lat, "has_update": _is_newer_version(cur, lat, iid)}

    if fetched_any or force:
        try:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(json.dumps({"ts": time.time(), "latest": latest_cache}, indent=2), encoding="utf-8")
        except Exception:
            pass
    return out


def check_updates_for_platform(platform: str, portable_root: Path, force: bool = False) -> dict[str, dict]:
    """Run cached update check across all mandatory portable items."""
    return check_updates(portable_root, force=force)

