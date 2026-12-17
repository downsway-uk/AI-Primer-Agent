"""Portable Cline Debugging Tools installer & MCP configurator."""

from __future__ import annotations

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

import hub_paths as _hp

SYSADMIN_BIN = _hp.get_sysadmin_bin_dir()
if str(SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(SYSADMIN_BIN))

import sysadmin_installer as si  # noqa: E402
import hub_portable_llm as pllm  # noqa: E402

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
