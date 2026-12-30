"""Cross-platform backend adapter for SysAdmin Hub (Windows implementation active;
designed for drop-in macOS/Linux transport adapters without changing sysadmin_hub.py)."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

IS_WINDOWS = platform.system() == "Windows"
try:
    import hub_paths as _sb_hp
except Exception:
    _sb_hp = None
if getattr(sys, "frozen", False):
    _install_root = Path(sys.executable).resolve().parent
    IDE_ROOT = _sb_hp.get_app_root() if _sb_hp is not None else _install_root
    SYSADMIN_DIR = (IDE_ROOT / "SysAdmin") if (IDE_ROOT / "SysAdmin").is_dir() else (_install_root / "SysAdmin")
    _meipass = Path(getattr(sys, "_MEIPASS", _install_root))
    BIN_DIR = (SYSADMIN_DIR / "bin") if (SYSADMIN_DIR / "bin" / "sysadmin-run.ps1").is_file() else (_meipass / "SysAdmin" / "bin")
else:
    SYSADMIN_DIR = Path(__file__).resolve().parent.parent
    IDE_ROOT = _sb_hp.get_app_root() if _sb_hp is not None else SYSADMIN_DIR.parent
    BIN_DIR = SYSADMIN_DIR / "bin"
MAX_SLOTS = 3

PROTOCOLS_BY_OS = {
    "Windows": [
        ("WinRM (Default)", "winrm"),
        ("OpenSSH (Native DPAPI)", "ssh-dpapi"),
    ],
    "Linux": [
        ("OpenSSH (Default - Native DPAPI)", "ssh-dpapi"),
    ],
    "macOS": [
        ("OpenSSH (Default - Native DPAPI)", "ssh-dpapi"),
    ],
}

_LOCAL_URL_RE = re.compile(
    r"^https?://(127\.0\.0\.1|localhost|10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)",
    re.I,
)
_IP_RE = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$|:")
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _temp_root() -> Path:
    if IS_WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Temp"
    else:
        base = Path.home() / ".cache"
    return base


def sessions_file() -> Path:
    return _temp_root() / "SysAdmin_Sessions" / "active_targets.json"


def _cred_file(kind: str, host: str, port: int, user: str) -> Path:
    key = f"{host.strip().lower()}|{port}|{user.strip().lower()}".encode("utf-8")
    h = hashlib.sha256(key).hexdigest()[:16]
    folder = "SysAdmin_WinRM" if kind == "winrm" else "SysAdmin_SSH"
    prefix = "winrm_session" if kind == "winrm" else "ssh_session"
    return _temp_root() / folder / f"{prefix}_{h}.xml"


def sanitize_alias(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", (raw or "").strip().lower()).strip(".-_")
    return cleaned


def generate_alias(
    hostname: str,
    os_type: str,
    host_ip: str,
    existing: set[str],
    distro_id: str = "",
) -> str:
    """Create a clean target name preserving the full host name without 10-char truncation."""
    base = ""
    raw_host = (hostname or "").strip()
    short = "" if (not raw_host or _IP_RE.search(raw_host)) else raw_host.split(".")[0]
    if short and short.lower() not in ("localhost", "unknown") and not short.isdigit():
        base = sanitize_alias(short)

    if not base:
        prefix_map = {"Windows": "win", "macOS": "mac", "Linux": "lin"}
        distro_map = {"debian": "deb", "manjaro": "manj", "ubuntu": "ubu", "arch": "arch"}
        prefix = distro_map.get(distro_id.lower(), prefix_map.get(os_type, "host"))
        octets = re.findall(r"\d+", host_ip or "")
        suffix = octets[-1] if octets else "1"
        base = f"{prefix}{suffix}"

    cand = base or "target"
    idx = 2
    while cand in existing:
        cand = f"{base}-{idx}"
        idx += 1
    return cand


LLM_PRESETS = [
    ("Portable llama-server (Local :8088)", "openai", "http://127.0.0.1:8088/v1"),
    ("Jan LLM Server (Local)", "openai", "http://127.0.0.1:1337/v1"),
    ("AnythingLLM Desktop (Local)", "openai", "http://127.0.0.1:3001/api/v1/openai"),
    ("Open WebUI (Local)", "openai", "http://127.0.0.1:8080/api"),
    ("DELL-Xeon Ollama (LAN)", "openai", "http://192.168.0.16:11434/v1"),
    ("Custom OpenAI-Compatible", "openai", ""),
    ("Google Gemini API (Cloud)", "gemini", ""),
]


def cline_home_dir(override: Path | None = None) -> Path:
    """Return the isolated portable Cline config root for the active workspace (<WORK_ROOT>\\Software\\Cline or Data\\cline_data)."""
    if override is not None:
        return override
    if _sb_hp is not None:
        return _sb_hp.get_portable_cline_home(_sb_hp.get_app_root())
    sw = IDE_ROOT / "Software" / "Cline"
    if sw.exists():
        return sw
    leg = IDE_ROOT / "Cline"
    return leg if leg.exists() else sw


def cline_data_dir(override: Path | None = None) -> Path:
    """Return the isolated portable Cline data dir for the active workspace — 100% independent of ~/.cline."""
    if override is not None:
        return override
    if _sb_hp is not None:
        return _sb_hp.get_portable_cline_data_dir(_sb_hp.get_app_root())
    return cline_home_dir() / "data"


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, data: dict, make_backup: bool = True, restrict_acl: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if make_backup and path.is_file():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    elif not make_backup:
        bak = path.with_suffix(path.suffix + ".bak")
        if bak.is_file():
            try:
                bak.unlink()
            except OSError:
                pass
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if restrict_acl and IS_WINDOWS:
        user = os.environ.get("USERNAME") or ""
        domain = os.environ.get("USERDOMAIN") or ""
        principal = f"{domain}\\{user}" if (domain and user) else user
        if principal:
            try:
                subprocess.run(
                    ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:(F)"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, creationflags=_NO_WIN,
                )
            except Exception:
                pass


def get_active_llm(data_dir: Path | None = None) -> dict:
    """Inspect ~/.cline/data/globalState.json (non-secret provider/model fields only)."""
    gs = _read_json(cline_data_dir(data_dir) / "globalState.json")
    info = {"provider": "unknown", "model": "unknown", "base_url": "", "is_local": False}
    if not gs:
        return info
    prov = gs.get("actModeApiProvider") or gs.get("apiProvider") or "unknown"
    base_url = str(gs.get("openAiBaseUrl") or "")
    if prov == "openai":
        model = gs.get("actModeOpenAiModelId") or gs.get("openAiModelId") or "unknown"
        is_local = bool(_LOCAL_URL_RE.match(base_url))
    elif prov in ("ollama", "lmstudio"):
        model = gs.get("actModeOllamaModelId") or gs.get("ollamaModelId") or "local"
        is_local = True
    else:
        model = gs.get("actModeApiModelId") or gs.get("apiModelId") or "unknown"
        is_local = False
    info.update({"provider": prov, "model": model, "base_url": base_url, "is_local": is_local})
    return info


def get_saved_llm_profiles(data_dir: Path | None = None) -> dict:
    """Return non-secret saved URLs, models, and token limits from Cline v4 JSON."""
    d = cline_data_dir(data_dir)
    prov = _read_json(d / "settings" / "providers.json").get("providers") or {}
    gs = _read_json(d / "globalState.json")
    sec = _read_json(d / "secrets.json")
    oai = (prov.get("openai-compatible") or {}).get("settings") or {}
    gem = (prov.get("gemini") or {}).get("settings") or {}
    mi = gs.get("actModeOpenAiModelInfo") or gs.get("openAiModelInfo") or {}
    return {
        "openai_url": oai.get("baseUrl") or gs.get("openAiBaseUrl") or "http://127.0.0.1:1337/v1",
        "openai_model": oai.get("model") or gs.get("actModeOpenAiModelId") or "",
        "gemini_model": gem.get("model") or gs.get("actModeApiModelId") or "gemini-2.5-pro",
        "has_openai_key": bool(sec.get("openAiApiKey") or oai.get("apiKey")),
        "has_gemini_key": bool(sec.get("geminiApiKey") or gem.get("apiKey")),
        "context_window": int(mi.get("contextWindow") or 32768),
        "max_tokens": int(mi.get("maxTokens") or 16384),
    }


def fetch_openai_models(base_url: str, api_key: str = "", timeout: float = 4.0) -> list[str]:
    """Query <base_url>/models on Jan / Ollama / OpenAI-compatible servers."""
    url = base_url.strip().rstrip("/") + "/models"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if api_key and api_key.lower() != "none":
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as ex:
        if IS_WINDOWS and ("10054" in str(ex) or isinstance(ex, ConnectionResetError) or "ssl" in str(ex).lower()):
            sys_curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
            curl_bin = str(sys_curl) if sys_curl.is_file() else (shutil.which("curl.exe") or "")
            if not curl_bin:
                raise
            cargs = [curl_bin, "-sS", "--fail", "--max-time", str(max(4, int(timeout))), "-H", "Accept: application/json"]
            if url.lower().startswith("https://"):
                cargs.append("--ssl-no-revoke")
            cfg_p = None
            try:
                if api_key and api_key.lower() != "none":
                    import tempfile
                    fd, tp = tempfile.mkstemp(prefix="sysadmin_ch_", suffix=".cfg")
                    os.close(fd)
                    cfg_p = Path(tp)
                    esc = str(api_key).replace("\\", "\\\\").replace('"', '\\"')
                    cfg_p.write_text(f'header = "Authorization: Bearer {esc}"\n', encoding="utf-8")
                    cargs.extend(["-K", str(cfg_p)])
                cargs.append(url)
                res = subprocess.run(cargs, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                     timeout=max(6, int(timeout) + 4), creationflags=_NO_WIN)
                if res.returncode != 0:
                    raise RuntimeError(res.stderr.strip() or f"curl failed (exit {res.returncode})")
                payload = json.loads(res.stdout)
            finally:
                if cfg_p is not None:
                    try:
                        cfg_p.unlink(missing_ok=True)
                    except OSError:
                        pass
        else:
            raise
    items = payload.get("data") if isinstance(payload, dict) else payload
    return sorted({str(x["id"]) for x in (items or []) if isinstance(x, dict) and x.get("id")})


def set_active_llm(
    provider: str,
    model: str,
    base_url: str = "",
    api_key: str = "",
    context_window: int = 32768,
    max_tokens: int = 16384,
    data_dir: Path | None = None,
) -> dict:
    """Update Cline v4 providers.json, secrets.json, and globalState.json natively."""
    model, base_url = model.strip(), base_url.strip()
    if not model:
        raise ValueError("Model ID is required.")
    is_gemini = provider == "gemini"
    if not is_gemini and not base_url:
        raise ValueError("Base URL is required for OpenAI-compatible servers.")

    d = cline_data_dir(data_dir)
    prov_path, sec_path, gs_path = d / "settings" / "providers.json", d / "secrets.json", d / "globalState.json"
    prov_doc, sec_doc, gs_doc = _read_json(prov_path), _read_json(sec_path), _read_json(gs_path)

    key_name = "geminiApiKey" if is_gemini else "openAiApiKey"
    eff_key = api_key.strip() or str(sec_doc.get(key_name) or "") or ("" if is_gemini else "local-key")
    if is_gemini and not eff_key:
        raise ValueError("Gemini API key is required (none saved yet).")

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    provs = prov_doc.get("providers") if isinstance(prov_doc.get("providers"), dict) else {}
    provs.pop("openai", None)
    prov_doc["version"] = 1
    if is_gemini:
        native_model = re.sub(r"^models/", "", model)
        prov_doc["lastUsedProvider"] = "gemini"
        provs["gemini"] = {"settings": {"provider": "gemini", "model": native_model, "apiKey": eff_key},
                           "updatedAt": now_iso, "tokenSource": "manual"}
        gs_doc.update({
            "apiProvider": "gemini", "planModeApiProvider": "gemini", "actModeApiProvider": "gemini",
            "apiModelId": native_model, "planModeApiModelId": native_model, "actModeApiModelId": native_model,
        })
    else:
        mi = {"maxTokens": int(max_tokens), "contextWindow": int(context_window),
              "supportsImages": False, "inputPrice": 0, "outputPrice": 0}
        prov_doc["lastUsedProvider"] = "openai-compatible"
        provs["openai-compatible"] = {
            "settings": {"provider": "openai-compatible", "baseUrl": base_url, "model": model, "apiKey": eff_key},
            "updatedAt": now_iso, "tokenSource": "manual",
        }
        gs_doc.update({
            "apiProvider": "openai", "planModeApiProvider": "openai", "actModeApiProvider": "openai",
            "openAiBaseUrl": base_url, "openAiModelId": model,
            "planModeOpenAiModelId": model, "actModeOpenAiModelId": model,
            "planModeApiModelId": model, "actModeApiModelId": model,
            "openAiModelInfo": mi, "planModeOpenAiModelInfo": mi, "actModeOpenAiModelInfo": mi,
        })

    prov_doc["providers"] = provs
    sec_doc[key_name] = eff_key
    _write_json(prov_path, prov_doc, make_backup=False, restrict_acl=True)
    _write_json(sec_path, sec_doc, make_backup=False, restrict_acl=True)
    _write_json(gs_path, gs_doc)
    return get_active_llm(data_dir)


_WEB_MCP_SEARCH = ("web-search", "duckduckgo", "searxng")
_WEB_MCP_ALL = ("web-search", "docs-hub", "duckduckgo", "searxng", "integrated-browser", "chrome-devtools")


def _mcp_paths(data_dir: Path | None = None) -> list[Path]:
    return [cline_data_dir(data_dir) / "settings" / "cline_mcp_settings.json"]


def get_web_search_enabled(data_dir: Path | None = None) -> bool:
    """Return True if any web-search MCP (web-search/duckduckgo/searxng) is enabled."""
    doc = _read_json(_mcp_paths(data_dir)[0])
    servers = doc.get("mcpServers") or {}
    return any(k in servers and not servers[k].get("disabled", False) for k in _WEB_MCP_SEARCH)


def set_web_search_enabled(enabled: bool, data_dir: Path | None = None) -> bool:
    """Toggle Cline MCP web/internet search & authoritative docs-hub ON or OFF cleanly for security."""
    for path in _mcp_paths(data_dir):
        doc = _read_json(path)
        servers = doc.get("mcpServers")
        if not isinstance(servers, dict):
            continue
        if not enabled:
            for k in _WEB_MCP_ALL:
                if k in servers and isinstance(servers[k], dict):
                    servers[k]["disabled"] = True
        else:
            if "web-search" in servers:
                servers["web-search"]["disabled"] = False
                # Keep bot-blocked duckduckgo disabled when unified web-search MCP is present
                if "duckduckgo" in servers and isinstance(servers["duckduckgo"], dict):
                    servers["duckduckgo"]["disabled"] = True
            elif "searxng" in servers:
                servers["searxng"]["disabled"] = False
            elif "duckduckgo" in servers:
                servers["duckduckgo"]["disabled"] = False
            if "docs-hub" in servers and isinstance(servers["docs-hub"], dict):
                servers["docs-hub"]["disabled"] = False
        _write_json(path, doc)
    return get_web_search_enabled(data_dir)


def list_recent_sessions(limit: int = 12) -> list[dict]:
    """List recent Cline conversations from the isolated portable ClineData store."""
    cline_bin = find_cline_cli()
    if not cline_bin:
        return []
    chome = cline_home_dir()
    cdata = cline_data_dir()
    env = os.environ.copy()
    env["CLINE_DIR"] = str(chome)
    res = subprocess.run(
        [cline_bin, "--config", str(chome), "--data-dir", str(cdata), "history", "--json", "--limit", str(limit)],
        env=env, text=True, encoding="utf-8", errors="replace", capture_output=True, creationflags=_NO_WIN,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        raw = json.loads(res.stdout)
        items = raw if isinstance(raw, list) else (raw.get("sessions") or raw.get("tasks") or [])
        out = []
        for s in items:
            if not isinstance(s, dict):
                continue
            sid = s.get("id") or s.get("sessionId") or s.get("taskId") or ""
            if sid:
                title = str(s.get("title") or s.get("prompt") or s.get("task") or sid).replace("\n", " ")[:70]
                out.append({"id": sid, "title": title, "model": str(s.get("model") or s.get("modelId") or "")})
        return out
    except Exception:
        return []


def open_native_agent_tui(agent: str = "Cline", conv_id: str | None = None) -> None:
    """Open the selected AI agent's native TUI in a terminal window (no VSCodium needed)."""
    bin_path = find_agent_cli(agent)
    if not bin_path:
        raise RuntimeError(f"{agent} CLI not found. Install it on the Software tab.")
    if agent == "Cline":
        args = [bin_path, "--tui", "-c", str(SYSADMIN_DIR)]
        if conv_id:
            args.extend(["--id", conv_id])
    else:
        args = [bin_path]
    if IS_WINDOWS:
        wt = shutil.which("wt")
        if wt:
            subprocess.Popen([wt, "-d", str(SYSADMIN_DIR), "cmd", "/k"] + args)
        else:
            subprocess.Popen(["cmd.exe", "/k"] + args, cwd=str(SYSADMIN_DIR),
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    else:
        subprocess.Popen(args, cwd=str(SYSADMIN_DIR))


def open_native_cline_tui(conv_id: str | None = None) -> None:
    open_native_agent_tui("Cline", conv_id)


def open_vscodium() -> None:
    """Optional fallback: open SysAdmin workspace in VSCodium."""
    bat = IDE_ROOT / "launch_codium.bat"
    if IS_WINDOWS and bat.is_file():
        subprocess.Popen(["cmd.exe", "/c", str(bat), str(SYSADMIN_DIR)], creationflags=_NO_WIN)
        return
    cod = shutil.which("codium")
    if cod:
        subprocess.Popen([cod, str(SYSADMIN_DIR)])
        return
    raise RuntimeError("VSCodium not found. Install it in the Setup tab if desired.")


AGENTS = ("Cline", "OpenCode", "Aider")


def find_agent_cli(agent: str = "Cline") -> str | None:
    cmd_map = {"Cline": "cline", "OpenCode": "opencode", "Aider": "aider"}
    cmd = cmd_map.get(agent, "cline")
    if agent == "Cline":
        # Strictly use the bundled portable Cline inside <IDE_ROOT>\Software\Cline (or legacy <IDE_ROOT>\Cline)
        ch = cline_home_dir()
        for rel in ("cline.cmd", r"node_modules\.bin\cline.cmd", "node_modules/.bin/cline"):
            cand = ch / rel
            if cand.is_file():
                return str(cand)
        return None
    found = shutil.which(cmd)
    if found:
        return found
    if IS_WINDOWS:
        cand = Path(os.environ.get("APPDATA", "")) / "npm" / f"{cmd}.cmd"
        if cand.is_file():
            return str(cand)
    else:
        for p in (Path.home() / f".npm-global/bin/{cmd}", Path(f"/usr/local/bin/{cmd}")):
            if p.is_file():
                return str(p)
    return None


def find_cline_cli() -> str | None:
    return find_agent_cli("Cline")


def load_targets() -> list[dict]:
    sf = sessions_file()
    if not sf.is_file():
        return []
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_targets(targets: list[dict]) -> None:
    sf = sessions_file()
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(targets, indent=2), encoding="utf-8")


def _test_tcp(host: str, port: int, timeout: float = 5.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _save_dpapi_cred(kind: str, host: str, port: int, user: str, password: str, ttl_min: int = 240) -> Path:
    """Encrypt credential with per-user Windows DPAPI via stdin (password never in CLI args)."""
    cred_path = _cred_file(kind, host, port, user)
    cred_path.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        "$ErrorActionPreference='Stop';"
        "$pw=[Console]::In.ReadLine();"
        "$sec=ConvertTo-SecureString $pw -AsPlainText -Force;"
        "$c=New-Object PSCredential($env:S_USER,$sec);"
        "$o=[PSCustomObject]@{Host=$env:S_HOST;Port=[int]$env:S_PORT;User=$env:S_USER;"
        "CreatedUtc=[DateTime]::UtcNow;ExpiresUtc=[DateTime]::UtcNow.AddMinutes([int]$env:S_TTL);Credential=$c};"
        "$o | Export-Clixml -Path $env:S_FILE -Force"
    )
    env = os.environ.copy()
    env.update({"S_USER": user, "S_HOST": host, "S_PORT": str(port), "S_TTL": str(ttl_min), "S_FILE": str(cred_path)})
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
        input=password + "\n",
        text=True,
        capture_output=True,
        env=env,
        creationflags=_NO_WIN,
    )
    if res.returncode != 0:
        raise RuntimeError(f"DPAPI save failed: {res.stderr.strip() or res.stdout.strip()}")
    return cred_path


def _run_probe(alias: str, command: str, shell: str = "default") -> tuple[int, str, str]:
    run_ps1 = str(BIN_DIR / "sysadmin-run.ps1")
    env = os.environ.copy()
    env.pop("SYSADMIN_GUI_APPROVAL", None)
    args = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", run_ps1,
        "-Target", alias, "-Shell", shell, "-Command", command,
    ]
    res = subprocess.run(args, text=True, capture_output=True, env=env, creationflags=_NO_WIN)
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def _parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_]+)=(.*)$", line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def connect_target(cfg: dict, log: Callable[[str], None]) -> dict:
    """Validate, authenticate, verify, and register one target slot (1..3)."""
    slot = int(cfg["slot"])
    os_type, protocol = cfg["os"], cfg["protocol"]
    host, port = cfg["host"].strip(), int(cfg["port"])
    user, password = cfg.get("user", "").strip(), cfg.get("password", "")
    use_ssl = bool(cfg.get("use_ssl", False))
    skip_cert = bool(cfg.get("skip_cert_check", False))
    use_sso = bool(cfg.get("use_current_user", False)) and protocol == "winrm"
    require_admin = bool(cfg.get("require_admin", True)) and os_type == "Windows"
    keep_awake = int(cfg.get("keep_awake", 0))
    custom_alias = sanitize_alias(cfg.get("alias", ""))

    if not host:
        raise ValueError("Host / IP address is required.")
    if not (1 <= port <= 65535):
        raise ValueError("Port must be between 1 and 65535.")
    if not use_sso and not user:
        raise ValueError("Username is required (or enable Current User SSO for WinRM).")

    log(f"[1/4] Checking TCP {host}:{port} ({os_type} via {protocol})...")
    if not _test_tcp(host, port):
        raise RuntimeError(f"TCP port {port} is unreachable on {host}. Verify remote service & firewall.")
    log(f"[PASS] TCP {host}:{port} reachable.")

    cred_path: Path | None = None
    log("[2/4] Preparing credentials (DPAPI / SSO)...")
    if not use_sso:
        if not password:
            existing_cred = _cred_file(protocol, host, port, user)
            if not existing_cred.is_file():
                raise ValueError("Password is required for this connection.")
            cred_path = existing_cred
            log("[PASS] Reusing active per-user DPAPI credential.")
        else:
            cred_path = _save_dpapi_cred(protocol, host, port, user, password)
            log("[PASS] Stored temporary per-user DPAPI credential (zero secrets in SysAdmin).")
    else:
        log("[PASS] Using Current User Kerberos SSO.")

    targets = [t for t in load_targets() if t.get("slot") != slot]
    existing_aliases = {t["alias"] for t in targets}
    temp_alias = custom_alias or f"tmp{slot}"
    entry = {
        "slot": slot, "alias": temp_alias, "os": os_type, "protocol": protocol,
        "host": host, "port": port, "user": user or "(SSO)", "use_ssl": use_ssl,
        "skip_cert_check": skip_cert, "use_current_user": use_sso,
        "admin": "unknown", "detected_os": os_type, "hostname": host,
        "connected_utc": datetime.now(timezone.utc).isoformat(),
    }
    save_targets(targets + [entry])

    log("[3/4] Verifying remote execution, OS identity, & privileges...")
    try:
        if os_type == "Windows":
            probe = (
                "$o=Get-CimInstance Win32_OperatingSystem;"
                "$id=[Security.Principal.WindowsIdentity]::GetCurrent();"
                "$adm=(New-Object Security.Principal.WindowsPrincipal($id)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator);"
                "Write-Output ('HOST='+$env:COMPUTERNAME);Write-Output ('OS='+$o.Caption);Write-Output ('ADMIN='+$adm)"
            )
            rc, out, err = _run_probe(temp_alias, probe, "powershell")
        elif os_type == "macOS":
            probe = "echo HOST=$(hostname); echo OS=macOS_$(sw_vers -productVersion); echo ADMIN=$(id -Gn | grep -qw admin && echo True || echo False)"
            rc, out, err = _run_probe(temp_alias, probe)
        else:
            probe = "echo HOST=$(uname -n); if [ -r /etc/os-release ]; then grep '^PRETTY_NAME=' /etc/os-release | head -n 1; grep '^ID=' /etc/os-release | head -n 1; fi; echo ADMIN=$(id -Gn | grep -Eqw 'sudo|wheel|root' && echo True || echo False)"
            rc, out, err = _run_probe(temp_alias, probe)

        if rc != 0:
            raise RuntimeError(f"Remote probe failed (exit {rc}): {err or out}")
        kv = _parse_kv(out)
        r_host = kv.get("HOST") or host
        r_os = kv.get("PRETTY_NAME") or kv.get("OS") or os_type
        r_admin = kv.get("ADMIN", "False")
        if require_admin and r_admin != "True":
            raise RuntimeError(f"Administrator privileges required on {r_host}, but session is not elevated.")

        final_alias = custom_alias or generate_alias(r_host, os_type, host, existing_aliases, kv.get("ID", ""))
        if final_alias in existing_aliases:
            final_alias = generate_alias(final_alias, os_type, host, existing_aliases)
        entry.update({"alias": final_alias, "hostname": r_host, "detected_os": r_os, "admin": r_admin})
        save_targets(targets + [entry])
        log(f"[PASS] Verified '{final_alias}': {r_host} | {r_os} | Admin={r_admin}")

        if keep_awake > 0:
            log(f"[4/4] Starting keep-awake ({keep_awake}s)...")
            if os_type == "macOS":
                _run_probe(final_alias, f"pgrep -f caffeinate >/dev/null || nohup caffeinate -dims -t {keep_awake} </dev/null >/dev/null 2>&1 &")
            elif os_type == "Linux":
                _run_probe(final_alias, f"command -v systemd-inhibit >/dev/null && (nohup systemd-inhibit --no-ask-password --what=idle:sleep --who=SysAdmin --why=SysAdmin --mode=block sleep {keep_awake} </dev/null >/dev/null 2>&1 &)")
        else:
            log("[4/4] Ready (keep-awake disabled).")
        return entry
    except Exception:
        save_targets(targets)
        if cred_path and cred_path.is_file() and password:
            cred_path.unlink(missing_ok=True)
        raise


def disconnect_slot(slot: int) -> None:
    targets = load_targets()
    kept = []
    for t in targets:
        if t.get("slot") == slot:
            if t.get("protocol") in ("winrm", "ssh-dpapi") and not t.get("use_current_user"):
                _cred_file(t["protocol"], t["host"], int(t["port"]), t["user"]).unlink(missing_ok=True)
        else:
            kept.append(t)
    save_targets(kept)


def disconnect_all() -> int:
    removed = 0
    for folder, pat in (("SysAdmin_SSH", "ssh_session_*.xml"), ("SysAdmin_WinRM", "winrm_session_*.xml")):
        d = _temp_root() / folder
        if d.is_dir():
            for f in d.glob(pat):
                f.unlink(missing_ok=True)
                removed += 1
    sf = sessions_file()
    if sf.is_file():
        sf.unlink(missing_ok=True)
    return removed


def build_handoff_prompt(targets: list[dict] | None = None) -> str:
    targets = load_targets() if targets is None else targets
    if not targets:
        return "No active SysAdmin targets connected."
    run_ps1 = str(BIN_DIR / "sysadmin-run.ps1")
    lines = ["Active SysAdmin targets (use short aliases via sysadmin-run.ps1; zero passwords in CLI):"]
    for t in sorted(targets, key=lambda x: x.get("slot", 0)):
        lines.append(f"  - {t['alias']} ({t['os']} / {t['protocol']} | {t['hostname']} | {t['detected_os']} | Admin={t['admin']})")
    lines.append(f"Git Bash: powershell.exe -NoProfile -ExecutionPolicy Bypass -File '{run_ps1}' -Target <alias> -Command '<cmd>'")
    lines.append(f"PowerShell: & '{run_ps1}' -Target <alias> [-Shell powershell|cmd] -Command '<cmd>'")
    return "\n".join(lines)


if __name__ == "__main__":
    if "--disconnect-all" in sys.argv:
        n = disconnect_all()
        print(f"Purged {n} temporary credential file(s) and cleared active SysAdmin targets.")

