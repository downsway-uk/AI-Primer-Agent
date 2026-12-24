"""Localhost & LAN LLM Server Auto-Detection, Primary LLM 1 Setup & Default Root Project Bootstrap.

Pure-stdlib helpers for AI Primer Agent's built-in first-run setup inside AI_Primer_Agent.exe:
  - Fast, AV/IDS-safe localhost + ARP-neighbor LAN LLM probing (zero /24 broadcast sweeps)
  - Custom OpenAI-compatible / Ollama / Cloud endpoint verification & model listing
  - Persisting verified LLM 1 into portable Data\\hub.db + Windows DPAPI vault
  - Initializing the deployed <AppRoot> folder itself as the default Project (auto-ignoring runtime dirs)
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import json
import re
import socket
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform == "win32"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

LOCAL_LLM_PORTS: tuple[tuple[int, str], ...] = (
    (11438, "LocalLLM"),
    (8080, "llama.cpp"),
    (11434, "Ollama"),
    (1234, "LM Studio"),
    (8000, "OpenAI-Compatible"),
)
LAN_LLM_PORTS: tuple[tuple[int, str], ...] = (
    (11434, "Ollama"),
    (8080, "llama.cpp"),
    (1234, "LM Studio"),
    (8000, "OpenAI-Compatible"),
)
APP_ROOT_RUNTIME_IGNORES: tuple[str, ...] = (
    "Software/",
    "Data/",
    "LocalLLM/",
    "Logs/",
    "History/",
    "Releases/",
    "Archive/",
    "*.exe",
    "*.gguf",
    "*.gguf.part",
    "*.dpapi",
    "*.db",
    "*.db-wal",
    "*.db-shm",
)

_IPV4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def _tcp_open(host: str, port: int, timeout: float = 0.45) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _http_get_json(url: str, *, headers: dict[str, str] | None = None, timeout: float = 1.5) -> dict | list | None:
    req = urllib.request.Request(url, headers=headers or {"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if int(getattr(resp, "status", 200)) >= 400:
                return None
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def _is_private_unicast_ipv4(ip_str: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return False
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return False
    return int(ip_str.rsplit(".", 1)[-1]) not in (0, 255)


def list_arp_lan_hosts(*, limit: int = 24) -> list[str]:
    """Read OS ARP cache for active private LAN IPv4 neighbors (zero network sweep traffic)."""
    try:
        res = subprocess.run(
            ["arp", "-a"], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=2.5, creationflags=_NO_WIN,
        )
        raw = res.stdout or ""
    except Exception:
        return []
    own_ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            own_ips.add(str(info[4][0]))
    except Exception:
        pass
    hosts: list[str] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        low = line.lower()
        if "interface:" in low or "static" in low:
            continue
        m = _IPV4_RE.search(line)
        if not m:
            continue
        ip_s = m.group(1)
        if ip_s in own_ips or ip_s in seen or not _is_private_unicast_ipv4(ip_s):
            continue
        seen.add(ip_s)
        hosts.append(ip_s)
        if len(hosts) >= max(1, int(limit)):
            break
    return hosts


def _probe_single_server(host: str, port: int, label_hint: str, *, tier: str, timeout: float = 0.55) -> dict | None:
    if not _tcp_open(host, port, timeout=timeout):
        return None
    origin = f"http://{host}:{port}"
    models: list[str] = []
    engine = label_hint
    http_t = max(1.2, timeout * 2.5)
    doc = _http_get_json(f"{origin}/v1/models", timeout=http_t)
    if isinstance(doc, dict) and isinstance(doc.get("data"), list):
        models = [str(m.get("id") or "").strip() for m in doc["data"] if isinstance(m, dict) and str(m.get("id") or "").strip()]
    if port == 11434 or not models:
        tdoc = _http_get_json(f"{origin}/api/tags", timeout=http_t)
        if isinstance(tdoc, dict) and isinstance(tdoc.get("models"), list):
            engine = "Ollama"
            for m in tdoc["models"]:
                if isinstance(m, dict):
                    om = str(m.get("name") or m.get("model") or "").strip()
                    if om and om not in models:
                        models.append(om)
    if not models and doc is None:
        hdoc = _http_get_json(f"{origin}/health", timeout=http_t)
        if not isinstance(hdoc, dict):
            return None
        engine = "llama.cpp"
    prefix = "Local" if tier == "Local" else f"LAN ({host})"
    return {
        "name": f"{prefix} {engine} (:{port})",
        "tier": tier,
        "provider": "openai",
        "host": host,
        "port": int(port),
        "base_url": f"{origin}/v1",
        "models": models,
        "engine": engine,
    }


def discover_llm_servers(
    *,
    timeout: float = 0.5,
    include_lan: bool = True,
    extra_hosts: list[str] | None = None,
    lan_hosts_override: list[str] | None = None,
    local_ports_override: tuple[tuple[int, str], ...] | None = None,
) -> list[dict]:
    """Auto-detect running LLM servers on localhost and active LAN ARP neighbors in parallel."""
    jobs: list[tuple[str, int, str, str]] = []
    for port, hint in (local_ports_override if local_ports_override is not None else LOCAL_LLM_PORTS):
        jobs.append(("127.0.0.1", port, hint, "Local"))
    lan_hosts: list[str] = []
    if include_lan:
        lan_hosts = list(lan_hosts_override) if lan_hosts_override is not None else list_arp_lan_hosts(limit=24)
    for eh in (extra_hosts or []):
        h = str(eh or "").strip()
        if h and h not in ("127.0.0.1", "localhost") and h not in lan_hosts:
            lan_hosts.append(h)
    for lh in lan_hosts:
        for port, hint in LAN_LLM_PORTS:
            jobs.append((lh, port, hint, "LAN"))

    found: list[dict] = []
    seen_urls: set[str] = set()
    max_workers = min(24, max(4, len(jobs)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = [ex.submit(_probe_single_server, h, p, hint, tier=t, timeout=timeout) for h, p, hint, t in jobs]
        for fut in concurrent.futures.as_completed(futs):
            try:
                rec = fut.result()
            except Exception:
                rec = None
            if rec and rec["base_url"] not in seen_urls:
                seen_urls.add(rec["base_url"])
                found.append(rec)
    _port_prio = {11438: 0, 8080: 1, 11434: 2, 1234: 3, 8000: 4}
    found.sort(key=lambda r: (0 if r["tier"] == "Local" else 1, _port_prio.get(int(r.get("port") or 0), 9), r["host"], int(r.get("port") or 0)))
    return found


def normalize_openai_base_url(raw_url: str) -> str:
    """Normalize a user-entered host/URL (e.g. '192.168.0.16:11434') into 'http://.../v1'."""
    s = (raw_url or "").strip().rstrip("/")
    if not s:
        return ""
    if not s.lower().startswith(("http://", "https://")):
        s = "http://" + s
    parsed = urllib.parse.urlparse(s)
    if not (parsed.path or "").rstrip("/"):
        return f"{s}/v1"
    return s


def probe_custom_llm_endpoint(
    base_url: str,
    *,
    provider: str = "openai",
    api_key: str = "",
    timeout: float = 4.0,
) -> dict:
    """Verify a user-entered localhost, LAN, or Cloud LLM endpoint and return available models."""
    prov = (provider or "openai").strip().lower()
    if prov == "gemini":
        if not (api_key or "").strip():
            return {"ok": False, "models": [], "base_url": "", "detail": "Google Gemini API key is required."}
        return {
            "ok": True,
            "models": ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.0-flash"],
            "base_url": "",
            "detail": "Gemini API key captured (stored encrypted in Windows DPAPI).",
        }
    norm = normalize_openai_base_url(base_url)
    if not norm:
        return {"ok": False, "models": [], "base_url": "", "detail": "Server URL is required."}
    headers = {"Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    models_url = norm if norm.endswith("/models") else f"{norm}/models"
    doc = _http_get_json(models_url, headers=headers, timeout=timeout)
    if isinstance(doc, dict) and isinstance(doc.get("data"), list):
        models = [str(m.get("id") or "").strip() for m in doc["data"] if isinstance(m, dict) and str(m.get("id") or "").strip()]
        return {"ok": True, "models": models, "base_url": norm, "detail": f"Connected ({len(models)} model(s) found)."}
    parsed = urllib.parse.urlparse(norm)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    tdoc = _http_get_json(f"{origin}/api/tags", headers=headers, timeout=timeout)
    if isinstance(tdoc, dict) and isinstance(tdoc.get("models"), list):
        models = [str(m.get("name") or m.get("model") or "").strip() for m in tdoc["models"] if isinstance(m, dict) and str(m.get("name") or m.get("model") or "").strip()]
        return {"ok": True, "models": models, "base_url": norm, "detail": f"Connected to Ollama ({len(models)} model(s) found)."}
    hdoc = _http_get_json(f"{origin}/health", timeout=timeout)
    if isinstance(hdoc, dict):
        return {"ok": True, "models": [], "base_url": norm, "detail": "Server reachable (choose or load a model)."}
    return {"ok": False, "models": [], "base_url": norm, "detail": f"Could not reach LLM endpoint at {norm}."}


def configure_primary_llm_slot(
    target_dir: str | Path,
    slot_cfg: dict[str, Any],
    *,
    api_key: str = "",
) -> dict[str, Any]:
    """Persist verified LLM 1 into <target_dir>\\Data\\hub.db and encrypt any API key in Data\\vault.dpapi."""
    import hub_db as hdb
    import hub_vault as vault

    root = Path(target_dir).resolve()
    data_dir = root / "Data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "hub.db"
    vault_path = data_dir / "vault.dpapi"
    hdb.init_db(db_path=db_path)

    prov = str(slot_cfg.get("provider") or "openai").strip().lower()
    tier = str(slot_cfg.get("tier") or "Local").strip() or "Local"
    base_url = str(slot_cfg.get("base_url") or "").strip()
    model = str(slot_cfg.get("model") or "").strip()
    name = str(slot_cfg.get("name") or f"{tier} LLM 1").strip()
    ctx = int(slot_cfg.get("context_window") or (1000000 if tier == "Cloud" else 65536))
    rec = hdb.save_llm_slot(
        slot=1,
        name=name,
        tier=tier,
        provider=prov,
        base_url=base_url,
        model=model,
        context_window=ctx,
        enabled=True,
        db_path=db_path,
    )
    # First-Run Setup configures LLM 1 only; ensure unconfigured LLM 2 / LLM 3 placeholders are not listed on first run
    hdb.delete_llm_slots_above(1, db_path=db_path)
    if (api_key or "").strip():
        vault.save_api_key("llm_slot_1", api_key.strip(), vault_path=vault_path)
        vault.save_api_key(prov, api_key.strip(), vault_path=vault_path)
    return rec


def initialize_default_root_project(
    target_dir: str | Path,
    *,
    llm_slots: list[dict[str, Any]] | None = None,
    project_type: str = "IT Services",
    project_dir: str | Path | None = None,
    subcategories: list[str] | tuple[str, ...] | None = None,
    custom_project_types: list[str] | tuple[str, ...] | None = None,
    detected_tools: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Initialize the chosen Target Project Folder (defaulting to <target_dir>) with Project Type & Focus Areas."""
    import hub_db as hdb
    import hub_projects as proj
    import hub_skills as hsk

    root = Path(target_dir).resolve()
    proj_root = Path(project_dir).resolve() if (project_dir and str(project_dir).strip()) else root
    proj_root.mkdir(parents=True, exist_ok=True)
    raw_pt_in = str(project_type or "IT Services").strip() or "IT Services"
    is_all_services = (raw_pt_in.lower() == "all services")
    if is_all_services:
        hi_ptype = "IT Services"
        extra_pts = [p for p in proj.HIGH_LEVEL_PROJECT_TYPES if p != hi_ptype]
        norm_subs = [
            s for p in proj.HIGH_LEVEL_PROJECT_TYPES
            for s in list((proj.PROJECT_TAXONOMY.get(p) or {}).keys())[:1]
        ]
    else:
        hi_ptype, norm_subs = proj.normalize_project_type_and_subcategories(raw_pt_in, subcategories)
        extra_pts = []
    data_dir = root / "Data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "hub.db"
    hdb.init_db(db_path=db_path)

    for ct in (custom_project_types or ()):
        clean_ct = str(ct or "").strip()
        if clean_ct and clean_ct not in proj.HIGH_LEVEL_PROJECT_TYPES and clean_ct.lower() != "all services":
            try:
                hdb.add_custom_project_type(clean_ct, db_path=db_path)
            except Exception:
                pass
    if hi_ptype not in proj.HIGH_LEVEL_PROJECT_TYPES:
        try:
            hdb.add_custom_project_type(hi_ptype, db_path=db_path)
        except Exception:
            pass

    slots = list(llm_slots) if llm_slots is not None else hdb.load_llm_slots(db_path=db_path, seed_defaults=False)
    pname = proj_root.name.strip() or "AI Primer Agent"
    extra_ign = list(APP_ROOT_RUNTIME_IGNORES) if proj_root == root else []
    info = proj.create_project(
        str(proj_root),
        hi_ptype,
        project_name=pname,
        description=f"Initial {'All Services (IT Services, Software Application, WordPress & Websites)' if is_all_services else hi_ptype} project ({proj_root}).",
        llm_slots=slots,
        extra_ignores=extra_ign,
        extra_platforms=extra_pts,
    )
    try:
        hsk.supplement_project_connectors(proj_root, [hi_ptype] + extra_pts, [], portable_root=root, enable_mcps=False)
    except Exception:
        pass
    try:
        hdb.sync_project_from_disk(str(proj_root), db_path=db_path)
        if norm_subs:
            hdb.set_project_properties(str(proj_root), subcategories=norm_subs, db_path=db_path)
        if detected_tools:
            clean_dt = {str(k): v for k, v in detected_tools.items() if str(k).strip() and v}
            if clean_dt:
                hdb.set_kv("detected_tools_json", json.dumps(clean_dt, indent=2), db_path=db_path)
    except Exception:
        pass
    state_p = data_dir / "state.json"
    st_doc: dict[str, Any] = {}
    if state_p.is_file():
        try:
            st_doc = json.loads(state_p.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            st_doc = {}
    st_doc["last_project_dir"] = str(proj_root)
    st_doc["last_topic"] = hi_ptype
    recents = [str(x) for x in (st_doc.get("recent_projects") or []) if str(x).strip()]
    recents = [str(proj_root)] + [r for r in recents if r.lower() != str(proj_root).lower()]
    st_doc["recent_projects"] = recents[:10]
    state_p.write_text(json.dumps(st_doc, indent=2), encoding="utf-8")
    return info
