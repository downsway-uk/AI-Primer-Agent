"""Unified Embedded Cline Runtime, Agent Skills, Capabilities, Playbooks & Debug Tools."""

from __future__ import annotations


# ===========================================================================
# Interactive Debug Tools MCP Setup (absorbed from hub_debug_tools.py)
# ===========================================================================

import contextlib
import http.server
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import Callable

import storage as _hp

SYSADMIN_BIN = _hp.get_sysadmin_bin_dir()
if str(SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(SYSADMIN_BIN))

import sysadmin_installer as si  # noqa: E402

IS_WINDOWS = si.IS_WINDOWS
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_UA = {"User-Agent": si._BROWSER_UA}
_VER_RE = re.compile(r"\d+\.\d+(?:\.\d+)?")


def resolve_npm_package_entry(pkg_dir: Path, bin_key: str = "") -> Path | None:
    """Resolve the JS entrypoint from a portable npm package's package.json."""
    pkg_json = pkg_dir / "package.json"
    if not pkg_json.is_file():
        return None
    try:
        doc = json.loads(pkg_json.read_text(encoding="utf-8"))
    except Exception:
        return None
    b = doc.get("bin")
    rel = b if isinstance(b, str) else (
        str(b.get(bin_key) or next(iter(b.values()), "") or "") if isinstance(b, dict) else ""
    )
    rel = rel or str(doc.get("main") or "")
    if not rel:
        return None
    cand = (pkg_dir / rel).resolve()
    if cand.is_file():
        return cand
    for ext in (".js", ".mjs", ".cjs"):
        alt = cand.with_suffix(ext)
        if alt.is_file():
            return alt
    return cand


def detect_xampp_php_profile(portable_root: Path) -> tuple[str, str, str]:
    """Return (major_minor, ts_flag, vc_tag) for portable XAMPP PHP."""
    php_exe = _hp.resolve_software_path(Path("XAMPP") / "php" / "php.exe", portable_root)
    if not php_exe.is_file():
        return "", "", ""
    try:
        res = subprocess.run(
            [str(php_exe), "-i"], text=True, encoding="utf-8", errors="replace",
            capture_output=True, timeout=10, creationflags=_NO_WIN,
        )
        out = (res.stdout or "") + "\n" + (res.stderr or "")
    except Exception:
        return "", "", ""
    m_ver = re.search(r"PHP Version\s*=>\s*(\d+\.\d+)", out)
    ver_mm = m_ver.group(1) if m_ver else ""
    ts = "ts" if re.search(r"Thread Safety\s*=>\s*enabled", out, re.IGNORECASE) else "nts"
    vc = "vs17" if re.search(r"Visual C\+\+\s*2022|VS17", out, re.IGNORECASE) else "vs16"
    return ver_mm, ts, vc


def ensure_php_ini_xdebug(portable_root: Path, log: Callable[[str], None] | None = None) -> bool:
    """Idempotently configure Xdebug 3 (trigger mode, port 9003) in XAMPP php.ini."""
    php_dir = _hp.resolve_software_path(Path("XAMPP") / "php", portable_root)
    dll_dest = php_dir / "ext" / "php_xdebug.dll"
    ini_path = php_dir / "php.ini"
    if not (ini_path.is_file() and dll_dest.is_file()):
        return False
    ini_txt = ini_path.read_text(encoding="utf-8", errors="replace")
    block = (
        "; --- AI_DEVOPS_XDEBUG_START ---\r\n"
        "[xdebug]\r\n"
        'zend_extension="php_xdebug.dll"\r\n'
        "xdebug.mode=debug\r\n"
        "xdebug.start_with_request=trigger\r\n"
        "xdebug.client_host=127.0.0.1\r\n"
        "xdebug.client_port=9003\r\n"
        "; --- AI_DEVOPS_XDEBUG_END ---\r\n"
    )
    if "; --- AI_DEVOPS_XDEBUG_START ---" in ini_txt:
        ini_txt = re.sub(
            r"; --- AI_DEVOPS_XDEBUG_START ---[\s\S]*?; --- AI_DEVOPS_XDEBUG_END ---\r?\n?",
            block, ini_txt, count=1,
        )
    elif "php_xdebug.dll" not in ini_txt.lower():
        ini_txt = ini_txt.rstrip() + "\r\n\r\n" + block
    ini_path.write_text(ini_txt, encoding="utf-8")
    if log:
        log(f"  [PASS] Configured Xdebug 3 (mode=debug, trigger, port 9003) in {ini_path}")
    return True


def configure_xampp_xdebug(portable_root: Path, log: Callable[[str], None]) -> bool:
    """Download matching Xdebug 3 DLL into XAMPP\\php\\ext\\php_xdebug.dll and wire php.ini."""
    root = Path(portable_root)
    php_dir = _hp.resolve_software_path(Path("XAMPP") / "php", root)
    if not (php_dir / "php.exe").is_file():
        log("  [INFO] Portable XAMPP PHP not found; skipping Xdebug DLL config.")
        return False
    ver_mm, ts, vc = detect_xampp_php_profile(root)
    if not ver_mm:
        return False
    ext_dir = php_dir / "ext"
    ext_dir.mkdir(parents=True, exist_ok=True)
    dll_dest = ext_dir / "php_xdebug.dll"
    try:
        html = si.http_get_text("https://xdebug.org/download", headers=_UA, timeout=20)
        hits = re.findall(
            rf"(files/php_xdebug-\d+\.\d+\.\d+-{re.escape(ver_mm)}-{ts}-{vc}-x86_64\.dll)",
            html, re.IGNORECASE,
        ) or re.findall(
            rf"(files/php_xdebug-\d+\.\d+\.\d+-{re.escape(ver_mm)}-{ts}-vs\d+-x86_64\.dll)",
            html, re.IGNORECASE,
        )
        if hits:
            best_rel = max(hits, key=lambda s: si.version_tuple(re.search(r"\d+\.\d+\.\d+", s).group(0)))
            with tempfile.TemporaryDirectory(prefix="hub_xdebug_dl_") as td:
                tmp_dll = Path(td) / Path(best_rel).name
                si._download_file_stream(f"https://xdebug.org/{best_rel}", tmp_dll, log, label=tmp_dll.name)
                si._validate_installer_binary(tmp_dll)
                shutil.copy2(tmp_dll, dll_dest)
            log(f"  [PASS] Installed Xdebug DLL ({Path(best_rel).name}) -> {dll_dest}")
    except Exception as ex:
        log(f"  [WARN] Xdebug DLL download skipped ({ex}).")
    return ensure_php_ini_xdebug(root, log=log)


def ensure_portable_debugpy(portable_root: Path, log: Callable[[str], None]) -> bool:
    """Install debugpy into portable Thonny Python (via AV-safe PyPI relay) for mcp-debugger."""
    py_exe = _hp.resolve_software_path(Path("Thonny") / "python.exe", portable_root)
    if not py_exe.is_file():
        return False
    try:
        chk = subprocess.run(
            [str(py_exe), "-c", "import debugpy; print(debugpy.__version__)"],
            text=True, capture_output=True, timeout=10, creationflags=_NO_WIN,
        )
        if chk.returncode == 0 and (chk.stdout or "").strip():
            log(f"  [OK] debugpy {chk.stdout.strip()} already installed in {py_exe}")
            return True
    except Exception:
        pass
    log(f"  Installing debugpy into portable Python ({py_exe}) via AV-safe PyPI relay...")
    try:
        import llm as pllm
        res = pllm._pip_install_via_av_safe_transport(str(py_exe), "debugpy", timeout=240)
        if res.returncode == 0:
            log("  [PASS] Installed debugpy into portable Thonny Python.")
            return True
        log(f"  [WARN] debugpy pip install exited {res.returncode}: {(res.stderr or res.stdout or '')[:160]}")
    except Exception as ex:
        log(f"  [WARN] debugpy install skipped ({ex}).")
    return False


class _AVSafeNpmRegistryRelay:
    """Loopback HTTP->HTTPS proxy for registry.npmjs.org using urllib/curl fallback (AV-safe)."""

    def __init__(self) -> None:
        self._srv: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def __enter__(self) -> "_AVSafeNpmRegistryRelay":
        relay = self

        def _fetch(url: str, accept: str = "*/*") -> tuple[bytes, str]:
            hdrs = {"User-Agent": si._BROWSER_UA, "Accept": accept}
            try:
                req = urllib.request.Request(url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=30) as resp:
                    ctype = resp.headers.get("Content-Type", "application/octet-stream")
                    return resp.read(), ctype
            except Exception:
                body = si._curl_get_bytes(url, headers=hdrs, timeout=45.0)
                return body, ("application/octet-stream" if url.endswith(".tgz") else "application/json")

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                upstream = "https://registry.npmjs.org" + (self.path or "/")
                accept = self.headers.get("Accept") or "*/*"
                try:
                    body, ctype = _fetch(upstream, accept=accept)
                    if not (self.path or "").endswith(".tgz"):
                        body = body.replace(
                            b"https://registry.npmjs.org/",
                            f"http://127.0.0.1:{relay.port}/".encode("ascii"),
                        )
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception as ex:
                    msg = f"npm relay error: {ex}".encode("utf-8", errors="replace")
                    self.send_response(502)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    self.wfile.write(msg)

            def log_message(self, *_args) -> None:
                return

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._srv.server_address[1])
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        if self._srv is not None:
            try:
                self._srv.shutdown()
                self._srv.server_close()
            except Exception:
                pass
            self._srv = None


def install_portable_npm_tool(
    item: dict,
    dest_dir: Path,
    npm_cmd: str,
    env: dict[str, str],
    log: Callable[[str], None],
    run_fn: Callable = subprocess.run,
) -> None:
    """Install an npm MCP/debug package portably into dest_dir (with AV-safe loopback registry fallback)."""
    pkg = str(item.get("npm") or "").strip()
    dest_dir.mkdir(parents=True, exist_ok=True)
    args = [
        npm_cmd, "install", "--prefix", str(dest_dir),
        "--fetch-retries=1", "--fetch-retry-mintimeout=2000", "--fetch-retry-maxtimeout=5000",
        f"{pkg}@latest",
    ]
    last_rc = 1
    log(f"  > {' '.join(args)}")
    try:
        res = run_fn(
            args, env=env, text=True, encoding="utf-8", errors="replace",
            capture_output=True, timeout=60, creationflags=_NO_WIN,
        )
        for line in ((res.stdout or "") + "\n" + (res.stderr or "")).splitlines():
            s = line.strip()
            if s:
                log(f"    {s[:140]}")
        last_rc = int(res.returncode)
        if last_rc == 0:
            log(f"  [PASS] Portable {item['name']} installed in {dest_dir}.")
            return
    except Exception as ex:
        log(f"  [WARN] Direct npm install failed ({ex}); trying AV-safe npm registry relay...")
    # AV-safe loopback registry relay handles packages + all transitive dependencies without AV TLS resets
    try:
        with _AVSafeNpmRegistryRelay() as relay:
            fb_args = [
                npm_cmd, "install", "--prefix", str(dest_dir),
                f"--registry=http://127.0.0.1:{relay.port}",
                "--fetch-retries=2", "--fetch-retry-mintimeout=1000", "--fetch-retry-maxtimeout=3000",
                f"{pkg}@latest",
            ]
            log(f"  > {' '.join(fb_args)}")
            res = run_fn(
                fb_args, env=env, text=True, encoding="utf-8", errors="replace",
                capture_output=True, timeout=120, creationflags=_NO_WIN,
            )
            for line in ((res.stdout or "") + "\n" + (res.stderr or "")).splitlines():
                s = line.strip()
                if s:
                    log(f"    {s[:140]}")
            if res.returncode == 0:
                log(f"  [PASS] Portable {item['name']} installed via AV-safe relay in {dest_dir}.")
                return
            last_rc = int(res.returncode)
    except Exception as ex:
        log(f"  [WARN] AV-safe npm relay failed: {ex}")
    raise RuntimeError(f"Portable npm install of {pkg} failed (exit {last_rc}).")


def install_portable_wp_cli(
    url: str,
    fname: str,
    dest_dir: Path,
    log: Callable[[str], None],
) -> None:
    """Download official wp-cli.phar into <Target>\\WP-CLI\\ with a relocatable wp.bat."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    phar_dest = dest_dir / "wp-cli.phar"
    with tempfile.TemporaryDirectory(prefix="hub_wpcli_dl_") as td:
        tmp_phar = Path(td) / (Path(fname).name or "wp-cli.phar")
        si._download_file_stream(url, tmp_phar, log, label=tmp_phar.name)
        if tmp_phar.stat().st_size < 1000:
            raise RuntimeError(f"Downloaded WP-CLI file is unexpectedly small ({tmp_phar.stat().st_size} bytes).")
        shutil.copy2(tmp_phar, phar_dest)
    m = _VER_RE.search(fname)
    if m:
        (dest_dir / "version.txt").write_text(m.group(0) + "\n", encoding="utf-8")
    if IS_WINDOWS:
        (dest_dir / "wp.bat").write_text(
            "@echo off\r\n"
            'if exist "%~dp0..\\XAMPP\\php\\php.exe" (\r\n'
            '  "%~dp0..\\XAMPP\\php\\php.exe" "%~dp0wp-cli.phar" %*\r\n'
            ") else (\r\n"
            '  php "%~dp0wp-cli.phar" %*\r\n'
            ")\r\n",
            encoding="ascii",
        )
    log(f"  [PASS] Portable WP-CLI installed in {dest_dir}.")


def install_portable_excel_cli(
    url: str,
    fname: str,
    dest_dir: Path,
    download_extract_fn: Callable,
    log: Callable[[str], None],
) -> None:
    """Download standalone ExcelMcp CLI (excelcli.exe) into <Target>\\ExcelCLI\\."""
    download_extract_fn(url, fname, dest_dir, log, flatten=True)
    m = _VER_RE.search(fname)
    if m:
        (dest_dir / "version.txt").write_text(m.group(0) + "\n", encoding="utf-8")
    log(f"  [PASS] Portable Excel CLI installed in {dest_dir}.")


def register_portable_debug_mcps(portable_root: Path, data_dir: Path | None = None) -> Path:
    """Wire portable Cline debugging MCP servers into isolated <APP_ROOT>\\Cline\\data\\settings\\cline_mcp_settings.json."""
    root = Path(portable_root).resolve()
    base = data_dir if data_dir is not None else _hp.get_portable_cline_data_dir(root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict = {}
    if mcp_path.is_file():
        try:
            doc = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {}
    servers = doc.setdefault("mcpServers", {})
    node_exe = _hp.find_portable_node(root) or "node"

    # 1. @debugmcp/mcp-debugger (Python, JS/TS, C#/.NET, C/C++, Java, Go, Rust)
    dbg_pkg = _hp.resolve_software_path(Path("DebugTools") / "mcp-debugger" / "node_modules" / "@debugmcp" / "mcp-debugger", root)
    dbg_entry = resolve_npm_package_entry(dbg_pkg, "mcp-debugger")
    if dbg_entry and dbg_entry.is_file():
        existing = servers.get("mcp-debugger") if isinstance(servers.get("mcp-debugger"), dict) else {}
        dbg_env = dict(existing.get("env") or {})
        py_port = _hp.resolve_software_path(Path("Thonny") / "python.exe", root)
        if py_port.is_file():
            dbg_env["PYTHON"] = str(py_port)
        servers["mcp-debugger"] = {
            "command": node_exe,
            "args": [str(dbg_entry)],
            "env": dbg_env,
            "disabled": bool(existing.get("disabled", False)),
            "autoApprove": list(existing.get("autoApprove") or []),
        }

    # 2. xdebug-mcp (PHP / WordPress DBGp port 9003)
    xd_pkg = _hp.resolve_software_path(Path("DebugTools") / "xdebug-mcp" / "node_modules" / "xdebug-mcp", root)
    xd_entry = resolve_npm_package_entry(xd_pkg, "xdebug-mcp")
    if xd_entry and xd_entry.is_file():
        existing = servers.get("xdebug") if isinstance(servers.get("xdebug"), dict) else {}
        xd_env = {"XDEBUG_PORT": "9003", "LOG_LEVEL": "info"}
        if isinstance(existing.get("env"), dict):
            xd_env.update(existing["env"])
        servers["xdebug"] = {
            "command": node_exe,
            "args": [str(xd_entry)],
            "env": xd_env,
            "disabled": bool(existing.get("disabled", False)),
            "autoApprove": list(existing.get("autoApprove") or []),
        }

    # 3. chrome-devtools-mcp (Web / WordPress DOM & Console via built-in Edge)
    cd_pkg = _hp.resolve_software_path(Path("DebugTools") / "chrome-devtools-mcp" / "node_modules" / "chrome-devtools-mcp", root)
    cd_entry = resolve_npm_package_entry(cd_pkg, "chrome-devtools-mcp")
    if cd_entry and cd_entry.is_file():
        existing = servers.get("chrome-devtools") if isinstance(servers.get("chrome-devtools"), dict) else {}
        web_on = any(
            k in servers and isinstance(servers[k], dict) and not servers[k].get("disabled", True)
            for k in ("web-search", "duckduckgo", "searxng")
        )
        edge_args = [str(cd_entry), "--slim", "--headless", "--no-usage-statistics"]
        edge_exe = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
        if not edge_exe.is_file():
            edge_exe = Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")
        if edge_exe.is_file():
            edge_args.extend(["--executablePath", str(edge_exe)])
        servers["chrome-devtools"] = {
            "command": node_exe,
            "args": edge_args,
            "disabled": bool(existing.get("disabled", not web_on)),
            "autoApprove": list(existing.get("autoApprove") or []),
        }

    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


# ===========================================================================
# Agent Skills Registry & Sync (absorbed from hub_skills.py)
# ===========================================================================

import platform as _plat
import re
import shutil
from pathlib import Path
from typing import Any

import storage as _hp

_HUB_MANAGED_MARKER = ".hub_managed_skill"

# Universal Cross-OS IT, App Ownership & GitHub operations baseline included by default in EVERY Project Type
BASE_DEFAULT_SKILLS: tuple[str, ...] = (
    "app-owner-onboarding",
    "cross-os-target-admin",
    "github-repo-ops",
    "sysadmin-it-discovery",
    "sysadmin-incident-diagnosis",
    "debugging-wizard",
    "self-repair-ops",
    "verification-before-completion",
)

PLATFORM_MCPS: dict[str, tuple[str, ...]] = {
    "IT Services": ("mcp-debugger", "remote-ops"),
    "Software Application": ("mcp-debugger",),
    "WordPress & Websites": ("xdebug", "mcp-debugger", "chrome-devtools"),
    "Python": ("mcp-debugger",),
    "PowerShell": ("mcp-debugger",),
    "PHP": ("xdebug", "mcp-debugger"),
    "C / C++": ("mcp-debugger",),
    "Excel VBA": ("mcp-debugger",),
    "C# / VB.NET": ("mcp-debugger",),
}

PLATFORM_SKILLS: dict[str, tuple[str, ...]] = {
    "IT Services": (
        "sysadmin-it-discovery",
        "sysadmin-incident-diagnosis",
        "devops-engineer",
        "sre-engineer",
        "monitoring-expert",
        "security-reviewer",
        "debugging-wizard",
        "verification-before-completion",
    ),
    "Software Application": (
        "app-owner-onboarding",
        "github-repo-ops",
        "debugging-wizard",
        "mcp-live-debugging",
        "security-reviewer",
        "verification-before-completion",
    ),
    "WordPress & Websites": (
        "wp-project-triage",
        "wp-plugin-development",
        "wp-wpcli-and-ops",
        "wp-performance",
        "php-pro",
        "web-design-guidelines",
        "sql-pro",
        "mcp-live-debugging",
        "verification-before-completion",
    ),
    "Python": (
        "python-pro",
        "debugging-wizard",
        "mcp-live-debugging",
        "sql-pro",
        "security-reviewer",
        "verification-before-completion",
    ),
    "PowerShell": (
        "powershell-scripting",
        "sysadmin-it-discovery",
        "debugging-wizard",
        "security-reviewer",
        "verification-before-completion",
    ),
    "PHP": (
        "php-pro",
        "sql-pro",
        "security-reviewer",
        "debugging-wizard",
        "mcp-live-debugging",
        "verification-before-completion",
    ),
    "C / C++": (
        "cpp-pro",
        "debugging-wizard",
        "mcp-live-debugging",
        "security-reviewer",
        "verification-before-completion",
    ),
    "Excel VBA": (
        "excel-vba-ops",
        "xlsx",
        "debugging-wizard",
        "verification-before-completion",
    ),
    "C# / VB.NET": (
        "csharp-expert",
        "msbuild",
        "sql-pro",
        "debugging-wizard",
        "mcp-live-debugging",
        "verification-before-completion",
    ),
}

SERVICE_SKILL_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    (("wordpress", "wp", "wp-cli"), ("wp-project-triage", "wp-plugin-development", "wp-wpcli-and-ops", "wp-performance", "php-pro"), "WordPress service"),
    (("http", "https", "apache", "nginx", "iis", "web", "rest api", "url"), ("web-design-guidelines", "security-reviewer", "sysadmin-incident-diagnosis"), "HTTP/HTTPS web service"),
    (("php", "xdebug", "9003"), ("php-pro", "mcp-live-debugging"), "PHP / Xdebug service"),
    (("mysql", "mariadb", "postgres", "postgresql", "sqlite", "sql server", "database", "3306", "5432", "1433"), ("sql-pro",), "Database service"),
    (("ssh", "ssh-dpapi", "ssh-key", "winrm", "local", "22", "5985", "5986"), ("sysadmin-it-discovery", "sysadmin-incident-diagnosis"), "Host management transport"),
    (("powershell", "pwsh", "ps1", "winrm", "rdp", "3389", "pester"), ("powershell-scripting",), "Windows / PowerShell tool"),
    (("bash", "zsh", "shell", "linux", "macos", "systemd", "cron"), ("bash-scripting",), "Non-Windows / Bash tool"),
    (("docker", "kubernetes", "k8s", "ci", "cd", "deploy", "terraform"), ("devops-engineer", "sre-engineer", "monitoring-expert"), "Deployment / container service"),
    (("proxmox", "pve", "pvesh", "qm", "pct", "virtualization", "kvm", "lxc"), ("bash-scripting", "devops-engineer", "monitoring-expert", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"), "Proxmox VE / virtualization"),
    (("active directory", "entra", "azure ad", "gpo", "windows server", "domain controller"), ("powershell-scripting", "cross-os-target-admin", "security-reviewer"), "Windows AD / Entra"),
    (("router", "switch", "firewall", "snmp", "vlan", "printer", "network device", "security appliance"), ("sysadmin-it-discovery", "sysadmin-incident-diagnosis", "security-reviewer"), "Network & Device"),
    (("vulnerability", "infosec", "siem", "intrusion", "unauthorised", "unauthorized", "hardening", "cve"), ("security-reviewer", "monitoring-expert", "sysadmin-incident-diagnosis"), "Information Security"),
    (("novamira",), ("novamira", "novamira-core"), "Novamira WordPress CLI"),
    (("python", "django", "fastapi", "flask"), ("python-pro", "mcp-live-debugging"), "Python service"),
    ((".net", "asp.net", "dotnet", "csharp", "msbuild"), ("csharp-expert", "msbuild", "mcp-live-debugging"), ".NET service"),
    (("c++", "cpp", "cmake", "lldb", "gdb"), ("cpp-pro", "mcp-live-debugging"), "C / C++ service"),
    (("excel", "vba", "office", "xlsx"), ("excel-vba-ops", "xlsx"), "Excel / VBA target"),
    (("git", "github", "repo", "repository", "release", "pr"), ("github-repo-ops", "security-reviewer"), "GitHub repository workflow"),
    (("open interpreter", "open-interpreter", "interpreter", "openinterpreter"), ("open-interpreter-ops",), "Open Interpreter instance"),
)

ACTIVITY_SKILL_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    (("onboard", "ownership", "living doc", "clinerules", "clineignore", "project files", "audit docs", "refresh docs", "drift"), ("app-owner-onboarding", "verification-before-completion"), "Application onboarding & living-docs ownership"),
    (("open interpreter", "open-interpreter", "interpreter exec"), ("open-interpreter-ops",), "Open Interpreter delegation"),
    (("discover", "inventory", "audit", "baseline"), ("sysadmin-it-discovery",), "Discovery activity"),
    (("diagnos", "troubleshoot", "incident", "triage", "outage", "crash"), ("sysadmin-incident-diagnosis", "debugging-wizard", "monitoring-expert"), "Diagnosis / Troubleshooting"),
    (("deploy", "release", "rollout", "pipeline", "docker", "ci/cd"), ("devops-engineer", "sre-engineer", "verification-before-completion"), "Deployment activity"),
    (("git", "github", "commit", "push", "pull request", "branch"), ("github-repo-ops", "security-reviewer"), "GitHub repository activity"),
    (("debug", "breakpoint", "xdebug", "trace"), ("debugging-wizard", "mcp-live-debugging"), "Live debugging activity"),
    (("security", "harden", "vulnerability", "owasp", "ssl", "tls"), ("security-reviewer",), "Security activity"),
    (("perf", "slow", "profile", "optimize", "benchmark"), ("monitoring-expert", "wp-performance"), "Performance activity"),
    (("test", "verify", "regression", "qa"), ("verification-before-completion",), "Testing & verification"),
)


def get_master_skills_dir() -> Path:
    """Return the master portable Skills catalog (<APP_ROOT>\\Skills or fallback ~/.agents/skills)."""
    app_skills = _hp.get_app_root() / "Skills"
    if app_skills.is_dir():
        return app_skills
    bundle_skills = _hp.get_bundle_root() / "Skills"
    if bundle_skills.is_dir():
        return bundle_skills
    return Path.home() / ".agents" / "skills"


def _parse_skill_frontmatter(skill_md: Path) -> dict[str, str]:
    try:
        raw = skill_md.read_text(encoding="utf-8", errors="ignore").lstrip("\ufeff")
    except OSError:
        return {}
    m = re.match(r"^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)", raw)
    if not m:
        return {}
    out: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = v.strip().strip('"').strip("'")
            if k in ("name", "description", "license", "compatibility"):
                out[k] = v
    return out


def list_installed_skills(skills_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Return {skill_name: {name, description, license, path, dir}} from the master/global catalog."""
    roots = [Path(skills_dir)] if skills_dir is not None else [
        get_master_skills_dir(), Path.home() / ".agents" / "skills", Path.home() / ".cline" / "skills",
    ]
    catalog: dict[str, dict[str, Any]] = {}
    for root in roots:
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for ent in entries:
            if not ent.is_dir():
                continue
            md = ent / "SKILL.md"
            if not md.is_file():
                continue
            fm = _parse_skill_frontmatter(md)
            name = (fm.get("name") or ent.name).strip()
            if not name or name in catalog:
                continue
            catalog[name] = {
                "name": name,
                "description": fm.get("description", ""),
                "license": fm.get("license", ""),
                "path": str(md),
                "dir": str(ent),
            }
    return catalog


def _classify_target_os_families(
    services: list[dict[str, Any]] | None = None,
    *,
    host_os: str = "",
) -> tuple[bool, bool]:
    """Return (has_windows, has_non_windows) from targets/services and host OS."""
    has_win = False
    has_non_win = False
    for svc in (services or []):
        os_str = str(svc.get("os_type") or svc.get("os") or "").strip().lower()
        proto = str(svc.get("protocol") or "").strip().lower()
        if "win" in os_str or proto in ("winrm", "winrm-https", "rdp"):
            has_win = True
        elif any(k in os_str for k in ("linux", "mac", "darwin", "osx", "os x", "ubuntu", "debian", "rhel", "centos", "fedora", "alpine", "unix", "bsd", "posix")):
            has_non_win = True
    if not has_win and not has_non_win:
        eff_host = (host_os or _plat.system() or "").strip().lower()
        if "win" in eff_host:
            has_win = True
        else:
            has_non_win = True
    return has_win, has_non_win


def resolve_skills_for_context(
    platform: str = "",
    services: list[dict[str, Any]] | None = None,
    *,
    activity: str = "",
    extra_platforms: list[str] | tuple[str, ...] | None = None,
    skills_dir: Path | None = None,
    host_os: str = "",
) -> list[dict[str, Any]]:
    """Resolve ordered, deduplicated skills for Base Cross-OS Ops + OS Default Scripting + Platform(s) + Services + Activity."""
    catalog = list_installed_skills(skills_dir)
    selected: dict[str, list[str]] = {}

    def _add(skill_name: str, reason: str) -> None:
        if catalog and skill_name not in catalog:
            return
        reasons = selected.setdefault(skill_name, [])
        if reason and reason not in reasons:
            reasons.append(reason)

    # 1. Universal default Cross-OS IT target administration skills (Windows/macOS/Linux/localhost)
    for sk in BASE_DEFAULT_SKILLS:
        _add(sk, "Default Cross-OS Ops")

    # 1b. OS-aware default scripting skill/tool: PowerShell on Windows, Bash scripting on non-Windows
    has_win, has_non_win = _classify_target_os_families(services, host_os=host_os)
    if has_win:
        _add("powershell-scripting", "Default Windows Scripting Skill")
    if has_non_win:
        _add("bash-scripting", "Default Non-Windows Bash Scripting Skill")

    # 2. Primary + Additional Project Types
    all_platforms: list[str] = []
    pf = (platform or "").strip()
    if pf and pf.lower() not in ("all platforms", "all project types"):
        all_platforms.append(pf)
    for ep in (extra_platforms or ()):
        s = str(ep or "").strip()
        if s and s not in all_platforms and s.lower() not in ("all platforms", "all project types"):
            all_platforms.append(s)

    for p_item in all_platforms:
        if p_item in PLATFORM_SKILLS:
            for sk in PLATFORM_SKILLS[p_item]:
                _add(sk, f"Project Type: {p_item}")

    for svc in (services or []):
        blob = " ".join(
            str(svc.get(k) or "")
            for k in ("target_type", "protocol", "service_app", "name", "short_name", "uri_or_path", "port")
        ).lower()
        if not blob.strip():
            continue
        for kws, sks, reason in SERVICE_SKILL_RULES:
            if any(kw in blob for kw in kws):
                for sk in sks:
                    _add(sk, reason)

    act_low = (activity or "").strip().lower()
    if act_low:
        pf_blob = " ".join(all_platforms).lower()
        for kws, sks, reason in ACTIVITY_SKILL_RULES:
            if any(kw in act_low for kw in kws):
                for sk in sks:
                    if sk == "wp-performance" and "wordpress" not in pf_blob and not any(
                        "wordpress" in str(s.get("service_app") or "").lower() for s in (services or [])
                    ):
                        continue
                    _add(sk, reason)

    result: list[dict[str, Any]] = []
    for name, reasons in selected.items():
        meta = dict(catalog.get(name) or {"name": name, "description": "", "path": "", "dir": ""})
        meta["reasons"] = reasons
        result.append(meta)
    return result


def resolve_mcps_for_platforms(platforms: list[str] | tuple[str, ...]) -> list[str]:
    """Return ordered, deduplicated portable MCP server IDs needed for the given Project Types."""
    out: list[str] = ["mcp-debugger"]
    for pf in (platforms or ()):
        for mid in PLATFORM_MCPS.get(str(pf or "").strip(), ()):
            if mid not in out:
                out.append(mid)
    return out


def supplement_project_connectors(
    project_dir: str | Path,
    platforms: list[str] | tuple[str, ...],
    services: list[dict[str, Any]] | None = None,
    *,
    activity: str = "",
    portable_root: Path | None = None,
    data_dir: Path | None = None,
    enable_mcps: bool = True,
    skills_dir: Path | None = None,
) -> dict[str, Any]:
    """Automatically provision & supplement Cline Skills, portable MCP Tools, and .clinerules for Project Types."""
    import json
    import workspace as hproj

    clean_plats: list[str] = []
    for p in (platforms or ()):
        s = str(p or "").strip()
        if s and s not in clean_plats:
            clean_plats.append(s)
    if not clean_plats:
        clean_plats = ["IT Services"]
    primary = clean_plats[0]
    extras = clean_plats[1:]

    skills = resolve_skills_for_context(
        primary, services, activity=activity, extra_platforms=extras, skills_dir=skills_dir,
    )
    skill_names = [s["name"] for s in skills if s.get("name")]
    # Preserve any project-provisioned skills declared in <project_dir>/app_profile.json (e.g. Workflow C)
    if project_dir and Path(project_dir).is_dir():
        prof_p = Path(project_dir) / "app_profile.json"
        if prof_p.is_file():
            try:
                pdoc = json.loads(prof_p.read_text(encoding="utf-8-sig"))
                for psk in (pdoc.get("skills") or []):
                    s_nm = str(psk or "").strip()
                    if s_nm and s_nm not in skill_names:
                        skill_names.append(s_nm)
            except Exception:
                pass
    ws_sync = {"ok": False, "synced": [], "removed": [], "target_dir": ""}
    if project_dir and Path(project_dir).is_dir():
        ws_sync = sync_workspace_skills(project_dir, skill_names, master_dir=skills_dir)
        try:
            hproj.ensure_clinerules_cross_os_and_types(project_dir, primary, extra_platforms=extras)
        except Exception:
            pass

    needed_mcps = resolve_mcps_for_platforms(clean_plats)
    enabled_mcps: list[str] = []
    if enable_mcps:
        try:
            root = Path(portable_root) if portable_root else _hp.get_app_root()
            base = Path(data_dir) if data_dir is not None else _hp.get_portable_cline_data_dir(root)
            mcp_path = register_portable_debug_mcps(root, data_dir=base)
            if mcp_path.is_file():
                doc = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
                servers = doc.get("mcpServers") or {}
                changed = False
                for mid in needed_mcps:
                    if mid in servers and isinstance(servers[mid], dict):
                        if servers[mid].get("disabled", False):
                            servers[mid]["disabled"] = False
                            changed = True
                        enabled_mcps.append(mid)
                if changed:
                    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        except Exception:
            pass

    return {
        "platforms": clean_plats,
        "skills": skill_names,
        "synced_skills": ws_sync.get("synced") or [],
        "mcps": needed_mcps,
        "enabled_mcps": enabled_mcps,
    }


def sync_workspace_skills(
    workspace_dir: str | Path,
    skill_names: list[str],
    *,
    master_dir: Path | None = None,
) -> dict[str, Any]:
    """Non-destructively sync selected skills into <workspace>\\.cline\\skills\\."""
    ws = Path(workspace_dir)
    if not ws.is_dir():
        return {"ok": False, "synced": [], "removed": [], "target_dir": ""}
    src_root = master_dir or get_master_skills_dir()
    dst_root = ws / ".cline" / "skills"
    dst_root.mkdir(parents=True, exist_ok=True)
    wanted = {s.strip() for s in skill_names if s and s.strip()}

    removed: list[str] = []
    for ent in list(dst_root.iterdir()):
        if not ent.is_dir():
            continue
        if (ent / _HUB_MANAGED_MARKER).is_file() and ent.name not in wanted:
            shutil.rmtree(ent, ignore_errors=True)
            removed.append(ent.name)

    synced: list[str] = []
    for name in sorted(wanted):
        src = src_root / name
        if not (src / "SKILL.md").is_file():
            alt = Path.home() / ".agents" / "skills" / name
            if (alt / "SKILL.md").is_file():
                src = alt
            else:
                continue
        dst = dst_root / name
        if dst.exists() and not (dst / _HUB_MANAGED_MARKER).is_file():
            synced.append(name)
            continue
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)
        (dst / _HUB_MANAGED_MARKER).write_text("managed-by-ai-agent-assistant\n", encoding="utf-8")
        synced.append(name)

    return {"ok": True, "synced": synced, "removed": removed, "target_dir": str(dst_root)}


def build_skills_directive(skills: list[dict[str, Any]]) -> str:
    """Build a compact active-skills directive for Cline & Direct Chat context."""
    names = [str(s.get("name") or "") for s in (skills or []) if s.get("name")]
    if not names:
        return ""
    slash_list = ", ".join(f"/{n}" for n in names)
    return (
        f"Active Agent Skills ({len(names)} loaded for this Platform/Services): {slash_list}\n"
        "Apply the relevant active skill procedures above before taking action."
    )


# ===========================================================================
# Capabilities & Connectors Catalog (absorbed from hub_capabilities.py)
# ===========================================================================

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import storage as db
import storage as _hp

ASSET_KINDS: tuple[str, ...] = ("Skill", "Tool", "Template")
ALL_SKILLS_OPTION = "All Skills"
ALL_TOOLS_OPTION = "All Tools"

SKILL_FRIENDLY_LABELS: dict[str, str] = {
    "app-owner-onboarding": "Project Setup & Living Docs",
    "verification-before-completion": "Verify & Test Before Finishing",
    "debugging-wizard": "Find & Fix Errors",
    "cross-os-target-admin": "Manage Windows, Mac & Linux Computers",
    "powershell-scripting": "Windows Automation (PowerShell)",
    "bash-scripting": "Linux & macOS Automation (Bash)",
    "sysadmin-it-discovery": "Computer & Network Health Check",
    "sysadmin-incident-diagnosis": "Troubleshoot Server & System Problems",
    "devops-engineer": "Servers, Containers & Deployment",
    "sre-engineer": "System Reliability & Recovery",
    "monitoring-expert": "Logs & Performance Monitoring",
    "security-reviewer": "Security & Privacy Review",
    "github-repo-ops": "GitHub Backup & Version Control",
    "mcp-live-debugging": "Live Code Step-Debugger",
    "open-interpreter-ops": "Open Interpreter (Remote AI Assistant)",
    "python-pro": "Python Programming",
    "php-pro": "PHP Programming",
    "cpp-pro": "C / C++ Programming",
    "sql-pro": "Databases & SQL Queries",
    "csharp-expert": "C# & .NET Programming",
    "msbuild": ".NET Project Builder",
    "excel-vba-ops": "Excel Macros & VBA",
    "xlsx": "Excel Spreadsheets & Data",
    "wp-project-triage": "WordPress Health Check",
    "wp-plugin-development": "WordPress Plugins",
    "wp-wpcli-and-ops": "WordPress Admin Commands",
    "wp-performance": "WordPress Speed & Performance",
    "wp-block-development": "WordPress Page Blocks",
    "wp-block-themes": "WordPress Themes & Styles",
    "wp-rest-api": "WordPress Web APIs",
    "wp-interactivity-api": "WordPress Interactive Pages",
    "wp-patterns": "WordPress Page Layouts",
    "wp-phpstan": "WordPress Code Quality Check",
    "wp-playground": "WordPress Sandbox Preview",
    "wp-env": "Local WordPress Environment",
    "novamira": "WordPress Site Manager (Novamira)",
    "novamira-core": "WordPress Safe Operations (Novamira)",
    "web-design-guidelines": "Website Design & Accessibility",
    "web-rendered-dom-css-debug": "Live Web Page & Style Inspector",
    "wp-xampp-xdebug-dbgp": "Local WordPress Live Debugger",
    "sysops-shell-ssh-rdp-diagnostics": "Remote Terminal & Desktop Diagnostics",
    "wordpress-router": "WordPress Project Assistant",
}

TOOL_FRIENDLY_LABELS: dict[str, str] = {
    "Python": "Python Runtime",
    "NodeJS": "Node.js Runtime",
    "Cline": "AI Coding Assistant (Cline)",
    "Git": "Git Version Control",
    "GitHubCLI": "GitHub Command Tool",
    "SSH (OpenSSH / DPAPI)": "Secure Remote Terminal (SSH)",
    "PowerShell (WinRM)": "Windows Remote PowerShell (WinRM)",
    "Bash (Linux / macOS)": "Linux & macOS Terminal (Bash)",
    "Remote Desktop UI (RDP :3389)": "Windows Remote Desktop (RDP)",
    "Thonny": "Python Editor (Thonny)",
    "XAMPP": "Local Web & Database Server (XAMPP)",
    "WP-CLI": "WordPress Admin Tool (WP-CLI)",
    "Novamira": "WordPress Site Manager (Novamira)",
    "ExcelCLI": "Excel Macro Import / Export Tool",
    "Docker": "Docker Containers",
    "Docker Compose": "Docker Multi-Container Apps",
    "Proxmox CLI (qm/pct/pvesh)": "Proxmox Virtual Machine Manager",
    "Open Interpreter": "Open Interpreter AI Agent",
    "docs-hub MCP": "Official Documentation Lookup",
    "web-search MCP": "Live Internet Search",
    "mcp-debugger MCP": "Interactive Step Debugger",
    "xdebug MCP": "PHP & WordPress Live Debugger",
    "chrome-devtools MCP": "Web Browser Page Inspector",
    "remote-ops MCP": "Remote Computer Control",
    "open-interpreter MCP": "Open Interpreter Remote Bridge",
    "Log Collectors": "System & App Log Viewer",
    "HTTP/SNMP Diagnostics": "Network & Web Health Checker",
    "Security Audit / Secret Scanner": "Security & Secrets Scanner",
    ".NET SDK": ".NET Development Kit",
    "CMake": "C / C++ Build Tool (CMake)",
    "Go (golang)": "Go Programming Tools",
    "Rust (rustc / cargo)": "Rust Programming Tools",
    "SQLite / DB CLI": "Database Query Tool",
    "MySQL/MariaDB": "MySQL / MariaDB Database Tools",
}

TEMPLATE_FRIENDLY_LABELS: dict[str, str] = {
    "SysAdmin: IT Discovery & Host Baseline": "Computer & Network Health Check",
    "SysAdmin: Incident Diagnosis & Troubleshooting": "Troubleshoot System or Server Error",
    "SysAdmin: Safe Deployment & Rollback": "Safe Software Update & Rollback Plan",
    "SysAdmin / Networking: Connectivity, DNS & Ports": "Check Network, DNS & Open Ports",
    "SysAdmin / Software & Updates (Windows: winget / Windows Update)": "Install & Update Windows Software",
    "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)": "Install & Update Linux Software",
    "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)": "Install & Update macOS Software",
    "Security & Hardening Audit": "Security & Privacy Check",
    "WordPress: Site Triage, WP-CLI & Performance": "WordPress Health & Speed Check",
    "WordPress / Website: Plugin, Theme or Frontend Build": "Build WordPress Feature or Web Page",
    "App Dev: Feature Implementation & Refactor": "Build or Improve a Feature",
    "App Dev: Bug Root-Cause & Live Debug": "Find & Fix a Software Bug",
    "Excel VBA: Workbook Macro & Module Workflow": "Update Excel Macros & Workbook",
    "ISO 29119 Testing: Test Case / Test Action Design": "Create Automated Check / Test",
    "PowerShell: Script, Module or Windows Automation": "Write Windows Automation Script",
    "App Ownership: Onboard New App / Refresh Living Docs": "Set Up Project & Refresh Docs",
    "IT Services Project": "IT Support & Infrastructure Project",
    "Website / WordPress Project": "Website / WordPress Project",
    "Application Project": "Software Application Project",
    "Excel Workbook Project": "Excel Workbook Project",
}

SKILL_TO_TOOLS: dict[str, tuple[str, ...]] = {
    "app-owner-onboarding": ("Cline", "Python", "Git", "docs-hub MCP", "web-search MCP"),
    "verification-before-completion": ("Cline", "Python", "docs-hub MCP", "mcp-debugger MCP"),
    "debugging-wizard": ("Cline", "Python", "mcp-debugger MCP", "xdebug MCP", "chrome-devtools MCP", "docs-hub MCP", "web-search MCP"),
    "cross-os-target-admin": ("PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "Open Interpreter", "open-interpreter MCP"),
    "powershell-scripting": ("PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)", "remote-ops MCP", "docs-hub MCP", "Cline"),
    "bash-scripting": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "docs-hub MCP", "Cline"),
    "sysadmin-it-discovery": ("PowerShell (WinRM)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "Remote Desktop UI (RDP :3389)", "remote-ops MCP", "HTTP/SNMP Diagnostics", "Proxmox CLI (qm/pct/pvesh)"),
    "sysadmin-incident-diagnosis": ("PowerShell (WinRM)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "Log Collectors", "HTTP/SNMP Diagnostics", "web-search MCP"),
    "devops-engineer": ("Docker", "Docker Compose", "Proxmox CLI (qm/pct/pvesh)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "Git"),
    "sre-engineer": ("Proxmox CLI (qm/pct/pvesh)", "Docker", "Docker Compose", "Log Collectors", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP"),
    "monitoring-expert": ("Log Collectors", "Proxmox CLI (qm/pct/pvesh)", "Docker", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP"),
    "security-reviewer": ("Security Audit / Secret Scanner", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP", "docs-hub MCP", "web-search MCP"),
    "github-repo-ops": ("Git", "GitHubCLI", "Cline", "Security Audit / Secret Scanner"),
    "mcp-live-debugging": ("mcp-debugger MCP", "xdebug MCP", "chrome-devtools MCP", "Python", "NodeJS"),
    "open-interpreter-ops": ("Open Interpreter", "open-interpreter MCP", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP"),
    "python-pro": ("Python", "Thonny", "mcp-debugger MCP", "docs-hub MCP", "Cline"),
    "php-pro": ("XAMPP", "xdebug MCP", "mcp-debugger MCP", "docs-hub MCP"),
    "cpp-pro": ("CMake", "mcp-debugger MCP", "docs-hub MCP"),
    "sql-pro": ("SQLite / DB CLI", "MySQL/MariaDB", "XAMPP", "docs-hub MCP"),
    "csharp-expert": (".NET SDK", "mcp-debugger MCP", "docs-hub MCP"),
    "msbuild": (".NET SDK", "PowerShell (WinRM)", "docs-hub MCP"),
    "excel-vba-ops": ("ExcelCLI", "docs-hub MCP", "Cline"),
    "xlsx": ("ExcelCLI", "Python", "Cline"),
    "wp-project-triage": ("XAMPP", "WP-CLI", "Novamira", "chrome-devtools MCP", "docs-hub MCP"),
    "wp-plugin-development": ("XAMPP", "WP-CLI", "Novamira", "xdebug MCP", "chrome-devtools MCP", "docs-hub MCP"),
    "wp-wpcli-and-ops": ("WP-CLI", "Novamira", "XAMPP", "SSH (OpenSSH / DPAPI)", "remote-ops MCP"),
    "wp-performance": ("XAMPP", "WP-CLI", "Novamira", "MySQL/MariaDB", "chrome-devtools MCP"),
    "novamira": ("Novamira", "WP-CLI", "XAMPP", "SSH (OpenSSH / DPAPI)"),
    "wordpress-router": ("XAMPP", "WP-CLI", "Novamira", "xdebug MCP", "chrome-devtools MCP"),
    "web-design-guidelines": ("chrome-devtools MCP", "NodeJS", "XAMPP", "docs-hub MCP"),
}

SKILL_TO_TEMPLATES: dict[str, tuple[str, ...]] = {
    "app-owner-onboarding": ("App Ownership: Onboard New App / Refresh Living Docs", "IT Services Project", "Application Project", "Website / WordPress Project", "Excel Workbook Project"),
    "verification-before-completion": ("ISO 29119 Testing: Test Case / Test Action Design", "SysAdmin: Safe Deployment & Rollback", "App Dev: Bug Root-Cause & Live Debug", "App Ownership: Onboard New App / Refresh Living Docs"),
    "debugging-wizard": ("App Dev: Bug Root-Cause & Live Debug", "SysAdmin: Incident Diagnosis & Troubleshooting", "WordPress: Site Triage, WP-CLI & Performance"),
    "cross-os-target-admin": ("IT Services Project", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "SysAdmin / Networking: Connectivity, DNS & Ports", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)"),
    "powershell-scripting": ("PowerShell: Script, Module or Windows Automation", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "SysAdmin: IT Discovery & Host Baseline", "IT Services Project", "Application Project"),
    "bash-scripting": ("SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "sysadmin-it-discovery": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin / Networking: Connectivity, DNS & Ports", "IT Services Project"),
    "sysadmin-incident-diagnosis": ("SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin / Networking: Connectivity, DNS & Ports", "IT Services Project"),
    "devops-engineer": ("SysAdmin: Safe Deployment & Rollback", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "IT Services Project"),
    "sre-engineer": ("SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "monitoring-expert": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "IT Services Project"),
    "security-reviewer": ("Security & Hardening Audit", "SysAdmin / Networking: Connectivity, DNS & Ports"),
    "github-repo-ops": ("App Ownership: Onboard New App / Refresh Living Docs", "SysAdmin: Safe Deployment & Rollback", "App Dev: Feature Implementation & Refactor"),
    "mcp-live-debugging": ("App Dev: Bug Root-Cause & Live Debug", "Application Project"),
    "open-interpreter-ops": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "python-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "php-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "cpp-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "sql-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "WordPress: Site Triage, WP-CLI & Performance"),
    "csharp-expert": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "msbuild": ("Application Project", "App Dev: Feature Implementation & Refactor"),
    "excel-vba-ops": ("Excel Workbook Project", "Excel VBA: Workbook Macro & Module Workflow"),
    "xlsx": ("Excel Workbook Project", "Excel VBA: Workbook Macro & Module Workflow"),
    "wp-project-triage": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "wp-plugin-development": ("Website / WordPress Project", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "wp-wpcli-and-ops": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "wp-performance": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "novamira": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "wordpress-router": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "web-design-guidelines": ("Website / WordPress Project", "WordPress / Website: Plugin, Theme or Frontend Build"),
}

TOOL_TO_TEMPLATES: dict[str, tuple[str, ...]] = {
    "PowerShell (WinRM)": ("PowerShell: Script, Module or Windows Automation", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "IT Services Project"),
    "Remote Desktop UI (RDP :3389)": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "IT Services Project"),
    "SSH (OpenSSH / DPAPI)": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "SysAdmin / Networking: Connectivity, DNS & Ports", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)", "IT Services Project"),
    "Bash (Linux / macOS)": ("SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "remote-ops MCP": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "SysAdmin / Networking: Connectivity, DNS & Ports", "IT Services Project"),
    "Open Interpreter": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "open-interpreter MCP": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "Docker": ("SysAdmin: Safe Deployment & Rollback", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "IT Services Project"),
    "Docker Compose": ("SysAdmin: Safe Deployment & Rollback", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "IT Services Project"),
    "Proxmox CLI (qm/pct/pvesh)": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "Security Audit / Secret Scanner": ("Security & Hardening Audit",),
    "HTTP/SNMP Diagnostics": ("SysAdmin / Networking: Connectivity, DNS & Ports", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting"),
    "Log Collectors": ("SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: IT Discovery & Host Baseline"),
    "XAMPP": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance", "WordPress / Website: Plugin, Theme or Frontend Build", "Application Project"),
    "WP-CLI": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "Novamira": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "xdebug MCP": ("App Dev: Bug Root-Cause & Live Debug", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "chrome-devtools MCP": ("WordPress / Website: Plugin, Theme or Frontend Build", "WordPress: Site Triage, WP-CLI & Performance", "App Dev: Bug Root-Cause & Live Debug"),
    "mcp-debugger MCP": ("App Dev: Bug Root-Cause & Live Debug", "Application Project"),
    "Python": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "Thonny": ("Application Project", "App Dev: Feature Implementation & Refactor"),
    "ExcelCLI": ("Excel Workbook Project", "Excel VBA: Workbook Macro & Module Workflow"),
    "Git": ("App Ownership: Onboard New App / Refresh Living Docs", "SysAdmin: Safe Deployment & Rollback", "App Dev: Feature Implementation & Refactor"),
    "GitHubCLI": ("App Ownership: Onboard New App / Refresh Living Docs", "SysAdmin: Safe Deployment & Rollback"),
}


def friendly_label(kind: str, canonical: str) -> str:
    """Return a clear, plain-English display label for any Skill, Tool, or Template."""
    raw = str(canonical or "").strip()
    if not raw:
        return ""
    ak = (kind or "").strip().lower().rstrip("s")
    if ak == "skill":
        if raw in SKILL_FRIENDLY_LABELS:
            return SKILL_FRIENDLY_LABELS[raw]
        acronyms = {"sql", "php", "wp", "vba", "api", "ssh", "rdp", "mcp", "ui", "css", "dom", "sre", "it", "ai"}
        return " ".join(w.upper() if w.lower() in acronyms else w.capitalize() for w in raw.replace("_", "-").split("-") if w)
    if ak == "tool":
        if raw in TOOL_FRIENDLY_LABELS:
            return TOOL_FRIENDLY_LABELS[raw]
        if raw.endswith(" MCP"):
            return f"{friendly_label('skill', raw[:-4].strip())} Integration"
        return raw
    if ak == "template":
        return TEMPLATE_FRIENDLY_LABELS.get(raw, raw)
    return raw


def canonical_name(kind: str, label_or_canonical: str, catalog: dict[str, dict[str, str]] | None = None) -> str:
    """Resolve either a friendly display label or canonical ID back to the canonical asset ID."""
    raw = str(label_or_canonical or "").strip()
    if not raw or raw in (ALL_SKILLS_OPTION, ALL_TOOLS_OPTION, "(none)"):
        return ""
    ak = (kind or "").strip().lower().rstrip("s")
    lmap = {"skill": SKILL_FRIENDLY_LABELS, "tool": TOOL_FRIENDLY_LABELS, "template": TEMPLATE_FRIENDLY_LABELS}.get(ak, {})
    if raw in lmap:
        return raw
    rl = raw.lower()
    for cid, flbl in lmap.items():
        if flbl.lower() == rl or cid.lower() == rl:
            return cid
    if catalog:
        bucket = catalog.get(f"{ak}s") or {}
        for cid in bucket:
            if cid.lower() == rl or friendly_label(ak, cid).lower() == rl:
                return cid
    return raw


BUILTIN_TOOLS_CATALOG: dict[str, str] = {
    "Python": "Portable Python 3 runtime for scripts, automation, and testing.",
    "NodeJS": "Portable Node.js runtime for Cline CLI, JS/TS tooling, and MCP servers.",
    "Cline": "Embedded autonomous AI coding & operations CLI agent.",
    "Git": "Portable Git version control CLI.",
    "GitHubCLI": "Portable GitHub CLI (gh) for repos, issues, PRs, and releases.",
    "SSH (OpenSSH / DPAPI)": "Native OpenSSH remote terminal with Zero-Key DPAPI credentials for Linux, macOS & Network targets.",
    "PowerShell (WinRM)": "Windows PowerShell 5.1 / 7 scripting and elevated WinRM remote administration.",
    "Bash (Linux / macOS)": "POSIX/Bash shell scripting and remote SSH automation for Linux & macOS targets.",
    "Remote Desktop UI (RDP :3389)": "Native Windows Remote Desktop GUI session (:3389) for interactive remote administration.",
    "Thonny": "Portable Python IDE bundled with AI Primer Agent.",
    "XAMPP": "Portable Apache, PHP, and MariaDB stack for local WordPress & PHP development.",
    "WP-CLI": "Official WordPress command-line management tool.",
    "Novamira": "REST-first WordPress operations CLI for safe local/remote site management.",
    "ExcelCLI": "Portable Excel VBA (vba-edit) module export/import tool.",
    "Docker": "Container runtime for building and managing isolated workloads.",
    "Docker Compose": "Multi-container declarative service orchestration via compose.yaml.",
    "Proxmox CLI (qm/pct/pvesh)": "Proxmox VE virtualization CLI for managing VMs, LXC containers, and cluster status.",
    "Open Interpreter": "Optional local or remote natural-language code execution agent bridged via MCP.",
    "docs-hub MCP": "Zero-auth authoritative documentation MCP covering 11 official language & platform docs.",
    "web-search MCP": "Live DuckDuckGo / SearXNG web search MCP for current APIs and troubleshooting.",
    "mcp-debugger MCP": "Interactive live step-debugger MCP for Python, JS/TS, C/C++, C#, Go, Rust, and Java.",
    "xdebug MCP": "Interactive PHP & WordPress Xdebug 3 (port 9003) step-debugger MCP.",
    "chrome-devtools MCP": "Headless Edge DOM, CSS, console, and network inspector MCP.",
    "remote-ops MCP": "Safe read-only-first SSH, WinRM, and RDP target management MCP.",
    "open-interpreter MCP": "Cline-to-Open-Interpreter delegation and config bridge MCP.",
}


_CATALOG_CACHE: dict[str, tuple[float, dict[str, dict[str, str]]]] = {}


def list_catalog_assets(app_root: Path | None = None, *, bypass_cache: bool = False) -> dict[str, dict[str, str]]:
    """Return all Skills, Tools/MCPs, and Templates currently available inside AI Primer Agent (short-TTL cached)."""
    import time as _t
    root = Path(app_root) if app_root else _hp.get_app_root()
    ckey = str(root).lower()
    now = _t.monotonic()
    if (not bypass_cache) and ckey in _CATALOG_CACHE:
        ts, cached = _CATALOG_CACHE[ckey]
        if (now - ts) < 10.0:
            return cached
    skills_dir = root / "Skills"
    raw_skills = list_installed_skills(skills_dir if skills_dir.is_dir() else None)
    skills = {k: str(v.get("description") or f"Agent Skill '{k}'").strip() for k, v in sorted(raw_skills.items())}
    tools = dict(sorted(BUILTIN_TOOLS_CATALOG.items(), key=lambda kv: kv[0].lower()))
    templates: dict[str, str] = {}
    import workspace as hproj
    for pf in list(hproj.PLATFORM_TEMPLATE_DIRS.keys()):
        for et in ("project", "task"):
            for pb in list_playbooks(platform=pf, entity_type=et, app_root=root):
                title = str(pb.get("title") or "").strip()
                if title and title not in templates:
                    templates[title] = str(pb.get("summary") or pb.get("description") or f"{et.title()} template for {pf}").strip()
    out = {"skills": skills, "tools": tools, "templates": templates}
    _CATALOG_CACHE[ckey] = (now, out)
    return out


def _scope_table_col(scope_kind: str) -> tuple[str, str, str]:
    sk = (scope_kind or "project").strip().lower()
    if sk == "workspace":
        return "workspaces", "metadata_json", "lower(title) = lower(?)"
    if sk == "task":
        return "tasks", "config_override_json", "lower(task_dir) = lower(?)"
    return "projects", "config_json", "lower(folder_path) = lower(?)"


def load_attached_capabilities(
    scope_kind: str, scope_key: str, *, db_path: Path | None = None,
) -> dict[str, list[str]]:
    """Load persisted attached {skills, tools, templates} for a Project, Workspace, or Task."""
    empty: dict[str, list[str]] = {"skills": [], "tools": [], "templates": []}
    key = str(scope_key or "").strip()
    if not key:
        return empty
    tbl, col, where_sql = _scope_table_col(scope_kind)
    try:
        db.init_db(db_path)
        con = sqlite3.connect(str(db.get_db_path(db_path)), timeout=2.0)
        try:
            row = con.execute(f"SELECT {col} FROM {tbl} WHERE {where_sql} LIMIT 1", (key,)).fetchone()
        finally:
            con.close()
        doc = json.loads(str(row[0])) if (row and row[0]) else {}
        att = doc.get("attached_capabilities") if isinstance(doc, dict) else None
        if not isinstance(att, dict):
            return empty
        return {k: [str(x).strip() for x in (att.get(k) or []) if str(x).strip()] for k in ("skills", "tools", "templates")}
    except Exception:
        return empty


def save_attached_capability(
    scope_kind: str, scope_key: str, asset_kind: str, asset_name: str, *, db_path: Path | None = None,
) -> dict[str, list[str]]:
    """Persist an attached Skill, Tool, or Template into the Project/Workspace/Task JSON column."""
    key = str(scope_key or "").strip()
    ak = {"skill": "skills", "skills": "skills", "tool": "tools", "tools": "tools", "template": "templates", "templates": "templates"}.get(
        (asset_kind or "").strip().lower(), "skills"
    )
    name = str(asset_name or "").strip()
    if not key or not name:
        return load_attached_capabilities(scope_kind, key, db_path=db_path)
    tbl, col, where_sql = _scope_table_col(scope_kind)
    try:
        db.init_db(db_path)
        con = sqlite3.connect(str(db.get_db_path(db_path)), timeout=2.0)
        try:
            row = con.execute(f"SELECT id, {col} FROM {tbl} WHERE {where_sql} LIMIT 1", (key,)).fetchone()
            if not row:
                return {ak: [name], **{k: [] for k in ("skills", "tools", "templates") if k != ak}}
            try:
                doc = json.loads(str(row[1] or "{}"))
                if not isinstance(doc, dict):
                    doc = {}
            except Exception:
                doc = {}
            att = doc.get("attached_capabilities")
            if not isinstance(att, dict):
                att = {"skills": [], "tools": [], "templates": []}
            lst = [str(x).strip() for x in (att.get(ak) or []) if str(x).strip()]
            if name not in lst:
                lst.append(name)
            att[ak] = lst
            doc["attached_capabilities"] = att
            con.execute(f"UPDATE {tbl} SET {col} = ? WHERE id = ?", (json.dumps(doc, ensure_ascii=False), int(row[0])))
            con.commit()
            return {k: [str(x) for x in (att.get(k) or [])] for k in ("skills", "tools", "templates")}
        finally:
            con.close()
    except Exception:
        return {"skills": [], "tools": [], "templates": []}


def _dedup(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        s = str(it or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _sync_single_skill_to_project(project_dir: Path, skill_name: str, app_root: Path) -> bool:
    """Copy a single master Skill into <Project>/.cline/skills/<skill_name> if missing."""
    try:
        src = app_root / "Skills" / skill_name
        if not src.is_dir():
            return False
        dst = project_dir / ".cline" / "skills" / skill_name
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst)
        return True
    except Exception:
        return False


def get_deployed_capabilities(
    scope_kind: str,
    context: dict[str, Any] | None = None,
    *,
    app_root: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Resolve currently deployed Skills, Tools/MCPs, and Templates for a Project, Workspace, or Task."""
    ctx = dict(context or {})
    root = Path(app_root) if app_root else _hp.get_app_root()
    sk = (scope_kind or "project").strip().lower()
    catalog = list_catalog_assets(root)

    ptype = str(ctx.get("project_type") or "IT Services").strip()
    subcats = list(ctx.get("subcategories") or [])
    ws_os = str(ctx.get("workspace_os") or "Windows").strip()
    services = list(ctx.get("services") or [])
    connections = list(ctx.get("connections") or [])
    scope_key = str(ctx.get("scope_key") or "").strip()
    proj_dir = str(ctx.get("project_dir") or "").strip()

    skills: list[str] = ["app-owner-onboarding", "verification-before-completion", "debugging-wizard"]
    tools: list[str] = ["Cline", "Python", "docs-hub MCP", "web-search MCP"]
    templates: list[str] = []

    import workspace as hproj
    bundle = hproj.resolve_subcategory_bundle(ptype, subcats)
    if sk in ("project", "task"):
        skills.extend(bundle.get("skills") or [])
        tools.extend(bundle.get("tools") or [])
        tools.extend(f"{m} MCP" if not str(m).endswith("MCP") else str(m) for m in (bundle.get("mcps") or []))
        if proj_dir and Path(proj_dir).is_dir():
            local_sk = Path(proj_dir) / ".cline" / "skills"
            if local_sk.is_dir():
                skills.extend(p.name for p in sorted(local_sk.iterdir()) if p.is_dir() and (p / "SKILL.md").is_file())

    if sk in ("workspace", "task"):
        osl = ws_os.lower()
        conn_blob = " ".join(
            (str(c.get("name") or "") + " " + str(c.get("protocol") or "")) if isinstance(c, dict) else str(c)
            for c in connections
        ).lower()
        if "win" in osl:
            skills.extend(["cross-os-target-admin", "powershell-scripting", "sysadmin-it-discovery"])
            tools.extend(["PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)", "remote-ops MCP"])
        else:
            skills.extend(["cross-os-target-admin", "bash-scripting", "sysadmin-it-discovery"])
            tools.extend(["SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP"])
        if "ssh" in conn_blob:
            tools.append("SSH (OpenSSH / DPAPI)")
        if "winrm" in conn_blob or "powershell" in conn_blob:
            skills.append("powershell-scripting")
            tools.append("PowerShell (WinRM)")
        if "rdp" in conn_blob or "remote desktop" in conn_blob:
            tools.append("Remote Desktop UI (RDP :3389)")
        if "interpreter" in conn_blob or any("interpreter" in str(s).lower() for s in services):
            skills.append("open-interpreter-ops")
            tools.extend(["Open Interpreter", "open-interpreter MCP"])
        if "proxmox" in osl or any("proxmox" in str(s).lower() for s in services):
            skills.extend(["devops-engineer", "sre-engineer"])
            tools.append("Proxmox CLI (qm/pct/pvesh)")
        if any("docker" in str(s).lower() for s in services):
            skills.append("devops-engineer")
            tools.extend(["Docker", "Docker Compose"])
        if any("wordpress" in str(s).lower() or "novamira" in str(s).lower() for s in services):
            skills.extend(["wordpress-router", "novamira"])
            tools.extend(["WP-CLI", "Novamira"])

    eff_pf = ptype
    if ptype == "Software Application" and subcats:
        for sc in subcats:
            if sc in hproj.PLATFORM_TEMPLATE_DIRS:
                eff_pf = sc
                break
        if eff_pf == "Software Application":
            eff_pf = "Python"
    et = "task" if sk == "task" else "project"
    for pb in list_playbooks(platform=eff_pf, entity_type=et, workspace_os=ws_os if sk != "project" else "", app_root=root):
        t = str(pb.get("title") or "").strip()
        if t:
            templates.append(t)
    if sk == "workspace":
        for pb in list_playbooks(platform=eff_pf, entity_type="task", workspace_os=ws_os, app_root=root):
            t = str(pb.get("title") or "").strip()
            if t:
                templates.append(t)

    att = load_attached_capabilities(sk, scope_key, db_path=db_path)
    skills.extend(att.get("skills") or [])
    tools.extend(att.get("tools") or [])
    templates.extend(att.get("templates") or [])
    final_skills, final_tools, final_templates = _dedup(skills), _dedup(tools), _dedup(templates)
    skill_labels = {k: friendly_label("skill", k) for k in final_skills}
    tool_labels = {k: friendly_label("tool", k) for k in final_tools}
    template_labels = {k: friendly_label("template", k) for k in final_templates}
    descriptions: dict[str, str] = {}
    for k in final_skills:
        d = catalog["skills"].get(k, f"Agent Skill '{skill_labels[k]}' deployed for this {sk}.")
        descriptions[f"skill:{k}"] = descriptions[f"skill:{skill_labels[k]}"] = d
    for k in final_tools:
        d = catalog["tools"].get(k, f"Tool '{tool_labels[k]}' deployed for this {sk}.")
        descriptions[f"tool:{k}"] = descriptions[f"tool:{tool_labels[k]}"] = d
    for k in final_templates:
        d = catalog["templates"].get(k, f"Template '{template_labels[k]}' for this {sk}.")
        descriptions[f"template:{k}"] = descriptions[f"template:{template_labels[k]}"] = d
    return {
        "scope_kind": sk, "scope_key": scope_key,
        "skills": final_skills, "tools": final_tools, "templates": final_templates,
        "display_skills": [skill_labels[k] for k in final_skills],
        "display_tools": [tool_labels[k] for k in final_tools],
        "display_templates": [template_labels[k] for k in final_templates],
        "skill_labels": skill_labels, "tool_labels": tool_labels, "template_labels": template_labels,
        "descriptions": descriptions, "attached": att,
    }


def _kw_overlap(a: str, b: str) -> bool:
    stop = {"and", "the", "for", "with", "app", "ops", "pro", "mcp", "tool", "tools", "project", "system"}
    ta = {w for w in a.lower().replace("-", " ").replace("_", " ").replace("/", " ").split() if len(w) >= 3 and w not in stop}
    tb = {w for w in b.lower().replace("-", " ").replace("_", " ").replace("/", " ").split() if len(w) >= 3 and w not in stop}
    return bool(ta & tb)


def filter_capabilities_for_selection(
    caps: dict[str, Any], *, selected_skill: str = "", selected_tool: str = "",
) -> dict[str, Any]:
    """Dynamically filter Tools by active Skill, and filter Templates by active Skill + active Tool."""
    all_tools = list(caps.get("tools") or [])
    all_templates = list(caps.get("templates") or [])
    sk_id = canonical_name("skill", selected_skill)
    tl_id = canonical_name("tool", selected_tool)

    if sk_id:
        linked_tools = {t.lower() for t in SKILL_TO_TOOLS.get(sk_id, ())}
        filt_tools = [t for t in all_tools if t.lower() in linked_tools]
        if not filt_tools:
            sk_lbl = friendly_label("skill", sk_id)
            filt_tools = [t for t in all_tools if _kw_overlap(f"{sk_id} {sk_lbl}", f"{t} {friendly_label('tool', t)}")]
        if not filt_tools:
            filt_tools = list(all_tools)
    else:
        filt_tools = list(all_tools)

    eff_tl = tl_id if (tl_id and any(t.lower() == tl_id.lower() for t in filt_tools)) else ""

    sk_tpls: list[str] = []
    if sk_id:
        linked_st = {t.lower() for t in SKILL_TO_TEMPLATES.get(sk_id, ())}
        sk_tpls = [t for t in all_templates if t.lower() in linked_st]
        if not sk_tpls:
            sk_lbl = friendly_label("skill", sk_id)
            sk_tpls = [t for t in all_templates if _kw_overlap(f"{sk_id} {sk_lbl}", f"{t} {friendly_label('template', t)}")]

    tl_tpls: list[str] = []
    if eff_tl:
        linked_tt = {t.lower() for t in TOOL_TO_TEMPLATES.get(eff_tl, ())}
        tl_tpls = [t for t in all_templates if t.lower() in linked_tt]
        if not tl_tpls:
            tl_lbl = friendly_label("tool", eff_tl)
            tl_tpls = [t for t in all_templates if _kw_overlap(f"{eff_tl} {tl_lbl}", f"{t} {friendly_label('template', t)}")]

    if sk_id and eff_tl:
        tl_set = {t.lower() for t in tl_tpls}
        filt_templates = [t for t in sk_tpls if t.lower() in tl_set] or tl_tpls or sk_tpls or list(all_templates)
    elif eff_tl:
        filt_templates = tl_tpls or list(all_templates)
    elif sk_id:
        filt_templates = sk_tpls or list(all_templates)
    else:
        filt_templates = list(all_templates)

    return {
        "skill_id": sk_id, "tool_id": eff_tl,
        "tools": filt_tools, "templates": filt_templates,
        "display_tools": [friendly_label("tool", t) for t in filt_tools],
        "display_templates": [friendly_label("template", t) for t in filt_templates],
        "filtered_by_skill": bool(sk_id), "filtered_by_tool": bool(eff_tl),
    }


def _match_catalog_item(asset_kind: str, query: str, catalog: dict[str, dict[str, str]]) -> str | None:
    """Return canonical catalog name if query matches an existing Skill, Tool, or Template (ID or friendly label)."""
    q = str(query or "").strip()
    if not q:
        return None
    ak = asset_kind.strip().lower().rstrip("s")
    bucket_key = {"skill": "skills", "tool": "tools", "template": "templates"}.get(ak, "skills")
    bucket = catalog.get(bucket_key) or {}
    ql = q.lower()
    for name in bucket:
        if name.lower() == ql or friendly_label(ak, name).lower() == ql:
            return name
    partial = [name for name in bucket if ql in name.lower() or ql in friendly_label(ak, name).lower()]
    if len(partial) == 1:
        return partial[0]
    return None


def _build_foss_request_prompt(
    scope_kind: str, asset_kind: str, query: str, context: dict[str, Any],
) -> str:
    """Build a structured, Free & Open Source (FOSS)-only Cline deployment prompt."""
    sk_label = scope_kind.strip().title()
    ak_label = asset_kind.strip().title()
    scope_name = str(context.get("scope_label") or context.get("scope_key") or sk_label).strip()
    proj_dir = str(context.get("project_dir") or "").strip()
    ptype = str(context.get("project_type") or "").strip()
    subcats = ", ".join(context.get("subcategories") or []) or "(none)"
    ws_os = str(context.get("workspace_os") or "").strip()
    target_hint = {
        "skill": "Create a reusable Agent Skill at `<Project>\\.cline\\skills\\<slug>\\SKILL.md` (and master `Skills\\<slug>\\SKILL.md` if reusable across projects).",
        "tool": "Source a portable Free & Open Source CLI or stdio MCP server (MIT/Apache-2.0/BSD/GPL), verify install steps & current syntax via Web Search / docs-hub MCP, and configure safely with zero plaintext secrets.",
        "template": "Create a structured, reusable User-Input Template in `Data\\custom_templates.json` (or `<Project>\\Templates\\`) so users can launch it cleanly from the UI.",
    }.get(asset_kind.strip().lower(), "")
    return (
        f"ON-DEMAND {ak_label.upper()} REQUEST ({sk_label}: {scope_name})\n"
        f"Requested {ak_label}: {query}\n"
        f"Context: Project Type={ptype or 'General'} | Sub-Categories={subcats}"
        + (f" | Workspace OS={ws_os}" if ws_os else "")
        + (f" | Folder={proj_dir}" if proj_dir else "")
        + "\n\n"
        "MANDATORY REQUIREMENTS:\n"
        "1. Free & Open Source (FOSS) ONLY: Source or author only MIT, Apache-2.0, BSD, or GPL-compatible Skills, Tools, MCPs, or Templates (no proprietary/paid lock-in).\n"
        "2. Verify first: Use active Web Search (`duckduckgo`) and `docs-hub` MCP to confirm official docs, license, and current syntax before installing or writing code.\n"
        f"3. Deploy cleanly: {target_hint}\n"
        f"4. Attach & Verify: Record the deployed {ak_label} onto this {sk_label} (via `hub_capabilities.save_attached_capability`) and run a quick read-only verification test so it appears immediately in the UI dropdown."
    )


def attach_or_request_capability(
    scope_kind: str,
    asset_kind: str,
    query: str,
    *,
    scope_key: str = "",
    context: dict[str, Any] | None = None,
    app_root: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Attach an existing app Skill/Tool/Template immediately, or build an AI FOSS sourcing prompt."""
    q = str(query or "").strip()
    ak = str(asset_kind or "Skill").strip().title()
    sk = (scope_kind or "project").strip().lower()
    if not q:
        return {"ok": False, "action": "error", "summary": f"Enter or select a {ak} name first."}
    root = Path(app_root) if app_root else _hp.get_app_root()
    ctx = dict(context or {})
    key = scope_key or str(ctx.get("scope_key") or "").strip()
    catalog = list_catalog_assets(root)
    matched = _match_catalog_item(ak, q, catalog)
    if matched:
        save_attached_capability(sk, key, ak, matched, db_path=db_path)
        synced = False
        if ak.lower() == "skill":
            pdir = str(ctx.get("project_dir") or "").strip()
            if pdir and Path(pdir).is_dir():
                synced = _sync_single_skill_to_project(Path(pdir), matched, root)
        return {
            "ok": True,
            "action": "attached",
            "asset_kind": ak,
            "asset_name": matched,
            "synced_to_project": synced,
            "summary": f"[Attached] Existing {ak} '{matched}' attached to {sk.title()}." + (" (Synced to .cline\\skills)" if synced else ""),
        }
    prompt = _build_foss_request_prompt(sk, ak, q, ctx)
    return {
        "ok": True,
        "action": "ai_request",
        "asset_kind": ak,
        "query": q,
        "prompt": prompt,
        "summary": f"[AI Request] '{q}' is not in the built-in catalog — sent FOSS sourcing & deployment request to Cline.",
    }


# ===========================================================================
# Task Playbooks & Brief Compiler (absorbed from hub_playbooks.py)
# ===========================================================================

import json
import shutil
from pathlib import Path
from typing import Any

import storage as _hp

ENTITY_TYPES = ("project", "task", "task_action", "test_case", "test_action")
ENTITY_LABELS = {
    "project": "Project",
    "task": "Task",
    "task_action": "Task Action",
    "test_case": "Test Case",
    "test_action": "Test Action",
}


def _f(
    key: str,
    caption: str,
    kind: str = "entry",
    *,
    placeholder: str = "",
    options: tuple[str, ...] = (),
    required: bool = False,
    default: str = "",
    help_text: str = "",
) -> dict[str, Any]:
    return {
        "key": key,
        "caption": caption,
        "kind": kind,
        "placeholder": placeholder,
        "options": list(options),
        "required": required,
        "default": default,
        "help": help_text or placeholder,
    }


PLAYBOOKS: dict[str, dict[str, Any]] = {
    "sysadmin_discovery": {
        "id": "sysadmin_discovery",
        "title": "SysAdmin: IT Discovery & Host Baseline",
        "platforms": ("IT Services",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "IT Discovery",
        "safety_mode": "readonly",
        "summary": "Read-only OS, hardware, network, listening port, service, and firewall baseline across targets.",
        "fields": [
            _f("objective", "Discovery Goal", "entry", required=True,
               placeholder="e.g. Baseline CPU/RAM/disk, open ports, and running services on @srv-web01"),
            _f("scope", "Discovery Scope", "combo", required=True, default="Full Host Baseline",
               options=("Full Host Baseline", "Network & Open Ports", "Services & Daemons", "Installed Software & Versions", "Firewall & Security Posture", "Web / DB Stack Discovery")),
            _f("constraints", "Guardrails & Output Limit", "entry",
               default="Read-only only; zero target modifications; truncate command output at source (<=50 lines)",
               placeholder="e.g. Read-only only; do not modify ~/.ssh/authorized_keys or firewall"),
            _f("acceptance", "Expected Output / Deliverable", "text",
               placeholder="e.g. Markdown inventory table of OS, IPs, open ports, active services, and anomalies"),
        ],
    },
    "sysadmin_diagnosis": {
        "id": "sysadmin_diagnosis",
        "title": "SysAdmin: Incident Diagnosis & Troubleshooting",
        "platforms": ("IT Services",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Incident Diagnosis & Troubleshooting",
        "safety_mode": "readonly",
        "summary": "Evidence-first triage across logs, services, ports, DNS, TLS, and resources with root cause + rollback.",
        "fields": [
            _f("symptom", "Observed Symptom / Error", "text", required=True,
               placeholder="e.g. HTTP 502 / connection refused on @srv-prod since 09:30; paste exact error code/message"),
            _f("timeframe", "Time Window & Recent Changes", "entry", default="Last 2 hours",
               placeholder="e.g. Started after service update / OS reboot 2 hours ago"),
            _f("severity", "Severity / Impact", "combo", default="High — Service Degraded",
               options=("Critical — Outage", "High — Service Degraded", "Medium — Intermittent", "Low — Investigation")),
            _f("repair_policy", "Remediation Policy", "combo", default="Diagnose & Propose Fix + Rollback (No Changes Yet)",
               options=("Diagnose Only (Strictly Read-Only)", "Diagnose & Propose Fix + Rollback (No Changes Yet)", "Diagnose, Apply Verified Fix & Confirm Recovery")),
            _f("acceptance", "Verification / Healthy State Criteria", "entry",
               placeholder="e.g. Service active, HTTP 200 on health URL, zero new ERROR entries in logs"),
        ],
    },
    "sysadmin_deployment": {
        "id": "sysadmin_deployment",
        "title": "SysAdmin: Safe Deployment & Rollback",
        "platforms": ("IT Services",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Deployment & Release",
        "safety_mode": "guarded_write",
        "summary": "Pre-flight verification, backup/snapshot, staged rollout, smoke tests, and explicit rollback command.",
        "fields": [
            _f("artifact", "Release Artifact / Source", "entry", required=True,
               placeholder="e.g. Deploy branch main / build artifact from @app-src to @srv-prod"),
            _f("environment", "Target Environment", "combo", required=True, default="Staging",
               options=("Local Dev", "Staging", "Production")),
            _f("backup_plan", "Pre-Deploy Backup / Snapshot", "entry", required=True,
               placeholder="e.g. Backup DB + config files to Backups/ before overwriting"),
            _f("rollback_plan", "Rollback Procedure", "entry", required=True,
               placeholder="e.g. Restore previous artifact/backup, restart service, re-verify health endpoint"),
            _f("acceptance", "Post-Deploy Smoke Checks", "text", required=True,
               placeholder="e.g. Health endpoint returns 200, version header matches, automated smoke tests PASS"),
        ],
    },
    "sysadmin_security": {
        "id": "sysadmin_security",
        "title": "Security & Hardening Audit",
        "platforms": ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET"),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Security Audit",
        "safety_mode": "readonly",
        "summary": "Audit exposed ports, auth/permissions, OWASP vulnerabilities, TLS, and secrets hygiene.",
        "fields": [
            _f("audit_focus", "Audit Focus", "combo", required=True, default="Full Security & Secrets Review",
               options=("Full Security & Secrets Review", "OWASP Code & Input Validation", "Host Firewall / Open Ports / SSH / WinRM", "WordPress Auth, Nonces & Capabilities", "TLS / SSL & HTTP Headers")),
            _f("objective", "Scope & Assets Under Review", "text", required=True,
               placeholder="e.g. Review @app-src and @wp-prod for SQLi, XSS, exposed .env/secrets, and weak ACLs"),
            _f("acceptance", "Report Format & Pass Gate", "entry",
               default="Prioritized Critical/High/Medium/Low findings with exact file/line/host fixes",
               placeholder="e.g. Zero Critical/High findings; redacted secrets; actionable patch plan"),
        ],
    },
    "wp_site_ops": {
        "id": "wp_site_ops",
        "title": "WordPress: Site Triage, WP-CLI & Performance",
        "platforms": ("WordPress & Websites",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "WordPress Maintenance & Performance",
        "safety_mode": "guarded_write",
        "summary": "Triage WordPress core/plugins/themes, run safe WP-CLI ops, and optimize slow queries/caching.",
        "fields": [
            _f("wp_op", "WordPress Operation", "combo", required=True, default="Project Triage & Health Check",
               options=("Project Triage & Health Check", "WP-CLI Safe Search-Replace (Dry Run First)", "Plugin / Theme Update & Compatibility Check", "Performance, Slow Queries & Caching Audit", "Database & Cron Maintenance")),
            _f("wp_env", "Environment Guardrail", "combo", required=True, default="Local Dev (XAMPP / Local WP)",
               options=("Local Dev (XAMPP / Local WP)", "Staging", "Live Production (Isolate Local Dev Tools)")),
            _f("objective", "Exact Task / Goal", "text", required=True,
               placeholder="e.g. Audit slow queries on @wp-local homepage, verify WP-CLI status, isolate bottlenecks"),
            _f("acceptance", "Verification Criteria", "entry",
               placeholder="e.g. wp core verify-checksums OK, zero PHP fatal/notices, TTFB improved"),
        ],
    },
    "wp_dev": {
        "id": "wp_dev",
        "title": "WordPress / Website: Plugin, Theme or Frontend Build",
        "platforms": ("WordPress & Websites",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "WordPress & Web Development",
        "safety_mode": "guarded_write",
        "summary": "Build or refine WordPress plugins/themes/blocks or modern responsive web UI.",
        "fields": [
            _f("component", "Component Type", "combo", required=True, default="Custom WordPress Plugin",
               options=("Custom WordPress Plugin", "Theme / Child Theme / Block", "REST API Endpoint", "Frontend HTML/CSS/JS UI", "Accessibility & Responsive Audit")),
            _f("objective", "Feature / Fix Specification", "text", required=True,
               placeholder="e.g. Add shortcode + settings page with nonce/capability checks in @wp-plugin"),
            _f("constraints", "Security & Compatibility Rules", "entry",
               default="Verify WP hooks/APIs first; escape output; validate nonces/capabilities; never commit wp-config.php",
               placeholder="e.g. PHP 8.2+, WP 6.x/7.x, zero jQuery regressions"),
            _f("acceptance", "Acceptance & Test Criteria", "text",
               placeholder="e.g. php -l passes on all files, Xdebug/browser check clean, zero console or PHP errors"),
        ],
    },
    "dev_feature": {
        "id": "dev_feature",
        "title": "App Dev: Feature Implementation & Refactor",
        "platforms": ("Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET", "Excel VBA", "WordPress & Websites"),
        "entities": ("project", "task", "task_action"),
        "activity": "Feature Development",
        "safety_mode": "guarded_write",
        "summary": "Capture clear requirements, target modules/services, constraints, and automated tests for Cline.",
        "fields": [
            _f("objective", "Feature / Change Objective", "text", required=True,
               placeholder="e.g. Implement normalized CSV importer in @app-src with validation and unit tests"),
            _f("architecture", "Target Modules / Interfaces", "entry",
               placeholder="e.g. @app-src/importer.py, existing DB schema, public API signature"),
            _f("constraints", "Coding & Runtime Constraints", "entry",
               placeholder="e.g. Clean/compact/succinct; Python 3.11 / PowerShell 5.1+7 / C++20 / PHP 8.2 / .NET 9"),
            _f("acceptance", "Acceptance Criteria & Test Command", "text", required=True,
               placeholder="e.g. pytest / Pester / Parser::ParseFile / dotnet test / phpunit passes 100%"),
        ],
    },
    "dev_debug": {
        "id": "dev_debug",
        "title": "App Dev: Bug Root-Cause & Live Debug",
        "platforms": ("Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET", "Excel VBA", "WordPress & Websites", "IT Services"),
        "entities": ("task", "task_action", "test_case", "test_action"),
        "activity": "Bug Debugging",
        "safety_mode": "guarded_write",
        "summary": "Hypothesis-driven root-cause analysis using mcp-debugger, Xdebug (:9003), or Chrome DevTools.",
        "fields": [
            _f("symptom", "Bug Symptom & Reproduction Steps", "text", required=True,
               placeholder="e.g. Running command X on @app-src raises KeyError / crash on line 142"),
            _f("debugger", "Live Debugger Strategy", "combo", default="Auto-Select (mcp-debugger / Xdebug)",
               options=("Auto-Select (mcp-debugger / Xdebug)", "mcp-debugger (Python / JS / C++ / .NET)", "Xdebug MCP (PHP / WordPress :9003)", "Chrome DevTools MCP (Frontend)", "Static + Unit Test Reproduction")),
            _f("expected", "Expected Correct Behavior", "entry", required=True,
               placeholder="e.g. Should return HTTP 200 / valid parsed dict without crashing"),
            _f("acceptance", "Regression Test Requirement", "entry",
               default="Add an automated regression test that fails before the fix and passes after",
               placeholder="e.g. Add test_null_payload() and verify full test suite passes"),
        ],
    },
    "vba_workbook": {
        "id": "vba_workbook",
        "title": "Excel VBA: Workbook Macro & Module Workflow",
        "platforms": ("Excel VBA",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Excel VBA Development",
        "safety_mode": "guarded_write",
        "summary": "Backup workbook, export/edit src/ modules via ExcelCLI (vba-edit), enforce Option Explicit & PtrSafe.",
        "fields": [
            _f("workbook", "Target Workbook (.xlsm / .xlsb)", "entry", required=True,
               placeholder="e.g. @vba-book (FinanceModel.xlsm) — ensure Excel has closed exclusive lock"),
            _f("vba_op", "VBA Operation", "combo", required=True, default="Export -> Refactor -> Import via vba-edit",
               options=("Export -> Refactor -> Import via vba-edit", "New Macro / Worksheet Automation", "64-Bit PtrSafe Win32 API Migration", "Performance Optimization (2D Variant Arrays)", "Formula & Workbook Data Analysis (xlsx)")),
            _f("objective", "Macro / Sheet Requirements", "text", required=True,
               placeholder="e.g. Speed up RefreshSummary macro using Variant arrays and restore ScreenUpdating on error"),
            _f("acceptance", "Backup & Verification Gate", "entry", required=True,
               default="Timestamped backup in Backups/; Option Explicit verified; test copy macro run PASS",
               placeholder="e.g. Backup confirmed, Debug->Compile clean, totals match expected sheet"),
        ],
    },
    "test_verification": {
        "id": "test_verification",
        "title": "ISO 29119 Testing: Test Case / Test Action Design",
        "platforms": ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET"),
        "entities": ("test_case", "test_action"),
        "activity": "Testing & Verification",
        "safety_mode": "readonly",
        "summary": "Design repeatable read-only or mocked-stub verification steps with explicit assertions.",
        "fields": [
            _f("objective", "What Is Being Verified (Requirement / Behavior)", "entry", required=True,
               placeholder="e.g. Verify @wp-prod returns HTTP 200 and security headers without mutating state"),
            _f("test_level", "Test Level", "combo", required=True, default="Integration",
               options=("Unit", "Integration", "System", "Regression", "Smoke", "Security")),
            _f("safety_mode", "Execution Safety Mode", "combo", required=True, default="readonly",
               options=("readonly", "mocked_stub", "guarded_write")),
            _f("steps", "Input / Command / Action Steps", "text", required=True,
               placeholder="e.g. 1. Probe @srv-web01 port 443  2. GET /health  3. Assert JSON status=='ok'"),
            _f("expected", "Expected Pass Assertion(s)", "text", required=True,
               placeholder="e.g. Exit code 0, HTTP 200, latency < 500ms, zero filesystem mutations"),
        ],
    },
    "sysadmin_networking": {
        "id": "sysadmin_networking",
        "title": "SysAdmin / Networking: Connectivity, DNS & Ports",
        "platforms": ("IT Services",),
        "os_families": ("All",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Networking",
        "activity": "Networking & Connectivity",
        "safety_mode": "readonly",
        "summary": "Diagnose or configure NICs, DNS, routing, listening ports, TLS, and firewall rules.",
        "fields": [
            _f("objective", "Networking Objective / Issue", "text", required=True,
               placeholder="e.g. Trace DNS timeout or verify TCP 443/5985 reachability between hosts"),
            _f("net_scope", "Network Focus", "combo", required=True, default="DNS & Routing",
               options=("DNS & Routing", "Firewall & Listening Ports", "NIC / IP / VLAN Configuration", "VPN / Remote Access (SSH / WinRM)", "TLS / Certificate Chain")),
            _f("constraints", "Safety & Change Guardrails", "entry",
               default="Run read-only diagnostics first; never lock out active SSH/WinRM/RDP access"),
            _f("acceptance", "Verification Criteria", "entry", required=True,
               placeholder="e.g. DNS resolves <50ms, port test succeeds, zero unintended firewall exposure"),
        ],
    },
    "sysadmin_software_windows": {
        "id": "sysadmin_software_windows",
        "title": "SysAdmin / Software & Updates (Windows: winget / Windows Update)",
        "platforms": ("IT Services",),
        "os_families": ("Windows",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Software & Updates",
        "activity": "Software Installation & Updates",
        "safety_mode": "guarded_write",
        "summary": "Install, upgrade, or audit Windows software via winget, MSI, PowerShell, or Windows Update.",
        "fields": [
            _f("packages", "Target Application(s) / Updates", "entry", required=True,
               placeholder="e.g. Git, Python 3.12, OpenSSH, or pending Windows security patches"),
            _f("method", "Install / Update Method", "combo", required=True, default="winget (Silent / Verified)",
               options=("winget (Silent / Verified)", "Windows Update / PowerShell Audit", "MSI / EXE Installer", "Portable Deployment")),
            _f("constraints", "Reboot & Backup Policy", "entry",
               default="Check current versions first; do not auto-reboot; back up configs first"),
            _f("acceptance", "Post-Install Verification", "entry", required=True,
               placeholder="e.g. Expected version reported and dependent service healthy"),
        ],
    },
    "sysadmin_software_linux": {
        "id": "sysadmin_software_linux",
        "title": "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)",
        "platforms": ("IT Services",),
        "os_families": ("Linux",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Software & Updates",
        "activity": "Software Installation & Updates",
        "safety_mode": "guarded_write",
        "summary": "Audit, install, or patch Linux packages via apt/dnf/zypper and verify systemd services.",
        "fields": [
            _f("packages", "Target Package(s) / Daemons", "entry", required=True,
               placeholder="e.g. nginx, certbot, security updates via apt/dnf"),
            _f("method", "Package Manager", "combo", required=True, default="apt (Debian / Ubuntu)",
               options=("apt (Debian / Ubuntu)", "dnf / yum (RHEL / Rocky / Fedora)", "Container / Docker Update", "Binary / Tarball Release")),
            _f("constraints", "Maintenance & Rollback Guardrails", "entry",
               default="Dry-run first; backup /etc configs before changes; verify systemd units"),
            _f("acceptance", "Post-Update Verification", "entry", required=True,
               placeholder="e.g. Package version matches, systemctl is-active OK, zero journalctl errors"),
        ],
    },
    "sysadmin_software_macos": {
        "id": "sysadmin_software_macos",
        "title": "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)",
        "platforms": ("IT Services",),
        "os_families": ("macOS",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Software & Updates",
        "activity": "Software Installation & Updates",
        "safety_mode": "guarded_write",
        "summary": "Manage Homebrew formulae/casks, macOS softwareupdate, Firewall, and launchctl daemons.",
        "fields": [
            _f("packages", "Target App / Formula / macOS Setting", "entry", required=True,
               placeholder="e.g. brew upgrade git python, or verify Remote Login & Firewall"),
            _f("method", "Management Tool", "combo", required=True, default="Homebrew (brew)",
               options=("Homebrew (brew)", "softwareupdate (macOS Updates)", "launchctl / System Settings", "Manual PKG / DMG Audit")),
            _f("constraints", "Safety Guardrails", "entry",
               default="Check current version first; do not disable SIP or FileVault"),
            _f("acceptance", "Post-Change Verification", "entry", required=True,
               placeholder="e.g. Expected version active and service/connectivity confirmed"),
        ],
    },
    "sysadmin_project_ops": {
        "id": "sysadmin_project_ops",
        "title": "IT Services Project",
        "platforms": ("IT Services",),
        "os_families": ("All",),
        "entities": ("project",),
        "sub_category": "Infrastructure & Ops",
        "activity": "IT Services Project Setup",
        "safety_mode": "readonly",
        "summary": "",
        "fields": [
            _f("objective", "Project Description", "text", required=False,
               placeholder="e.g. Standardize monitoring, patching, and backup runbooks for office computers"),
            _f("focus_area", "Main Focus Area", "combo", required=True, default="Networking & Security",
               options=("Cloud & Hybrid Systems", "Incident Troubleshooting", "Networking & Security", "Server Administration & Monitoring", "Software Install & Updates")),
            _f("constraints", "Safety Rules", "text",
               default="Read-only checks first; always confirm a backup and rollback plan before making changes"),
        ],
    },
    "wp_project_site": {
        "id": "wp_project_site",
        "title": "Website / WordPress Project",
        "platforms": ("WordPress & Websites",),
        "os_families": ("All",),
        "entities": ("project",),
        "sub_category": "Website & CMS",
        "activity": "WordPress Project Setup",
        "safety_mode": "guarded_write",
        "summary": "",
        "fields": [
            _f("objective", "Website Description", "text", required=False,
               placeholder="e.g. Maintain and speed up our WordPress website and custom features"),
            _f("environment", "Hosting Setup", "combo", required=True, default="Local PC + Live Website",
               options=("Local PC + Live Website", "Local PC + Staging + Live Website", "Local PC Only", "Static Website")),
            _f("constraints", "Safety Rules", "text",
               default="Never push local dev tools or wp-config.php to the live site; always back up the database first"),
        ],
    },
    "dev_project_app": {
        "id": "dev_project_app",
        "title": "Application Project",
        "platforms": ("Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET"),
        "os_families": ("All",),
        "entities": ("project",),
        "sub_category": "Application Development",
        "activity": "Software Project Setup",
        "safety_mode": "guarded_write",
        "summary": "",
        "fields": [
            _f("objective", "Application Description", "text", required=False,
               placeholder="e.g. High-level summary of what this application does (up to 5 lines)"),
            _f("runtime", "Software / Tools Used", "combo",
               placeholder="Choose the installed software used to run this project"),
            _f("test_gate", "How to Check / Test", "combo",
               placeholder="Choose how to check that changes work properly"),
        ],
    },
    "ps_script_module": {
        "id": "ps_script_module",
        "title": "PowerShell: Script, Module or Windows Automation",
        "platforms": ("PowerShell",),
        "os_families": ("All",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "sub_category": "PowerShell Automation",
        "activity": "PowerShell Development",
        "safety_mode": "guarded_write",
        "summary": "Build clean, compact, succinct PowerShell 5.1/7 scripts or modules with AST ParseFile & Pester validation.",
        "fields": [
            _f("objective", "Script / Module Objective", "text", required=True,
               placeholder="e.g. Automate Windows service audit and CSV export with -WhatIf support"),
            _f("ps_runtime", "Target PowerShell Version", "combo", required=True, default="Windows PowerShell 5.1 & PowerShell 7",
               options=("Windows PowerShell 5.1 & PowerShell 7", "Windows PowerShell 5.1 Only", "PowerShell 7+ (pwsh Cross-Platform)")),
            _f("constraints", "Coding & Safety Guardrails", "entry",
               default="Clean, compact, succinct ASCII-safe UTF-8 (no BOM); -LiteralPath; zero hardcoded secrets"),
            _f("acceptance", "Verification & Test Gate", "entry", required=True,
               default="Parser::ParseFile 0 errors; Invoke-Pester / -WhatIf dry-run PASS"),
        ],
    },
    "app_owner_onboarding": {
        "id": "app_owner_onboarding",
        "title": "App Ownership: Onboard New App / Refresh Living Docs",
        "platforms": ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET"),
        "os_families": ("All",),
        "entities": ("task", "task_action"),
        "sub_category": "Governance & Ownership",
        "activity": "Application Onboarding & Living Docs Ownership",
        "safety_mode": "guarded_write",
        "summary": "Onboard a new application folder or audit & refresh existing living files (.clinerules, .clineignore, Project.md, Specifications.md, Testing.md, README.md) and surface missing tools, skills, or user info.",
        "fields": [
            _f("mode", "Ownership Workflow", "combo", required=True, default="Onboard New Application Folder",
               options=(
                   "Onboard New Application Folder",
                   "Audit & Refresh Existing Project Files",
                   "Both (Full Ownership Review & Update)",
               )),
            _f("objective", "Application Scope & Recent Changes", "text", required=True,
               placeholder="e.g. Scan @app-src, learn stack/architecture, check required living docs & ignore files, and list any missing tools/skills/info"),
            _f("constraints", "Non-Destructive & Security Guardrails", "entry",
               default="Plan mode first; non-destructive updates preserving user edits & HUB blocks; zero plaintext secrets; no runtime code edits unless approved"),
            _f("acceptance", "Ownership Readiness Criteria", "text", required=True,
               default="All required files (.clinerules, .clineignore/.gitignore/.ignore, Project.md Quick State, Specifications.md, Testing.md, README.md) accurate & synced; gap audit of missing tools/skills/user info reported; baseline checks verified"),
        ],
    },
    "vba_project_workbook": {
        "id": "vba_project_workbook",
        "title": "Excel Workbook Project",
        "platforms": ("Excel VBA",),
        "os_families": ("Windows", "macOS"),
        "entities": ("project",),
        "sub_category": "Excel Automation",
        "activity": "Excel VBA Project Setup",
        "safety_mode": "guarded_write",
        "summary": "",
        "fields": [
            _f("objective", "Workbook Description", "text", required=False,
               placeholder="e.g. Automate monthly financial consolidation and reporting macros"),
            _f("workbook", "Excel Workbook File(s)", "entry", required=True,
               placeholder="e.g. MonthlyReport.xlsm (keep Backups/ copy before edits)"),
            _f("constraints", "Safety Rules", "text",
               default="Option Explicit + 64-bit PtrSafe; always keep a backup copy in Backups/ before editing"),
        ],
    },
}

SERVICE_FIELD_OVERLAYS: tuple[tuple[tuple[str, ...], str, list[dict[str, Any]]], ...] = (
    (
        ("http", "https", "apache", "nginx", "iis", "url", "rest api"),
        "HTTP / Web Service Context",
        [
            _f("svc_http_path", "Endpoint Path / Route", "entry", placeholder="e.g. /wp-json/wp/v2/posts or /api/health"),
            _f("svc_http_expect", "Expected HTTP Status / TLS", "combo", default="200 OK (Valid TLS)",
               options=("200 OK (Valid TLS)", "200 OK (Local HTTP)", "301/302 Redirect", "401/403 Auth Guard", "Custom")),
        ],
    ),
    (
        ("wordpress", "wp"),
        "WordPress Service Context",
        [
            _f("svc_wp_scope", "WordPress Scope", "combo", default="Site Health & Plugins",
               options=("Site Health & Plugins", "Custom Plugin", "Theme / Blocks", "WP-CLI / Cron / Cache", "Database / Search-Replace")),
        ],
    ),
    (
        ("php", "xdebug", "9003"),
        "PHP / Xdebug Context",
        [
            _f("svc_php_debug", "Xdebug Trigger Mode", "combo", default="Trigger on Request (Port 9003)",
               options=("Trigger on Request (Port 9003)", "CLI Script Debug (XDEBUG_TRIGGER=1)", "Static / php -l Only")),
        ],
    ),
    (
        ("mysql", "mariadb", "postgres", "postgresql", "sqlite", "sql server", "database"),
        "Database Service Context",
        [
            _f("svc_db_access", "Database Operation Mode", "combo", default="Read-Only Query / EXPLAIN",
               options=("Read-Only Query / EXPLAIN", "Schema Inspection & Index Tuning", "Backup & Controlled Migration")),
            _f("svc_db_schema", "Database / Table Scope", "entry", placeholder="e.g. wp_posts, wp_options or hub.db targets"),
        ],
    ),
    (
        ("ssh", "ssh-dpapi", "ssh-key", "winrm", "local"),
        "Host / Transport Context",
        [
            _f("svc_host_unit", "Service / Daemon / Process Name", "entry", placeholder="e.g. apache2, nginx, mysql, WinRM, w3svc"),
        ],
    ),
)


DEFAULT_SERVICES_BY_PROJECT_TYPE: dict[str, list[str]] = {
    "IT Services": ["SSH", "WinRM"],
    "WordPress & Websites": ["WordPress", "Apache", "MySQL"],
    "Python": ["Python"],
    "PowerShell": ["PowerShell", "WinRM"],
    "PHP": ["PHP / Xdebug", "Apache"],
    "Excel VBA": ["Excel / Office"],
    "C# / VB.NET": [".NET / ASP.NET"],
    "C / C++": ["C / C++ Service"],
}


def default_services_for_project_type(project_type: str, workspace_os: str = "") -> list[str]:
    """Return suggested default Workspace Services matching Project Type and OS (PowerShell on Windows, Bash on non-Windows)."""
    out = list(DEFAULT_SERVICES_BY_PROJECT_TYPE.get((project_type or "").strip(), ["Custom"]))
    os_fam = normalize_os_family(workspace_os) if workspace_os else ""
    if os_fam == "Windows" and "PowerShell" not in out:
        out.append("PowerShell")
    elif os_fam in ("Linux", "macOS") and "Bash Shell" not in out:
        out.append("Bash Shell")
    return out


def get_available_runtimes_for_platform(project_type: str, app_root: Path | None = None) -> list[str]:
    """Return a curated pick-list of runtimes & toolchains actually available for the selected Project Type."""
    root = Path(app_root) if app_root else _hp.get_app_root()
    pf = (project_type or "Python").strip()
    opts: list[str] = []

    def _add(label: str) -> None:
        if label and label not in opts:
            opts.append(label)

    thonny_py = _hp.resolve_software_path(Path("Thonny") / "python.exe", root)
    embed_py = _hp.resolve_software_path(Path("Python") / "python.exe", root)
    xampp_php = _hp.resolve_software_path(Path("XAMPP") / "php" / "php.exe", root)
    xdebug_dll = _hp.resolve_software_path(Path("XAMPP") / "php" / "ext" / "php_xdebug.dll", root)
    node_exe = _hp.resolve_software_path(Path("NodeJS") / "node.exe", root)
    wp_cli = _hp.resolve_software_path(Path("WP-CLI") / "wp-cli.phar", root)
    excel_cli = _hp.resolve_software_path(Path("ExcelCLI") / "excelcli.exe", root)
    git_exe = _hp.resolve_software_path(Path("Git") / "cmd" / "git.exe", root)

    if pf == "Python":
        if thonny_py.is_file():
            _add("Python 3 (Built-in Portable — Thonny)")
            _add("Python 3 + Windows App Builder (EXE via PyInstaller)")
        if embed_py.is_file():
            _add("Python 3 (Lightweight Embeddable)")
        if shutil.which("python") or shutil.which("py"):
            _add("Python 3 (System Installed)")
        if node_exe.is_file():
            _add("Python 3 + Node.js Helper Tools")
        if not opts:
            _add("Python 3 (Standard Library)")
    elif pf == "PowerShell":
        if shutil.which("pwsh"):
            _add("PowerShell 7 (pwsh)")
        _add("Windows PowerShell 5.1 (powershell.exe)")
        _add("PowerShell Remoting (WinRM / SSH)")
    elif pf == "PHP":
        if xampp_php.is_file():
            xd = " + Xdebug" if xdebug_dll.is_file() else ""
            _add(f"PHP (Built-in Portable XAMPP{xd})")
        if shutil.which("php"):
            _add("PHP (System Installed)")
        if shutil.which("composer"):
            _add("PHP + Composer Packages")
        if not opts:
            _add("PHP + Local Web Server (XAMPP)")
    elif pf == "WordPress & Websites":
        if xampp_php.is_file():
            xd = " + Xdebug" if xdebug_dll.is_file() else ""
            _add(f"Local Web Server (XAMPP Apache / MariaDB / PHP{xd})")
        if wp_cli.is_file():
            _add("WordPress Manager (WP-CLI + Portable PHP)")
        if node_exe.is_file():
            _add("Web Frontend Tools (Node.js)")
        _add("WordPress Local / Staging Website")
    elif pf == "C / C++":
        if shutil.which("cmake"):
            _add("C / C++ Build System (CMake)")
        if shutil.which("g++") or shutil.which("gcc"):
            _add("C / C++ Compiler (GCC / MinGW)")
        if shutil.which("clang++") or shutil.which("clang"):
            _add("C / C++ Compiler (LLVM Clang)")
        if shutil.which("msbuild") or shutil.which("cl"):
            _add("Visual Studio C++ Tools (MSVC / MSBuild)")
        if not opts:
            _add("C / C++ Compiler Tools")
    elif pf == "C# / VB.NET":
        if shutil.which("dotnet"):
            _add(".NET Application Tools (dotnet)")
        if shutil.which("msbuild"):
            _add("Visual Studio Build Tools (MSBuild)")
        if not opts:
            _add(".NET / Visual Studio")
    elif pf == "Excel VBA":
        if excel_cli.is_file():
            _add("Microsoft Excel + Portable Macro Tool (ExcelCLI)")
        _add("Microsoft Excel Macros (64-Bit VBA)")
    else:
        if shutil.which("pwsh"):
            _add("PowerShell 7 + Remote Access (SSH / WinRM / RDP)")
        _add("Windows PowerShell + Remote Access (SSH / WinRM / RDP)")
        if git_exe.is_file() or shutil.which("bash"):
            _add("Linux / macOS Shell (Git Bash & OpenSSH)")
    return sorted(opts, key=lambda s: s.lower())


def get_available_test_commands_for_platform(
    project_type: str,
    app_root: Path | None = None,
    project_dir: str | Path | None = None,
) -> list[str]:
    """Return a curated pick-list of runnable verification & test commands appropriate to the Project Type."""
    root = Path(app_root) if app_root else _hp.get_app_root()
    pdir = Path(project_dir) if project_dir else None
    pf = (project_type or "Python").strip()
    opts: list[str] = []

    def _add(cmd: str) -> None:
        if cmd and cmd not in opts:
            opts.append(cmd)

    thonny_py = _hp.resolve_software_path(Path("Thonny") / "python.exe", root)
    xampp_php = _hp.resolve_software_path(Path("XAMPP") / "php" / "php.exe", root)
    wp_bat = _hp.resolve_software_path(Path("WP-CLI") / "wp.bat", root)
    excel_cli = _hp.resolve_software_path(Path("ExcelCLI") / "excelcli.exe", root)

    if pf == "Python":
        if (pdir and ((pdir / "tests" / "test_dev_hub.py").is_file() or (pdir / "bin" / "test_dev_hub.py").is_file())) or (root / "tests" / "test_dev_hub.py").is_file() or (root / "bin" / "test_dev_hub.py").is_file():
            _add("Run Full Application Test Suite (test_dev_hub.py)")
        if thonny_py.is_file():
            _add("Check Python Files for Syntax Errors (py_compile)")
            _add("Run Project Unit Tests (unittest)")
        if shutil.which("pytest"):
            _add("Run Automated Pytest Checks (pytest)")
        if not opts:
            _add("Check Python Files for Syntax Errors (py_compile)")
            _add("Run Project Unit Tests (unittest)")
    elif pf == "PowerShell":
        _add("Check PowerShell Scripts for Syntax Errors (Parser::ParseFile)")
        _add("Run PowerShell Pester Tests (Invoke-Pester)")
        _add("Run PowerShell Script Analyzer & -WhatIf Dry-Run")
    elif pf == "PHP":
        if xampp_php.is_file():
            _add("Check PHP Files for Syntax Errors (Portable XAMPP)")
        if shutil.which("phpunit"):
            _add("Run PHPUnit Automated Tests (phpunit)")
        _add("Check PHP Syntax & Live Debug Connection (Xdebug)")
    elif pf == "WordPress & Websites":
        if xampp_php.is_file():
            _add("Check PHP Syntax & Local Website Health (XAMPP)")
        if wp_bat.is_file():
            _add("Check WordPress Core & Plugins (WP-CLI)")
        _add("Check Pages & Console Errors in Browser (Chrome DevTools)")
    elif pf == "C / C++":
        if shutil.which("ctest"):
            _add("Run Automated CTest Suite (ctest)")
        if shutil.which("cmake"):
            _add("Build Application & Run Tests (CMake + CTest)")
        if shutil.which("g++"):
            _add("Check C++ Code for Compiler Warnings (g++)")
        _add("Build & Run Project Tests")
    elif pf == "C# / VB.NET":
        if shutil.which("dotnet"):
            _add("Build & Run .NET Tests (dotnet test)")
            _add("Run Quick Unit Tests (dotnet test --filter Unit)")
        if shutil.which("msbuild"):
            _add("Build Release Project (MSBuild)")
        if not opts:
            _add("Build & Run .NET Tests (dotnet test)")
    elif pf == "Excel VBA":
        if excel_cli.is_file():
            _add("Verify Workbook Macros Export & Import (ExcelCLI)")
        _add("Compile Macros & Check 64-Bit Compatibility (Excel VBA)")
    else:
        _add("Check PowerShell Scripts for Syntax Errors")
        _add("Check Remote Computer Connections (SSH / WinRM / RDP)")
        _add("Verify Services & Rollback Health After Changes")
    return sorted(opts, key=lambda s: s.lower())


def list_playbooks(
    platform: str = "",
    entity_type: str = "",
    services: list[dict[str, Any]] | None = None,
    *,
    workspace_os: str = "",
    include_custom: bool = True,
    app_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Return matching Templates strictly scoped to Project Type, entity type, and Workspace OS."""
    pf = (platform or "").strip()
    et = (entity_type or "").strip().lower()
    os_fam = normalize_os_family(workspace_os) if workspace_os else "Cross-Platform"

    pool: list[dict[str, Any]] = list(PLAYBOOKS.values())
    if include_custom:
        pool.extend(load_custom_templates(app_root))

    scored: list[tuple[int, int, str, dict[str, Any]]] = []
    for pb in pool:
        if et and et not in (pb.get("entities") or ()):
            continue
        plats = pb.get("platforms") or ()
        if pf and pf.lower() not in ("all platforms", "all project types") and pf not in plats:
            continue
        os_fams = pb.get("os_families") or ("All",)
        if os_fam != "Cross-Platform" and "All" not in os_fams and os_fam not in os_fams:
            continue
        os_rank = 0 if (os_fam != "Cross-Platform" and os_fam in os_fams) else 1
        rank = 0 if (pf and plats and plats[0] == pf) else 1
        if et == "project" and tuple(pb.get("entities") or ()) == ("project",):
            rank = -1
        if et in ("test_case", "test_action") and pb["id"] == "test_verification":
            rank = -1
        scored.append((rank, os_rank, str(pb["title"]).lower(), pb))

    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    return [x[3] for x in scored]


def get_playbook_by_id(playbook_id: str, app_root: Path | None = None) -> dict[str, Any] | None:
    if playbook_id in PLAYBOOKS:
        return PLAYBOOKS[playbook_id]
    for c in load_custom_templates(app_root):
        if c.get("id") == playbook_id:
            return c
    return None


def get_playbook_fields(
    playbook_id: str,
    services: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return base Playbook fields plus dynamic overlays matching selected Target Services."""
    pb = PLAYBOOKS.get(playbook_id) or next(iter(PLAYBOOKS.values()))
    fields = [dict(f) for f in pb["fields"]]
    seen_keys = {f["key"] for f in fields}

    svc_blob = " ".join(
        str(s.get(k) or "") for s in (services or []) for k in ("protocol", "service_app", "target_type", "name", "port")
    ).lower()
    if svc_blob.strip():
        for kws, group_title, overlay_fields in SERVICE_FIELD_OVERLAYS:
            if any(kw in svc_blob for kw in kws):
                for of in overlay_fields:
                    if of["key"] not in seen_keys:
                        item = dict(of)
                        item["group"] = group_title
                        fields.append(item)
                        seen_keys.add(of["key"])
    return fields


def validate_playbook_values(
    playbook_id: str,
    values: dict[str, str],
    services: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Return list of human-readable missing required field errors."""
    errs: list[str] = []
    for f in get_playbook_fields(playbook_id, services):
        if f.get("required"):
            v = str(values.get(f["key"]) or "").strip()
            if not v:
                errs.append(f"'{f['caption']}' is required.")
    return errs


def compile_llm_optimal_brief(
    *,
    entity_type: str,
    title: str,
    platform: str,
    playbook_id: str,
    values: dict[str, str],
    selected_targets: list[dict[str, Any]] | None = None,
    all_targets: list[dict[str, Any]] | None = None,
    active_skills: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compile a deterministic, token-efficient Markdown brief optimized for Cline & LLMs."""
    import storage as hdt

    pb = PLAYBOOKS.get(playbook_id) or next(iter(PLAYBOOKS.values()))
    ent_lbl = ENTITY_LABELS.get(entity_type, entity_type.replace("_", " ").title())
    sel_list = list(selected_targets or [])
    skills = list(active_skills) if active_skills is not None else resolve_skills_for_context(
        platform, sel_list, activity=pb.get("activity", ""),
    )

    lines: list[str] = [
        f"## {ent_lbl}: {title.strip() or pb['title']}",
        f"- **Platform:** {platform or 'IT Services'}",
        f"- **Playbook:** {pb['title']} ({pb.get('activity', '')})",
        f"- **Safety Mode:** {values.get('safety_mode') or pb.get('safety_mode', 'guarded_write')}",
    ]
    if skills:
        lines.append("- **Active Skills:** " + ", ".join(f"`/{s['name']}`" for s in skills if s.get("name")))

    if sel_list:
        lines.append("\n### Bound Targets, Services & Folders")
        for t in sel_list:
            sn = str(t.get("short_name") or "").strip()
            tag = f"`@{sn}`" if sn else f"`#{t.get('id', '')}`"
            lines.append(f"- {tag} -> {hdt.format_target_short_summary(t)}")

    lines.append("\n### Structured Requirements")
    fields = get_playbook_fields(playbook_id, sel_list)
    raw_text_parts: list[str] = [title]
    for f in fields:
        val = str(values.get(f["key"]) or "").strip()
        if not val:
            continue
        raw_text_parts.append(val)
        if "\n" in val:
            lines.append(f"- **{f['caption']}:**\n  " + val.replace("\n", "\n  "))
        else:
            lines.append(f"- **{f['caption']}:** {val}")

    lookup_pool = list(all_targets) if all_targets is not None else sel_list
    expanded = hdt.expand_shorthand_references("\n".join(raw_text_parts), lookup_pool)
    if expanded["resolved"]:
        sel_sns = {str(t.get("short_name") or "").lower() for t in sel_list}
        extra_refs = [r for r in expanded["resolved"] if str(r.get("short_name") or "").lower() not in sel_sns]
        if extra_refs:
            lines.append("\n### Resolved @Shorthand References")
            for r in extra_refs:
                lines.append(f"- `@{r['short_name']}` -> {r['summary']}")

    lines.append(
        "\n### Execution Instructions for Cline\n"
        "Follow the Active Skills above, respect the Safety Mode and Guardrails, "
        "verify with concrete evidence before declaring completion, and summarize Actions Planned/Taken."
    )

    brief_md = "\n".join(lines).strip()
    return {
        "title": title.strip() or pb["title"],
        "entity_type": entity_type,
        "platform": platform,
        "playbook_id": pb["id"],
        "playbook_title": pb["title"],
        "safety_mode": values.get("safety_mode") or pb.get("safety_mode", "guarded_write"),
        "active_skills": [s["name"] for s in skills if s.get("name")],
        "target_ids": [int(t["id"]) for t in sel_list if t.get("id") is not None],
        "resolved_shorthands": expanded["resolved"],
        "values": dict(values),
        "brief_markdown": brief_md,
        "payload_json": json.dumps({
            "playbook_id": pb["id"],
            "platform": platform,
            "active_skills": [s["name"] for s in skills if s.get("name")],
            "fields": dict(values),
            "targets": [str(t.get("short_name") or t.get("name") or "") for t in sel_list],
        }, ensure_ascii=True),
    }


# ===========================================================================
# Embedded Cline Runner & Output Streamer (absorbed from hub_embedded_cline.py)
# ===========================================================================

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
        import storage as _hv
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
            import storage as _hp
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
            import storage as _hp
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
            import storage as _hp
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
                import storage as _hlog
                events_block = _hlog.format_preserved_events_section([target, mirror_cand])
            except Exception:
                events_block = ""
            content = "\n".join(header_lines) + body + "\n" + exchanges_block + events_block
            target.write_text(content, encoding="utf-8")
            mirror_done = self._mirror_log_to_root(target, content)
            self._active_log_path = target
            try:
                import storage as _hlog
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


class EmbeddedTaskPane(ttk.Frame):
    """Inline editable Task / Issue viewer & editor for the Cline UI Right Pane."""

    ITEM_TYPES: tuple[str, ...] = ("Task", "Issue", "Error Report", "Enhancement Request")
    PRIORITIES: tuple[str, ...] = ("High", "Medium", "Low")
    STATUSES: tuple[str, ...] = ("Open", "Scheduled", "In Progress", "Failed", "Completed", "Closed")

    def __init__(
        self,
        parent: tk.Widget,
        *,
        on_select_task: Callable[[dict[str, Any]], None] | None = None,
        on_save_task: Callable[[dict[str, Any]], tuple[bool, str, dict[str, Any] | None]] | None = None,
        on_refresh: Callable[[], None] | None = None,
        on_open_explorer: Callable[[dict[str, Any] | None], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        hover_binder: Callable[[tk.Widget, str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_select_task = on_select_task
        self._on_save_task = on_save_task
        self._on_refresh = on_refresh
        self._on_open_explorer = on_open_explorer
        self._on_status = on_status
        self._tasks: list[dict[str, Any]] = []
        self._choice_map: dict[str, dict[str, Any]] = {}
        self._current_task: dict[str, Any] | None = None
        self._loading = False
        self._dirty = False

        self.sel_var = tk.StringVar(value="(No Task / Issue selected)")
        self.item_type_var = tk.StringVar(value="Task")
        self.priority_var = tk.StringVar(value="Medium")
        self.status_var = tk.StringVar(value="Open")
        self.title_var = tk.StringVar(value="")
        self.meta_var = tk.StringVar(value="Select a Task or Issue above, or click 'New Task' in the toolbar.")
        self.badge_var = tk.StringVar(value="No Task / Issue selected")

        self._build_header(hover_binder)
        self._build_body(hover_binder)
        self._set_form_enabled(False)

    def _build_header(self, hover_binder: Callable[[tk.Widget, str], None] | None) -> None:
        hdr = tk.Frame(self, bg="#f3f4f6", bd=1, relief="groove")
        hdr.pack(fill="x")
        tk.Label(
            hdr, text="Task / Issue:", bg="#f3f4f6", fg="#111827",
            font=("Segoe UI", 8, "bold"), padx=6, pady=2,
        ).pack(side="left")
        for attr, txt, cmd, tip in (
            ("open_explorer_btn", "Explorer", self._open_in_explorer, "Open this Task / Issue in Project Explorer."),
            ("open_folder_btn", "Folder", self.open_task_folder, "Open this Task / Issue folder in File Explorer."),
            ("refresh_btn", "\u21bb", self._trigger_refresh, "Reload Tasks / Issues from the active Project."),
        ):
            btn = tk.Button(
                hdr, text=txt, command=cmd, font=("Segoe UI", 8, "bold"),
                relief="raised", bd=1, cursor="hand2", bg="#e5e7eb", fg="#111827", padx=6, pady=0,
            )
            btn.pack(side="right", padx=(2, 3), pady=1)
            setattr(self, attr, btn)
            if hover_binder:
                hover_binder(btn, tip)

        self.task_select_cb = ttk.Combobox(
            hdr, textvariable=self.sel_var, state="readonly", font=("Segoe UI", 8), width=28,
        )
        self.task_select_cb.pack(side="left", fill="x", expand=True, padx=(2, 4), pady=2)
        self.task_select_cb.bind("<<ComboboxSelected>>", self._on_selector_changed)
        if hover_binder:
            hover_binder(self.task_select_cb, "Switch or view any Task / Issue in the active Project.")

    def _build_body(self, hover_binder: Callable[[tk.Widget, str], None] | None) -> None:
        body = ttk.Frame(self, padding=(8, 6, 8, 6))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(4, weight=2)
        body.rowconfigure(6, weight=1)

        meta_row = ttk.Frame(body)
        meta_row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        for ci in (1, 3, 5):
            meta_row.columnconfigure(ci, weight=1)
        ttk.Label(meta_row, text="Type:", font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w")
        self.item_type_cb = ttk.Combobox(
            meta_row, textvariable=self.item_type_var, values=self.ITEM_TYPES, state="readonly", width=15, font=("Segoe UI", 8),
        )
        self.item_type_cb.grid(row=0, column=1, sticky="ew", padx=(4, 8))
        ttk.Label(meta_row, text="Priority:", font=("Segoe UI", 8, "bold")).grid(row=0, column=2, sticky="w")
        self.priority_cb = ttk.Combobox(
            meta_row, textvariable=self.priority_var, values=self.PRIORITIES, state="readonly", width=9, font=("Segoe UI", 8),
        )
        self.priority_cb.grid(row=0, column=3, sticky="ew", padx=(4, 8))
        ttk.Label(meta_row, text="Status:", font=("Segoe UI", 8, "bold")).grid(row=0, column=4, sticky="w")
        self.status_cb = ttk.Combobox(
            meta_row, textvariable=self.status_var, values=self.STATUSES, state="readonly", width=11, font=("Segoe UI", 8),
        )
        self.status_cb.grid(row=0, column=5, sticky="ew", padx=(4, 0))
        for cb in (self.item_type_cb, self.priority_cb, self.status_cb):
            cb.bind("<<ComboboxSelected>>", lambda _e: self._mark_dirty())

        ttk.Label(body, text="Title:", font=("Segoe UI", 8, "bold")).grid(row=1, column=0, sticky="w", pady=(2, 4))
        self.title_ent = ttk.Entry(body, textvariable=self.title_var, font=("Segoe UI", 9, "bold"))
        self.title_ent.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 4))
        self.title_ent.bind("<KeyRelease>", lambda _e: self._mark_dirty())

        self.meta_lbl = tk.Label(
            body, textvariable=self.meta_var, bg="#f9fafb", fg="#4b5563",
            font=("Segoe UI", 8), anchor="w", justify="left", padx=4, pady=2,
        )
        self.meta_lbl.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 4))

        ttk.Label(body, text="Details / Description:", font=("Segoe UI", 8, "bold")).grid(row=3, column=0, columnspan=2, sticky="w")
        desc_wrap = ttk.Frame(body)
        desc_wrap.grid(row=4, column=0, columnspan=2, sticky="nsew", pady=(2, 6))
        desc_wrap.columnconfigure(0, weight=1)
        desc_wrap.rowconfigure(0, weight=1)
        self.desc_txt = tk.Text(
            desc_wrap, height=6, wrap="word", font=("Segoe UI", 9),
            bg="#ffffff", fg="#111827", bd=1, relief="sunken", padx=5, pady=4,
        )
        desc_sb = ttk.Scrollbar(desc_wrap, orient="vertical", command=self.desc_txt.yview)
        self.desc_txt.configure(yscrollcommand=desc_sb.set)
        self.desc_txt.grid(row=0, column=0, sticky="nsew")
        desc_sb.grid(row=0, column=1, sticky="ns")
        self.desc_txt.bind("<KeyRelease>", lambda _e: self._mark_dirty())

        ttk.Label(body, text="How to Check / Test:", font=("Segoe UI", 8, "bold")).grid(row=5, column=0, columnspan=2, sticky="w")
        chk_wrap = ttk.Frame(body)
        chk_wrap.grid(row=6, column=0, columnspan=2, sticky="nsew", pady=(2, 6))
        chk_wrap.columnconfigure(0, weight=1)
        chk_wrap.rowconfigure(0, weight=1)
        self.check_txt = tk.Text(
            chk_wrap, height=3, wrap="word", font=("Segoe UI", 9),
            bg="#ffffff", fg="#111827", bd=1, relief="sunken", padx=5, pady=4,
        )
        chk_sb = ttk.Scrollbar(chk_wrap, orient="vertical", command=self.check_txt.yview)
        self.check_txt.configure(yscrollcommand=chk_sb.set)
        self.check_txt.grid(row=0, column=0, sticky="nsew")
        chk_sb.grid(row=0, column=1, sticky="ns")
        self.check_txt.bind("<KeyRelease>", lambda _e: self._mark_dirty())

        foot = tk.Frame(self, bg="#f3f4f6", bd=1, relief="groove", padx=6, pady=4)
        foot.pack(fill="x", side="bottom")
        self.badge_lbl = tk.Label(
            foot, textvariable=self.badge_var, bg="#f3f4f6", fg="#475569",
            font=("Segoe UI", 8, "bold"), anchor="w",
        )
        self.badge_lbl.pack(side="left", fill="x", expand=True)
        self.save_btn = tk.Button(
            foot, text="Save", command=self.save_current, font=("Segoe UI", 8, "bold"),
            relief="raised", bd=1, cursor="hand2", bg="#1d4ed8", fg="#ffffff",
            activebackground="#1e40af", activeforeground="#ffffff", padx=12, pady=1,
        )
        self.save_btn.pack(side="right", padx=(4, 0))
        self.toggle_close_btn = tk.Button(
            foot, text="Mark Closed", command=self.toggle_closed, font=("Segoe UI", 8, "bold"),
            relief="raised", bd=1, cursor="hand2", bg="#e5e7eb", fg="#111827", padx=8, pady=1,
        )
        self.toggle_close_btn.pack(side="right", padx=(4, 0))
        if hover_binder:
            hover_binder(self.save_btn, "Save edits to the database and task.json / task.md.")
            hover_binder(self.toggle_close_btn, "Toggle this Task / Issue between Open and Closed.")

    @staticmethod
    def _choice_label(rec: dict[str, Any]) -> str:
        itype = str(rec.get("item_type") or "Task").strip() or "Task"
        title = str(rec.get("title") or "Untitled").strip()
        st = str(rec.get("status") or "Open").strip() or "Open"
        return f"[{itype}] {title} ({st})"

    @staticmethod
    def _read_disk_task_meta(task_dir: str) -> dict[str, Any]:
        if not task_dir:
            return {}
        tj = Path(task_dir) / "task.json"
        if not tj.is_file():
            return {}
        try:
            data = json.loads(tj.read_text(encoding="utf-8", errors="replace"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _set_form_enabled(self, enabled: bool) -> None:
        cb_state = "readonly" if enabled else "disabled"
        ent_state = "normal" if enabled else "disabled"
        for cb in (self.item_type_cb, self.priority_cb, self.status_cb):
            with contextlib.suppress(tk.TclError):
                cb.configure(state=cb_state)
        for w in (self.title_ent, self.desc_txt, self.check_txt, self.save_btn, self.toggle_close_btn, self.open_folder_btn):
            with contextlib.suppress(tk.TclError):
                w.configure(state=ent_state)

    def _sync_close_btn_label(self) -> None:
        is_closed = self.status_var.get().strip() in ("Closed", "Completed")
        with contextlib.suppress(tk.TclError):
            self.toggle_close_btn.configure(text=("Reopen" if is_closed else "Mark Closed"))

    def _mark_dirty(self) -> None:
        if self._loading or self._current_task is None:
            return
        self._dirty = True
        self._sync_close_btn_label()
        self.badge_var.set("Unsaved changes")
        with contextlib.suppress(tk.TclError):
            self.badge_lbl.configure(fg="#b45309")

    def is_dirty(self) -> bool:
        return self._dirty

    def load_tasks(self, tasks: list[dict[str, Any]], active_task: dict[str, Any] | None = None) -> None:
        """Populate the Task/Issue selector and display active_task for inline editing."""
        self._tasks = [dict(t) for t in tasks]
        self._choice_map.clear()
        choices: list[str] = []
        active_key = ""
        act_id = active_task.get("id") if isinstance(active_task, dict) else None
        act_dir = str((active_task or {}).get("task_dir") or "").strip().lower()
        act_title = str((active_task or {}).get("title") or "").strip().lower()
        resolved_active: dict[str, Any] | None = None

        for idx, rec in enumerate(self._tasks):
            lbl = self._choice_label(rec)
            if lbl in self._choice_map:
                lbl = f"{lbl} #{idx + 1}"
            self._choice_map[lbl] = rec
            choices.append(lbl)
            r_id = rec.get("id")
            r_dir = str(rec.get("task_dir") or "").strip().lower()
            r_title = str(rec.get("title") or "").strip().lower()
            if active_task is not None and (
                (act_id is not None and r_id is not None and int(act_id) == int(r_id))
                or (act_dir and r_dir and act_dir == r_dir)
                or (not act_dir and act_title and r_title == act_title)
            ):
                active_key = lbl
                resolved_active = rec

        if active_task is not None and resolved_active is None:
            lbl = self._choice_label(active_task)
            self._choice_map[lbl] = dict(active_task)
            choices.insert(0, lbl)
            active_key = lbl
            resolved_active = dict(active_task)

        self._loading = True
        try:
            self.task_select_cb.configure(values=tuple(choices))
            if resolved_active is not None:
                self.sel_var.set(active_key)
                self._populate_form(resolved_active)
            else:
                self.sel_var.set("(No Task / Issue selected)" if choices else "(No Tasks / Issues in project)")
                self._populate_form(None)
        finally:
            self._loading = False

    def _populate_form(self, rec: dict[str, Any] | None) -> None:
        self._current_task = dict(rec) if rec is not None else None
        self._dirty = False
        if rec is None:
            self._set_form_enabled(True)
            self.item_type_var.set("Task")
            self.priority_var.set("Medium")
            self.status_var.set("Open")
            self.title_var.set("")
            self.meta_var.set("No active Task / Issue. Select one from the dropdown above or click 'New Task'.")
            self.desc_txt.delete("1.0", "end")
            self.check_txt.delete("1.0", "end")
            self._set_form_enabled(False)
            self.badge_var.set("General Session (no Task / Issue)")
            self.badge_lbl.configure(fg="#475569")
            return

        tdir = str(rec.get("task_dir") or "").strip()
        disk = self._read_disk_task_meta(tdir)
        itype = str(rec.get("item_type") or disk.get("item_type") or "Task").strip()
        prio = str(rec.get("priority") or disk.get("priority") or "Medium").strip()
        st = str(rec.get("status") or disk.get("status") or "Open").strip()
        if st == "Blocked":
            st = "Failed"
        elif st == "Not Started":
            st = "Open"
        title = str(rec.get("title") or (Path(tdir).name if tdir else "Untitled")).strip()
        desc = str(rec.get("description") or disk.get("description") or "").strip()
        chk = str(rec.get("comments") or disk.get("check_test") or disk.get("comments") or "").strip()

        self._set_form_enabled(True)
        self.item_type_var.set(itype if itype in self.ITEM_TYPES else "Task")
        self.priority_var.set(prio if prio in self.PRIORITIES else "Medium")
        self.status_var.set(st if st in self.STATUSES else "Open")
        self.title_var.set(title)
        self.desc_txt.delete("1.0", "end")
        if desc:
            self.desc_txt.insert("1.0", desc)
        self.check_txt.delete("1.0", "end")
        if chk:
            self.check_txt.insert("1.0", chk)

        meta_parts: list[str] = []
        created_s = _hp.format_ts(rec.get("created_at"), short=True) if hasattr(_hp, "format_ts") else ""
        closed_s = _hp.format_ts(rec.get("closed_at"), short=True) if hasattr(_hp, "format_ts") else ""
        if created_s:
            meta_parts.append(f"Created: {created_s}")
        if closed_s:
            meta_parts.append(f"Closed: {closed_s}")
        if tdir:
            meta_parts.append(f"Folder: {tdir}")
        self.meta_var.set("  |  ".join(meta_parts) if meta_parts else "Active Task / Issue")
        self._sync_close_btn_label()
        self.badge_var.set("Saved")
        self.badge_lbl.configure(fg="#1e7a46")
        if not tdir or not Path(tdir).is_dir():
            self.open_folder_btn.configure(state="disabled")

    def get_form_payload(self) -> dict[str, Any]:
        base = dict(self._current_task or {})
        base.update({
            "title": self.title_var.get().strip(),
            "item_type": self.item_type_var.get().strip() or "Task",
            "priority": self.priority_var.get().strip() or "Medium",
            "status": self.status_var.get().strip() or "Open",
            "description": self.desc_txt.get("1.0", "end").strip(),
            "comments": self.check_txt.get("1.0", "end").strip(),
        })
        return base

    def save_current(self) -> bool:
        if self._current_task is None or self._on_save_task is None:
            return False
        payload = self.get_form_payload()
        if not payload["title"]:
            self.badge_var.set("Title is required")
            self.badge_lbl.configure(fg="#b91c1c")
            return False
        ok, msg, saved = self._on_save_task(payload)
        if not ok:
            self.badge_var.set(msg or "Save failed")
            self.badge_lbl.configure(fg="#b91c1c")
            return False
        if isinstance(saved, dict):
            self._current_task = dict(saved)
        self._dirty = False
        self._sync_close_btn_label()
        self.badge_var.set("Saved")
        self.badge_lbl.configure(fg="#1e7a46")
        if self._on_status and msg:
            self._on_status(msg)
        return True

    def toggle_closed(self) -> bool:
        if self._current_task is None:
            return False
        is_closed = self.status_var.get().strip() in ("Closed", "Completed")
        self.status_var.set("Open" if is_closed else "Closed")
        self._sync_close_btn_label()
        return self.save_current()

    def open_task_folder(self) -> bool:
        tdir = str((self._current_task or {}).get("task_dir") or "").strip()
        p = Path(tdir) if tdir else Path()
        if not tdir or not p.is_dir():
            return False
        try:
            if IS_WINDOWS:
                os.startfile(str(p))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
            return True
        except Exception:
            return False

    def _on_selector_changed(self, _evt: Any = None) -> None:
        if self._loading:
            return
        rec = self._choice_map.get(self.sel_var.get())
        if rec is None:
            return
        if self._on_select_task is not None:
            self._on_select_task(dict(rec))
        else:
            self._populate_form(rec)

    def _trigger_refresh(self) -> None:
        if self._on_refresh is not None:
            self._on_refresh()

    def _open_in_explorer(self) -> None:
        if self._on_open_explorer is not None:
            self._on_open_explorer(dict(self._current_task) if self._current_task else None)

from workspace import (  # noqa: E402, F401
    AI_GENERATE_OPTION,
    CONNECTION_CATALOG,
    OTHER_SERVICE_OPTION,
    SERVICE_CATALOG,
    build_fallback_ai_template,
    compile_structured_brief,
    connection_display_options,
    default_connections_for_workspace,
    format_connection_entry,
    format_service_entry,
    generate_ai_template,
    is_remote_workspace_host,
    list_connections_for_workspace,
    list_services_for_context,
    load_custom_templates,
    normalize_connection_entries,
    normalize_os_family,
    normalize_service_entries,
    sanitize_template_dict,
    save_custom_template,
    service_display_options,
    supports_open_interpreter,
)
