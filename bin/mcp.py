"""Unified MCP JSON-RPC 2.0 stdio server, schema normalizer, and CLI dispatcher.

Replaces duplicated stdin/stdout JSON-RPC loops across MCP server modules and
absorbs ``hub_mcp_schema_proxy`` (Ollama/OpenAI strict JSON Schema normalizer).
"""

from __future__ import annotations

import contextlib
import json
import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, TextIO

logger = logging.getLogger(__name__)

MCPMode = Literal["docs", "web", "remote", "oi", "self-repair"]
ToolListFn = Callable[[], list[dict[str, Any]]]
ToolDispatchFn = Callable[[str, dict[str, Any]], dict[str, Any]]

PROTOCOL_VERSION = "2024-11-05"


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    """Declarative configuration for a stdio JSON-RPC 2.0 MCP server."""

    server_name: str
    version: str = "1.0.0"
    strict_methods: bool = True


def normalize_json_schema(schema: Any) -> Any:
    """Recursively ensure every object JSON Schema contains a dict ``properties``."""
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = dict(schema)
    stype = out.get("type")
    is_obj = (stype == "object") or (isinstance(stype, list) and "object" in stype)
    if "properties" in out:
        props = out["properties"]
        out["properties"] = (
            {k: normalize_json_schema(v) for k, v in props.items()}
            if isinstance(props, dict)
            else {}
        )
    elif is_obj:
        out["properties"] = {}
    items = out.get("items")
    if isinstance(items, dict):
        out["items"] = normalize_json_schema(items)
    elif isinstance(items, list):
        out["items"] = [normalize_json_schema(x) for x in items]
    for kw in ("anyOf", "oneOf", "allOf"):
        if isinstance(out.get(kw), list):
            out[kw] = [normalize_json_schema(x) for x in out[kw]]
    if isinstance(out.get("additionalProperties"), dict):
        out["additionalProperties"] = normalize_json_schema(out["additionalProperties"])
    for defs_key in ("$defs", "definitions"):
        if isinstance(out.get(defs_key), dict):
            out[defs_key] = {k: normalize_json_schema(v) for k, v in out[defs_key].items()}
    return out


def _normalize_tool_entry(tool: Any) -> tuple[Any, bool]:
    if not isinstance(tool, dict):
        return tool, False
    raw_schema = tool.get("inputSchema")
    if not isinstance(raw_schema, dict):
        norm_schema: dict[str, Any] = {"type": "object", "properties": {}}
    else:
        norm_schema = normalize_json_schema(raw_schema)
        norm_schema.setdefault("type", "object")
        if not isinstance(norm_schema.get("properties"), dict):
            norm_schema["properties"] = {}
    if norm_schema == raw_schema:
        return tool, False
    return {**tool, "inputSchema": norm_schema}, True


def normalize_mcp_response_line(raw_line: bytes) -> bytes:
    """Normalize ``inputSchema`` on MCP ``tools/list`` JSON-RPC responses."""
    stripped = raw_line.strip()
    if not stripped.startswith(b"{"):
        return raw_line
    try:
        msg = json.loads(stripped.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw_line
    if not isinstance(msg, dict):
        return raw_line
    res = msg.get("result")
    if not (isinstance(res, dict) and isinstance(res.get("tools"), list)):
        return raw_line
    pairs = [_normalize_tool_entry(t) for t in res["tools"]]
    if not any(changed for _, changed in pairs):
        return raw_line
    updated = {**msg, "result": {**res, "tools": [t for t, _ in pairs]}}
    return (json.dumps(updated, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def handle_rpc_request(
    req: dict[str, Any],
    *,
    config: MCPServerConfig,
    tools_provider: ToolListFn,
    dispatch_fn: ToolDispatchFn,
) -> dict[str, Any] | None:
    """Pure JSON-RPC 2.0 MCP message handler (returns response dict or None for notifications)."""
    rid = req.get("id")
    method = str(req.get("method") or "")
    params = req.get("params") or {}
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": config.server_name, "version": config.version},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": tools_provider()}}
    if method == "tools/call":
        tname = str(params.get("name") or "")
        targs = dict(params.get("arguments") or {})
        res = dispatch_fn(tname, targs)
        if res.get("rpc_error"):
            return {"jsonrpc": "2.0", "id": rid, "error": res["rpc_error"]}
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "content": [{"type": "text", "text": str(res.get("text") or "")}],
                "isError": not bool(res.get("ok")),
            },
        }
    if rid is None:
        return None
    if config.strict_methods:
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    return {"jsonrpc": "2.0", "id": rid, "result": {}}


def _reconfigure_utf8(stream: TextIO, *, errors: str | None = None) -> None:
    reconf = getattr(stream, "reconfigure", None)
    if callable(reconf):
        try:
            kwargs: dict[str, Any] = {"encoding": "utf-8"}
            if errors is not None:
                kwargs["errors"] = errors
            reconf(**kwargs)
        except (OSError, ValueError):
            logger.debug("Stream UTF-8 reconfigure skipped", exc_info=True)


def serve_stdio(
    config: MCPServerConfig,
    tools_provider: ToolListFn,
    dispatch_fn: ToolDispatchFn,
    *,
    in_stream: TextIO | None = None,
    out_stream: TextIO | None = None,
) -> int:
    """Run a newline-delimited JSON-RPC 2.0 MCP stdio server loop."""
    inp = sys.stdin if in_stream is None else in_stream
    out = sys.stdout if out_stream is None else out_stream
    if in_stream is None:
        _reconfigure_utf8(inp, errors="replace")
    if out_stream is None:
        _reconfigure_utf8(out)
    for raw in inp:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(req, dict):
            continue
        resp = handle_rpc_request(
            req, config=config, tools_provider=tools_provider, dispatch_fn=dispatch_fn
        )
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=True) + "\n")
            out.flush()
    return 0


def run_schema_proxy(cmd: list[str]) -> int:
    """Proxy an external stdio MCP server while normalizing its ``tools/list`` schemas."""
    if not cmd:
        sys.stderr.write("Usage: mcp.py --proxy -- <command> [args...]\n")
        return 2
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr, creationflags=flags
    )
    if proc.stdin is None or proc.stdout is None:
        raise RuntimeError("Failed to open stdio pipes for MCP schema proxy")
    proc_stdin, proc_stdout = proc.stdin, proc.stdout

    def _pump_stdin() -> None:
        try:
            while line := sys.stdin.buffer.readline():
                proc_stdin.write(line)
                proc_stdin.flush()
        except OSError:
            logger.debug("MCP proxy stdin pump closed", exc_info=True)
        finally:
            with contextlib.suppress(OSError):
                proc_stdin.close()

    threading.Thread(target=_pump_stdin, daemon=True).start()
    try:
        while line := proc_stdout.readline():
            sys.stdout.buffer.write(normalize_mcp_response_line(line))
            sys.stdout.buffer.flush()
    except KeyboardInterrupt:
        pass
    finally:
        if proc.poll() is None:
            proc.terminate()
    return int(proc.wait() or 0)


# ===========================================================================
# Web Search & URL Fetch MCP (absorbed from hub_web_search.py)
# ===========================================================================

import html
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform == "win32"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
DEFAULT_SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://192.168.0.16:8081").rstrip("/")

_SENSITIVE_RE = re.compile(
    r"(?:password|passwd|secret|api[_-]?key|token|bearer|private[_-]?key|wp-config|dpapi|vault\.dpapi|id_ed25519|id_rsa|-----BEGIN)",
    re.I,
)


def is_query_safe_for_web_search(query: str) -> bool:
    """Return False if query looks like it contains credentials, tokens, or private keys."""
    q = (query or "").strip()
    if not q:
        return False
    return not bool(_SENSITIVE_RE.search(q))


def _curl_exe() -> str:
    if IS_WINDOWS:
        p = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        if p.is_file():
            return str(p)
    return shutil.which("curl.exe") or shutil.which("curl") or ""


def _http_get_text(url: str, timeout: float = 8.0) -> str:
    low = url.lower()
    if IS_WINDOWS and low.startswith("https://"):
        cexe = _curl_exe()
        if cexe:
            args = [
                cexe, "-sSL", "--fail", "--ssl-no-revoke",
                "--connect-timeout", str(min(6, max(2, int(timeout)))),
                "--max-time", str(max(4, int(timeout))),
                "-A", _UA, url,
            ]
            res = subprocess.run(args, capture_output=True, timeout=max(6, int(timeout) + 3), creationflags=_NO_WIN)
            if res.returncode == 0:
                return (res.stdout or b"").decode("utf-8", errors="replace")
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json,text/html,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _search_searxng(query: str, max_results: int = 5, base_url: str = "", timeout: float = 5.0) -> list[dict[str, str]]:
    root = (base_url or os.environ.get("SEARXNG_URL") or DEFAULT_SEARXNG_URL).strip().rstrip("/")
    if not root:
        return []
    parsed = urllib.parse.urlparse(root)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return []
    try:
        with socket.create_connection((host, port), timeout=1.0):
            pass
    except OSError:
        return []
    url = f"{root}/search?q={urllib.parse.quote_plus(query)}&format=json"
    raw = _http_get_text(url, timeout=timeout)
    data = json.loads(raw)
    out: list[dict[str, str]] = []
    for item in (data.get("results") or [])[:max_results]:
        title = str(item.get("title") or "").strip()
        link = str(item.get("url") or "").strip()
        snippet = str(item.get("content") or "").strip()
        if title and link:
            out.append({"title": title, "url": link, "snippet": snippet[:320], "source": "searxng"})
    return out


def _search_ddg_lite(query: str, max_results: int = 5, timeout: float = 8.0) -> list[dict[str, str]]:
    url = f"https://lite.duckduckgo.com/lite/?q={urllib.parse.quote_plus(query)}"
    raw = _http_get_text(url, timeout=timeout)
    links = re.findall(r'<a[^>]+class=["\']result-link["\'][^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw, re.I | re.S)
    snips = re.findall(r'<td[^>]+class=["\']result-snippet["\'][^>]*>(.*?)</td>', raw, re.I | re.S)
    out: list[dict[str, str]] = []
    for idx, (href, title_html) in enumerate(links[:max_results]):
        title = html.unescape(re.sub(r"<[^>]+>", "", title_html)).strip()
        snip = html.unescape(re.sub(r"<[^>]+>", "", snips[idx])).strip() if idx < len(snips) else ""
        if title and href.startswith(("http://", "https://")):
            out.append({"title": title, "url": href, "snippet": snip[:320], "source": "duckduckgo"})
    return out


def _search_wikipedia(query: str, max_results: int = 4, timeout: float = 7.0) -> list[dict[str, str]]:
    url = (
        "https://en.wikipedia.org/w/api.php?action=opensearch&format=json"
        f"&limit={max(1, min(8, int(max_results)))}&search={urllib.parse.quote_plus(query)}"
    )
    raw = _http_get_text(url, timeout=timeout)
    data = json.loads(raw)
    if not isinstance(data, list) or len(data) < 4:
        return []
    titles, descs, urls = data[1], data[2], data[3]
    out: list[dict[str, str]] = []
    for t, d, u in zip(titles, descs, urls):
        if t and u:
            out.append({"title": str(t), "url": str(u), "snippet": str(d or "")[:320], "source": "wikipedia"})
    return out


def search_web(
    query: str,
    *,
    max_results: int = 5,
    searxng_url: str = "",
    timeout: float = 7.0,
) -> dict[str, Any]:
    """Run privacy-guarded web search (LAN SearXNG -> AV-safe DDG Lite -> Wikipedia OpenSearch)."""
    q = (query or "").strip()
    if not q:
        return {"ok": False, "provider": "", "results": [], "detail": "Empty query."}
    if not is_query_safe_for_web_search(q):
        return {"ok": False, "provider": "blocked", "results": [], "detail": "Blocked by privacy guardrail (query contains secret/credential terms)."}

    errs: list[str] = []
    for pname, fn in (
        ("searxng", lambda: _search_searxng(q, max_results=max_results, base_url=searxng_url, timeout=min(5.0, timeout))),
        ("duckduckgo", lambda: _search_ddg_lite(q, max_results=max_results, timeout=timeout)),
        ("wikipedia", lambda: _search_wikipedia(q, max_results=max_results, timeout=timeout)),
    ):
        try:
            rows = fn()
            if rows:
                return {"ok": True, "provider": pname, "results": rows[:max_results], "detail": f"{len(rows)} result(s) via {pname}"}
        except Exception as ex:
            errs.append(f"{pname}: {str(ex)[:60]}")
    return {"ok": False, "provider": "", "results": [], "detail": "; ".join(errs) or "No search results returned."}


def fetch_url_text(url: str, *, max_length: int = 6000, timeout: float = 10.0) -> dict[str, Any]:
    """Fetch a public HTTP/HTTPS webpage cleanly and return stripped readable text."""
    u = (url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        return {"ok": False, "text": "", "detail": "URL must start with http:// or https://"}
    try:
        raw = _http_get_text(u, timeout=timeout)
        cleaned = re.sub(r"<(script|style|noscript)[^>]*>[\s\S]*?</\1>", " ", raw, flags=re.I)
        cleaned = html.unescape(re.sub(r"<[^>]+>", " ", cleaned))
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return {"ok": True, "text": cleaned[:max_length], "detail": f"{len(cleaned)} chars"}
    except Exception as ex:
        return {"ok": False, "text": "", "detail": str(ex)}


def format_search_results_for_llm(res: dict[str, Any], query: str) -> str:
    """Format compact cited search snippets ready to prepend into any LLM prompt (Ollama, llama-server, Cloud)."""
    rows = res.get("results") or []
    if not rows:
        return ""
    prov = res.get("provider") or "web"
    lines = [f"[Web Search Results via {prov} for '{query[:120]}' ({len(rows)} source(s))]:"]
    for idx, r in enumerate(rows, start=1):
        snip = f" — {r['snippet']}" if r.get("snippet") else ""
        lines.append(f"{idx}. {r.get('title', '')} ({r.get('url', '')}){snip}")
    lines.append("[End of Web Search Results — cite relevant sources concisely in your answer.]")
    return "\n".join(lines)


def probe_web_search_backend(searxng_url: str = "") -> tuple[bool, str]:
    """Fast non-destructive readiness check for web search backend (SearXNG TCP or public HTTPS)."""
    root = (searxng_url or os.environ.get("SEARXNG_URL") or DEFAULT_SEARXNG_URL).strip().rstrip("/")
    if root:
        parsed = urllib.parse.urlparse(root)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if host:
            try:
                with socket.create_connection((host, port), timeout=0.8):
                    return True, f"LAN SearXNG online ({host}:{port})"
            except OSError:
                pass
    try:
        with socket.create_connection(("en.wikipedia.org", 443), timeout=1.2):
            return True, "Public HTTPS search reachable"
    except OSError:
        return False, "No search backend reachable (offline)"


def register_portable_web_search_mcp(portable_root: Path, data_dir: Path | None = None) -> Path:
    """Register unified portable 'web-search' MCP server in <APP_ROOT>\\Cline\\data\\settings\\cline_mcp_settings.json."""
    import storage as _hp

    root = Path(portable_root).resolve()
    base = data_dir if data_dir is not None else _hp.get_portable_cline_data_dir(root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {}
    if mcp_path.is_file():
        try:
            doc = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {}
    servers = doc.setdefault("mcpServers", {})
    existing = servers.get("web-search") if isinstance(servers.get("web-search"), dict) else {}
    was_disabled = bool(existing.get("disabled", True))
    py_exe = _hp.find_portable_python(root) or sys.executable
    script_path = _hp.get_bin_dir() / "mcp.py"
    if getattr(sys, "frozen", False) and script_path.is_file():
        perm_script = base.parent / "mcp.py"
        try:
            perm_script.parent.mkdir(parents=True, exist_ok=True)
            perm_script.write_bytes(script_path.read_bytes())
            script_path = perm_script
        except Exception:
            pass
    elif not script_path.is_file():
        script_path = root / "bin" / "mcp.py"
    servers["web-search"] = {
        "command": py_exe,
        "args": [str(script_path), "--mode", "web"],
        "env": {"SEARXNG_URL": DEFAULT_SEARXNG_URL},
        "disabled": was_disabled,
        "autoApprove": ["web_search", "fetch_url"],
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _web_serve_mcp_stdio() -> int:
    """Minimal pure-stdlib JSON-RPC 2.0 MCP server over stdin/stdout."""
    tools_list = [
        {
            "name": "web_search",
            "description": "Search the web (LAN SearXNG with AV-safe DuckDuckGo/Wikipedia fallback) and return cited titles, URLs, and snippets.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query string"},
                    "max_results": {"type": "integer", "default": 5},
                },
                "required": ["query"],
            },
        },
        {
            "name": "fetch_url",
            "description": "Fetch and extract clean text content from an HTTP/HTTPS URL.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full http:// or https:// URL"},
                    "max_length": {"type": "integer", "default": 6000},
                },
                "required": ["url"],
            },
        },
    ]

    def _dispatch(tname: str, targs: dict[str, Any]) -> dict[str, Any]:
        if tname == "web_search":
            res = search_web(str(targs.get("query") or ""), max_results=int(targs.get("max_results") or 5))
            txt = format_search_results_for_llm(res, str(targs.get("query") or "")) or res.get("detail", "No results.")
            return {"ok": bool(res["ok"]), "text": txt}
        if tname == "fetch_url":
            res = fetch_url_text(str(targs.get("url") or ""), max_length=int(targs.get("max_length") or 6000))
            return {"ok": bool(res["ok"]), "text": res["text"] if res["ok"] else f"Fetch failed: {res['detail']}"}
        return {"ok": False, "rpc_error": {"code": -32601, "message": f"Unknown tool: {tname}"}}

    return serve_stdio(
        MCPServerConfig(server_name="ai-agent-assistant-web-search", strict_methods=False),
        lambda: tools_list,
        _dispatch,
    )


# ===========================================================================
# 11-Repo Authoritative Docs Hub MCP (absorbed from hub_docs_mcp.py)
# ===========================================================================

import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
from typing import Any


_DOCS_SENSITIVE_RE = re.compile(
    r"(?:password|passwd|secret|api[_-]?key|token|bearer|private[_-]?key|wp-config|dpapi|vault\.dpapi|id_ed25519|id_rsa|-----BEGIN)",
    re.I,
)
_CVE_ID_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.I)

DEFAULT_DOCS_REGISTRY: dict[str, Any] = {
    "schema_version": 1,
    "mcpServers": {
        "microsoft-learn": {
            "enabled": True,
            "transport": "streamableHttp",
            "url": "https://learn.microsoft.com/api/mcp",
            "tool_name": "docs_ms_learn",
            "requires_internet": True,
            "cache_ttl_hours": 24,
            "domains": ["windows", "powershell", "active-directory", "gpo", "entra", "intune", "azure", "dotnet", "vba"],
            "project_types": ["IT Services", "PowerShell", "C# / VB.NET", "Excel VBA", "C / C++"],
            "description": "Microsoft Learn live MCP (Windows Server, AD, GPO, PowerShell, Entra, Intune, Azure, C#/.NET, Excel VBA).",
        },
        "ietf-rfc": {
            "enabled": True,
            "transport": "https",
            "url": "https://datatracker.ietf.org/api/v1/doc/document/",
            "tool_name": "docs_ietf_rfc",
            "requires_internet": True,
            "cache_ttl_hours": 168,
            "domains": ["networking", "dns", "bgp", "ospf", "tls", "http", "ipsec", "smtp", "spf", "dkim", "dmarc"],
            "project_types": ["IT Services", "WordPress & Websites", "Python", "PHP", "C / C++"],
            "description": "IETF Datatracker & RFC Editor (networking, DNS, BGP, OSPF, TLS, HTTP, SMTP/SPF/DKIM/DMARC).",
        },
        "apple-docs": {
            "enabled": True,
            "transport": "https",
            "url": "https://developer.apple.com/tutorials/data/documentation/",
            "tool_name": "docs_apple",
            "requires_internet": True,
            "cache_ttl_hours": 72,
            "domains": ["macos", "apple", "security", "frameworks", "swift", "darwin"],
            "project_types": ["IT Services", "C / C++"],
            "description": "Apple Developer Documentation API (macOS administration frameworks, Security, Apple APIs).",
        },
        "context7": {
            "enabled": True,
            "transport": "https",
            "url": "https://context7.com/api/v2",
            "tool_name": "docs_context7",
            "requires_internet": True,
            "cache_ttl_hours": 24,
            "domains": ["docker", "traefik", "nginx", "linux", "python", "php", "cpp", "libraries"],
            "project_types": ["IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET"],
            "description": "Context7 version-specific docs (Docker, Traefik, Nginx, Linux/sysadmin tools, frameworks & libraries).",
        },
        "tldr-docs": {
            "enabled": True,
            "transport": "https",
            "url": "https://raw.githubusercontent.com/tldr-pages/tldr/main/pages",
            "tool_name": "docs_tldr",
            "requires_internet": True,
            "cache_ttl_hours": 720,
            "domains": ["cli", "linux", "macos", "windows", "bash", "powershell", "openssl", "systemctl", "rsync"],
            "project_types": ["IT Services", "PowerShell", "Python", "PHP", "C / C++", "WordPress & Websites"],
            "description": "Official TLDR Pages practical CLI examples (linux, osx, windows, common; cached offline).",
        },
        "cve-intel": {
            "enabled": True,
            "transport": "https",
            "url": "https://services.nvd.nist.gov/rest/json/cves/2.0",
            "tool_name": "docs_cve_intel",
            "requires_internet": True,
            "cache_ttl_hours": 12,
            "domains": ["cve", "nvd", "cisa-kev", "epss", "cwe", "mitre-attack", "security"],
            "project_types": ["IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET"],
            "description": "Unified NIST NVD 2.0 + CISA KEV + FIRST EPSS + CWE / MITRE ATT&CK vulnerability intelligence.",
        },
        "wordpress-docs": {
            "enabled": True,
            "transport": "https",
            "url": "https://developer.wordpress.org/wp-json/wp/v2",
            "tool_name": "docs_wordpress",
            "requires_internet": True,
            "cache_ttl_hours": 72,
            "domains": ["wordpress", "wp-hooks", "wp-functions", "wp-blocks", "wp-rest", "wp-cli"],
            "project_types": ["WordPress & Websites", "PHP"],
            "description": "WordPress Developer Reference (functions, hooks, classes, methods, blocks, REST API).",
        },
        "python-docs": {
            "enabled": True,
            "transport": "https",
            "url": "https://docs.python.org/3/",
            "tool_name": "docs_python",
            "requires_internet": True,
            "cache_ttl_hours": 168,
            "domains": ["python", "stdlib", "pep", "asyncio", "sqlite3", "tkinter"],
            "project_types": ["Python", "IT Services"],
            "description": "Python 3 Official Documentation (stdlib index via objects.inv + exact reference pages).",
        },
        "php-docs": {
            "enabled": True,
            "transport": "https",
            "url": "https://www.php.net/manual/en/",
            "tool_name": "docs_php",
            "requires_internet": True,
            "cache_ttl_hours": 168,
            "domains": ["php", "php8", "pdo", "spl", "xdebug", "composer"],
            "project_types": ["PHP", "WordPress & Websites"],
            "description": "PHP Official Manual (PHP 8.x functions, classes, SPL, PDO, extensions).",
        },
        "linux-archwiki": {
            "enabled": True,
            "transport": "https",
            "url": "https://wiki.archlinux.org/api.php",
            "tool_name": "docs_linux_wiki",
            "requires_internet": True,
            "cache_ttl_hours": 72,
            "domains": ["linux", "systemd", "nftables", "wireguard", "ssh", "nginx", "lvm", "samba"],
            "project_types": ["IT Services", "WordPress & Websites", "Python", "PHP", "C / C++"],
            "description": "ArchWiki Linux sysadmin encyclopedia (systemd, networking, WireGuard, nftables, SSH, Docker).",
        },
        "mdn-docs": {
            "enabled": True,
            "transport": "https",
            "url": "https://developer.mozilla.org/api/v1/search",
            "tool_name": "docs_mdn",
            "requires_internet": True,
            "cache_ttl_hours": 72,
            "domains": ["html", "css", "javascript", "dom", "http", "cors", "csp", "web-api"],
            "project_types": ["WordPress & Websites", "PHP", "Python", "C# / VB.NET"],
            "description": "MDN Web Docs (HTML, CSS, JavaScript, DOM, HTTP headers, CORS, CSP, Web APIs).",
        },
    },
}

_CWE_ATTACK_HINTS: dict[str, str] = {
    "CWE-78": "T1059 (Command and Scripting Interpreter)",
    "CWE-79": "T1189 / T1059.007 (Cross-Site Scripting / JS Execution)",
    "CWE-89": "T1190 (Exploit Public-Facing Application - SQL Injection)",
    "CWE-94": "T1059 / T1190 (Code Injection)",
    "CWE-22": "T1083 / T1005 (Path Traversal)",
    "CWE-287": "T1078 / T1110 (Improper Authentication)",
    "CWE-306": "T1190 (Missing Authentication for Critical Function)",
    "CWE-502": "T1190 / T1059 (Deserialization of Untrusted Data)",
    "CWE-787": "T1203 / T1068 (Out-of-bounds Write)",
    "CWE-416": "T1203 / T1068 (Use After Free)",
    "CWE-918": "T1090 / T1190 (Server-Side Request Forgery)",
    "CWE-506": "T1195.002 (Supply Chain Compromise / Malicious Code)",
}


def is_query_safe_for_docs(query: str) -> bool:
    q = (query or "").strip()
    return bool(q) and (not bool(_DOCS_SENSITIVE_RE.search(q)))


def _resolve_app_root() -> Path:
    env_root = str(os.environ.get("AI_PRIMER_APP_ROOT") or "").strip()
    if env_root and Path(env_root).is_dir():
        return Path(env_root).resolve()
    try:
        import storage as _hp
        return _hp.get_app_root()
    except Exception:
        here = Path(__file__).resolve()
        if here.parent.name.lower() == "cline" and here.parent.parent.name.lower() == "software":
            return here.parent.parent.parent
        if here.parent.name.lower() == "bin":
            return here.parent.parent
        return here.parent


def get_docs_registry_path(app_root: Path | None = None) -> Path:
    env_reg = str(os.environ.get("DOCS_HUB_REGISTRY") or "").strip()
    if env_reg:
        return Path(env_reg)
    root = Path(app_root) if app_root is not None else _resolve_app_root()
    return root / "Data" / "mcp_docs_registry.json"


def get_docs_cache_dir(app_root: Path | None = None) -> Path:
    root = Path(app_root) if app_root is not None else _resolve_app_root()
    return root / "Data" / "doc_cache"


def load_docs_registry(registry_path: Path | None = None, *, create_if_missing: bool = True) -> dict[str, Any]:
    """Load external Data\\mcp_docs_registry.json merged non-destructively with defaults."""
    rpath = registry_path if registry_path is not None else get_docs_registry_path()
    base_servers = {k: dict(v) for k, v in DEFAULT_DOCS_REGISTRY["mcpServers"].items()}
    doc: dict[str, Any] = {"schema_version": 1, "mcpServers": base_servers}
    if rpath.is_file():
        try:
            loaded = json.loads(rpath.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict) and isinstance(loaded.get("mcpServers"), dict):
                merged = dict(base_servers)
                for k, v in loaded["mcpServers"].items():
                    if isinstance(v, dict):
                        cur = dict(merged.get(k) or {})
                        cur.update(v)
                        merged[k] = cur
                doc["mcpServers"] = merged
                if loaded.get("schema_version"):
                    doc["schema_version"] = loaded["schema_version"]
                return doc
        except Exception:
            pass
    if create_if_missing:
        try:
            rpath.parent.mkdir(parents=True, exist_ok=True)
            rpath.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        except OSError:
            pass
    return doc




def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body_bytes: bytes | None = None,
    timeout: float = 12.0,
) -> tuple[int, bytes, dict[str, str]]:
    """AV-safe HTTP/HTTPS transport using Windows System32 curl.exe (--ssl-no-revoke) with urllib fallback."""
    hdrs = {"User-Agent": _UA}
    if headers:
        hdrs.update(headers)
    if IS_WINDOWS and url.lower().startswith("https://"):
        cexe = _curl_exe()
        if cexe:
            args = [
                cexe, "-sSL", "--ssl-no-revoke",
                "--connect-timeout", str(min(8, max(2, int(timeout)))),
                "--max-time", str(max(4, int(timeout))),
                "-w", "\n%{http_code}",
            ]
            if method.upper() != "GET":
                args.extend(["-X", method.upper()])
            for k, v in hdrs.items():
                args.extend(["-H", f"{k}: {v}"])
            if body_bytes is not None:
                args.extend(["--data-binary", "@-"])
            args.append(url)
            res = subprocess.run(
                args, input=body_bytes, capture_output=True,
                timeout=max(8, int(timeout) + 4), creationflags=_NO_WIN,
            )
            if res.returncode == 0 and res.stdout is not None:
                raw = res.stdout
                body_part, _, code_part = raw.rpartition(b"\n")
                code_s = code_part.decode("ascii", errors="ignore").strip()
                if code_s.isdigit():
                    return int(code_s), body_part, {}
                return 200, raw, {}
    req = urllib.request.Request(url, data=body_bytes, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(getattr(resp, "status", 200)), resp.read(), dict(resp.headers.items())
    except urllib.error.HTTPError as ex:
        try:
            err_b = ex.read()
        except Exception:
            err_b = b""
        return int(ex.code), err_b, {}


def _cache_read(rel_key: str, ttl_hours: float, cache_dir: Path | None = None) -> bytes | None:
    cdir = cache_dir if cache_dir is not None else get_docs_cache_dir()
    fp = cdir / rel_key
    if not fp.is_file():
        return None
    try:
        if ((time.time() - fp.stat().st_mtime) / 3600.0) <= max(0.0, float(ttl_hours)):
            return fp.read_bytes()
    except OSError:
        return None
    return None


def _cache_read_stale(rel_key: str, cache_dir: Path | None = None) -> bytes | None:
    cdir = cache_dir if cache_dir is not None else get_docs_cache_dir()
    fp = cdir / rel_key
    try:
        return fp.read_bytes() if fp.is_file() else None
    except OSError:
        return None


def _cache_write(rel_key: str, data: bytes, cache_dir: Path | None = None) -> None:
    cdir = cache_dir if cache_dir is not None else get_docs_cache_dir()
    fp = cdir / rel_key
    try:
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(data)
    except OSError:
        pass


def _strip_html(raw: str, max_chars: int = 5500) -> str:
    cleaned = re.sub(r"<(script|style|noscript|nav|footer|header)[^>]*>[\s\S]*?</\1>", " ", raw or "", flags=re.I)
    cleaned = re.sub(r"<(br|p|div|li|tr|h[1-6]|pre)[^>]*>", "\n", cleaned, flags=re.I)
    cleaned = html.unescape(re.sub(r"<[^>]+>", " ", cleaned))
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(ln for ln in lines if ln)[:max_chars]


def _parse_mcp_sse_or_json(raw: bytes) -> dict[str, Any]:
    txt = raw.decode("utf-8", errors="replace").strip()
    if not txt:
        return {}
    if txt.startswith("{"):
        return json.loads(txt)
    last_obj: dict[str, Any] = {}
    for line in txt.splitlines():
        s = line.strip()
        if s.startswith("data:"):
            payload = s[5:].strip()
            if payload and payload != "[DONE]":
                try:
                    obj = json.loads(payload)
                    if isinstance(obj, dict):
                        last_obj = obj
                except Exception:
                    continue
    return last_obj


def query_microsoft_learn(query: str, *, mode: str = "search", url: str = "", max_results: int = 5) -> dict[str, Any]:
    """Query Microsoft Learn's live Streamable HTTP MCP server (docs search or full page fetch)."""
    if mode != "fetch" and not is_query_safe_for_docs(query):
        return {"ok": False, "source": "microsoft-learn", "text": "Blocked by privacy guardrail or empty query."}
    endpoint = "https://learn.microsoft.com/api/mcp"
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    try:
        if mode == "fetch" and url:
            tool_name, args = "microsoft_docs_fetch", {"url": url.strip()}
        else:
            tool_name, args = "microsoft_docs_search", {"query": query.strip()}
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": args}}
        code, raw, _ = _http_request(endpoint, method="POST", headers=headers, body_bytes=json.dumps(rpc).encode("utf-8"), timeout=15.0)
        if code != 200:
            return {"ok": False, "source": "microsoft-learn", "text": f"Microsoft Learn MCP returned HTTP {code}."}
        doc = _parse_mcp_sse_or_json(raw)
        res = doc.get("result") if isinstance(doc, dict) else None
        if not isinstance(res, dict):
            return {"ok": False, "source": "microsoft-learn", "text": f"Unexpected Microsoft Learn MCP response: {str(doc)[:220]}"}
        blocks = res.get("content") or []
        joined = "\n\n".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("text")).strip()
        if mode != "fetch" and joined.startswith(("[", "{")):
            try:
                parsed = json.loads(joined)
                items = parsed.get("results") if isinstance(parsed, dict) else parsed
                if isinstance(items, list) and items:
                    lines = [f"[Microsoft Learn Docs for '{query.strip()}']"]
                    for idx, it in enumerate(items[:max(1, min(8, int(max_results)))], start=1):
                        if isinstance(it, dict):
                            t = str(it.get("title") or "").strip()
                            u = str(it.get("contentUrl") or it.get("url") or "").strip()
                            c = re.sub(r"\s+", " ", str(it.get("content") or "")).strip()[:360]
                            lines.append(f"{idx}. {t} ({u})\n   {c}")
                    return {"ok": True, "source": "microsoft-learn", "text": "\n".join(lines)[:6000]}
            except Exception:
                pass
        return {"ok": bool(joined), "source": "microsoft-learn", "text": (joined or "No Microsoft Learn results.")[:6000]}
    except Exception as ex:
        return {"ok": False, "source": "microsoft-learn", "text": f"Microsoft Learn lookup failed: {ex}"}


def query_ietf_rfc(query: str, *, rfc_number: int | None = None, section_query: str = "", cache_dir: Path | None = None) -> dict[str, Any]:
    """Search IETF RFCs by topic or fetch a specific RFC document/section."""
    num = rfc_number
    if num is None:
        m = re.search(r"(?:^|\b)rfc\s*[-#]?\s*(\d{1,5})\b", query or "", re.I)
        if m:
            num = int(m.group(1))
        elif (query or "").strip().isdigit():
            num = int(query.strip())
    if num is not None:
        ckey = f"rfc/rfc{num}.txt"
        raw_b = _cache_read(ckey, ttl_hours=720, cache_dir=cache_dir)
        if raw_b is None:
            code, raw_b, _ = _http_request(f"https://www.rfc-editor.org/rfc/rfc{num}.txt", timeout=14.0)
            if code == 200 and raw_b:
                _cache_write(ckey, raw_b, cache_dir=cache_dir)
            else:
                raw_b = _cache_read_stale(ckey, cache_dir=cache_dir)
                if raw_b is None:
                    return {"ok": False, "source": "ietf-rfc", "text": f"RFC {num} not found (HTTP {code})."}
        txt = raw_b.decode("utf-8", errors="replace")
        sec = (section_query or "").strip()
        if sec:
            idx = txt.lower().find(sec.lower())
            if idx >= 0:
                start = max(0, idx - 250)
                return {"ok": True, "source": "ietf-rfc", "text": f"[RFC {num} — match for '{sec}' | https://www.rfc-editor.org/rfc/rfc{num}.txt]\n{txt[start:start + 5200]}"}
        return {"ok": True, "source": "ietf-rfc", "text": f"[RFC {num} | https://www.rfc-editor.org/rfc/rfc{num}.txt]\n{txt[:5500]}"}

    if not is_query_safe_for_docs(query):
        return {"ok": False, "source": "ietf-rfc", "text": "Blocked by privacy guardrail or empty query."}
    q_enc = urllib.parse.quote(query.strip())
    url = f"https://datatracker.ietf.org/api/v1/doc/document/?type=rfc&title__icontains={q_enc}&limit=8&format=json"
    try:
        code, raw_b, _ = _http_request(url, headers={"Accept": "application/json"}, timeout=12.0)
        if code != 200:
            return {"ok": False, "source": "ietf-rfc", "text": f"IETF Datatracker returned HTTP {code}."}
        objs = json.loads(raw_b.decode("utf-8", errors="replace")).get("objects") or []
        if not objs:
            return {"ok": True, "source": "ietf-rfc", "text": f"No IETF RFCs matched '{query}'."}
        lines = [f"[IETF RFC Search Results for '{query.strip()}']"]
        for it in objs[:8]:
            name = str(it.get("name") or "").upper()
            title = str(it.get("title") or "").strip()
            abst = re.sub(r"\s+", " ", str(it.get("abstract") or "")).strip()[:260]
            rfc_num = re.sub(r"[^0-9]", "", name)
            link = f"https://www.rfc-editor.org/rfc/rfc{rfc_num}.txt" if rfc_num else ""
            lines.append(f"- {name}: {title} ({link})\n  {abst}")
        return {"ok": True, "source": "ietf-rfc", "text": "\n".join(lines)[:6000]}
    except Exception as ex:
        return {"ok": False, "source": "ietf-rfc", "text": f"IETF RFC lookup failed: {ex}"}


def query_apple_docs(query: str, *, framework_path: str = "") -> dict[str, Any]:
    """Fetch Apple Developer / macOS framework documentation directly via developer.apple.com JSON API."""
    if not is_query_safe_for_docs(framework_path or query):
        return {"ok": False, "source": "apple-docs", "text": "Blocked by privacy guardrail or empty query."}
    target = (framework_path or query or "").strip().strip("/")
    slug = re.sub(r"^documentation/", "", target, flags=re.I).lower().replace(" ", "")
    if not slug:
        return {"ok": False, "source": "apple-docs", "text": "Provide a macOS/Apple framework or symbol path (e.g. 'security', 'foundation/process')."}
    url = f"https://developer.apple.com/tutorials/data/documentation/{urllib.parse.quote(slug, safe='/')}.json"
    try:
        code, raw_b, _ = _http_request(url, headers={"Accept": "application/json"}, timeout=12.0)
        if code == 200 and raw_b:
            doc = json.loads(raw_b.decode("utf-8", errors="replace"))
            meta = doc.get("metadata") or {}
            title = str(meta.get("title") or slug)
            role = str(meta.get("roleHeading") or "")
            abst = "".join(str(x.get("text") or "") for x in (doc.get("abstract") or []) if isinstance(x, dict)).strip()
            lines = [f"[Apple Developer Docs: {title} ({role})]", f"URL: https://developer.apple.com/documentation/{slug}"]
            if abst:
                lines.append(f"Summary: {abst}")
            refs = doc.get("references") or {}
            topics = doc.get("topicSections") or []
            if topics:
                lines.append("Key Topics:")
                for sec in topics[:6]:
                    if not isinstance(sec, dict):
                        continue
                    names = [str(refs[rid]["title"]) for rid in (sec.get("identifiers") or [])[:8] if isinstance(refs.get(rid), dict) and refs[rid].get("title")]
                    if names:
                        lines.append(f"  - {sec.get('title', 'Items')}: {', '.join(names)}")
            return {"ok": True, "source": "apple-docs", "text": "\n".join(lines)[:5500]}
        tcode, traw, _ = _http_request("https://developer.apple.com/tutorials/data/documentation/technologies.json", headers={"Accept": "application/json"}, timeout=12.0)
        if tcode == 200 and traw:
            refs = (json.loads(traw.decode("utf-8", errors="replace")).get("references") or {})
            qlow = query.strip().lower()
            hits = []
            for r in refs.values():
                if not isinstance(r, dict):
                    continue
                rt = str(r.get("title") or "")
                ru = str(r.get("url") or "")
                ra = "".join(str(x.get("text") or "") for x in (r.get("abstract") or []) if isinstance(x, dict))
                if qlow in rt.lower() or qlow in ra.lower():
                    hits.append(f"- {rt} (https://developer.apple.com{ru}): {ra[:200]}")
                    if len(hits) >= 8:
                        break
            if hits:
                return {"ok": True, "source": "apple-docs", "text": f"[Apple Developer Docs Matches for '{query}']\n" + "\n".join(hits)}
        return {"ok": False, "source": "apple-docs", "text": f"Apple docs path '{slug}' not found (HTTP {code})."}
    except Exception as ex:
        return {"ok": False, "source": "apple-docs", "text": f"Apple Docs lookup failed: {ex}"}


def query_context7(library: str, query: str, *, max_chars: int = 5500) -> dict[str, Any]:
    """Resolve a library/tool on Context7 and retrieve version-specific documentation snippets."""
    if not is_query_safe_for_docs(f"{library} {query}"):
        return {"ok": False, "source": "context7", "text": "Blocked by privacy guardrail or empty query."}
    headers = {"Accept": "application/json"}
    api_key = str(os.environ.get("CONTEXT7_API_KEY") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        lib_id = library.strip()
        if not lib_id.startswith("/"):
            s_url = f"https://context7.com/api/v2/libs/search?libraryName={urllib.parse.quote(lib_id)}&query={urllib.parse.quote(query.strip())}"
            code, raw_b, _ = _http_request(s_url, headers=headers, timeout=12.0)
            if code != 200:
                return {"ok": False, "source": "context7", "text": f"Context7 search returned HTTP {code}."}
            data = json.loads(raw_b.decode("utf-8", errors="replace"))
            results = data.get("results") if isinstance(data, dict) else (data if isinstance(data, list) else [])
            if not results:
                return {"ok": True, "source": "context7", "text": f"No Context7 library matched '{library}'."}
            lib_id = str((results[0] or {}).get("id") or "").strip()
            if not lib_id:
                return {"ok": False, "source": "context7", "text": "Context7 returned no library ID."}
        c_url = f"https://context7.com/api/v2/context?libraryId={urllib.parse.quote(lib_id, safe='/')}&query={urllib.parse.quote(query.strip())}&type=txt"
        c_hdrs = {"Accept": "text/plain, application/json"}
        if api_key:
            c_hdrs["Authorization"] = f"Bearer {api_key}"
        c_code, c_raw, _ = _http_request(c_url, headers=c_hdrs, timeout=15.0)
        if c_code == 200 and c_raw:
            txt = c_raw.decode("utf-8", errors="replace").strip()
            return {"ok": True, "source": "context7", "text": f"[Context7 Docs: {lib_id} | query='{query.strip()}']\n{txt[:max_chars]}"}
        return {"ok": False, "source": "context7", "text": f"Context7 docs fetch for '{lib_id}' returned HTTP {c_code}."}
    except Exception as ex:
        return {"ok": False, "source": "context7", "text": f"Context7 lookup failed: {ex}"}


def query_tldr(command: str, *, platform_os: str = "auto", cache_dir: Path | None = None) -> dict[str, Any]:
    """Fetch practical CLI examples from official tldr-pages/tldr (linux/osx/windows/common) with offline disk cache."""
    cmd = re.sub(r"[^a-zA-Z0-9._-]+", "-", (command or "").strip().lower()).strip("-")
    if not cmd:
        return {"ok": False, "source": "tldr-docs", "text": "Command name is required (e.g. 'systemctl', 'ip', 'rsync', 'diskutil', 'openssl')."}
    plat_map = {"macos": "osx", "darwin": "osx", "osx": "osx", "linux": "linux", "windows": "windows", "win": "windows", "common": "common"}
    pref = plat_map.get((platform_os or "").strip().lower(), "")
    seen: list[str] = []
    for p in ([pref, "common", "linux", "osx", "windows"] if pref else ["common", "linux", "osx", "windows"]):
        if p and p not in seen:
            seen.append(p)
    for plat in seen:
        cached = _cache_read(f"tldr/{plat}/{cmd}.md", ttl_hours=720, cache_dir=cache_dir)
        if cached:
            return {"ok": True, "source": "tldr-docs", "text": f"[TLDR {plat}/{cmd} (cached)]\n" + cached.decode("utf-8", errors="replace")[:4500]}
    for plat in seen:
        url = f"https://raw.githubusercontent.com/tldr-pages/tldr/main/pages/{plat}/{cmd}.md"
        try:
            code, raw_b, _ = _http_request(url, timeout=10.0)
            if code == 200 and raw_b:
                _cache_write(f"tldr/{plat}/{cmd}.md", raw_b, cache_dir=cache_dir)
                return {"ok": True, "source": "tldr-docs", "text": f"[TLDR {plat}/{cmd}]\n" + raw_b.decode("utf-8", errors="replace")[:4500]}
        except Exception:
            continue
    return {"ok": False, "source": "tldr-docs", "text": f"No TLDR page found for '{cmd}' across {', '.join(seen)}."}


def _load_cisa_kev_map(cache_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    ckey = "cve/cisa_kev.json"
    raw_b = _cache_read(ckey, ttl_hours=12, cache_dir=cache_dir)
    if raw_b is None:
        try:
            code, fetched, _ = _http_request("https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json", timeout=14.0)
            if code == 200 and fetched:
                _cache_write(ckey, fetched, cache_dir=cache_dir)
                raw_b = fetched
        except Exception:
            raw_b = None
    if raw_b is None:
        raw_b = _cache_read_stale(ckey, cache_dir=cache_dir)
    if not raw_b:
        return {}
    try:
        doc = json.loads(raw_b.decode("utf-8", errors="replace"))
        return {str(v.get("cveID") or "").upper(): v for v in (doc.get("vulnerabilities") or []) if isinstance(v, dict) and v.get("cveID")}
    except Exception:
        return {}


def _fetch_epss(cve_id: str) -> dict[str, Any]:
    try:
        code, raw_b, _ = _http_request(f"https://api.first.org/data/v1/epss?cve={urllib.parse.quote(cve_id)}", timeout=8.0)
        if code == 200 and raw_b:
            rows = json.loads(raw_b.decode("utf-8", errors="replace")).get("data") or []
            if rows and isinstance(rows[0], dict):
                return rows[0]
    except Exception:
        pass
    return {}


def query_cve_intel(query: str, *, max_results: int = 5, cache_dir: Path | None = None) -> dict[str, Any]:
    """Query unified NIST NVD 2.0 + CISA KEV + FIRST EPSS + CWE/MITRE ATT&CK intelligence."""
    if not is_query_safe_for_docs(query):
        return {"ok": False, "source": "cve-intel", "text": "Blocked by privacy guardrail or empty query."}
    m_cve = _CVE_ID_RE.search(query or "")
    kev_map = _load_cisa_kev_map(cache_dir=cache_dir)

    if m_cve:
        cve_id = m_cve.group(0).upper()
        nvd_url = f"https://services.nvd.nist.gov/rest/json/cves/2.0?cveId={urllib.parse.quote(cve_id)}"
        try:
            code, raw_b, _ = _http_request(nvd_url, headers={"Accept": "application/json"}, timeout=15.0)
            if code != 200:
                return {"ok": False, "source": "cve-intel", "text": f"NVD 2.0 API returned HTTP {code} for {cve_id}."}
            vulns = json.loads(raw_b.decode("utf-8", errors="replace")).get("vulnerabilities") or []
            if not vulns:
                return {"ok": False, "source": "cve-intel", "text": f"{cve_id} not found in NIST NVD."}
            cve = vulns[0].get("cve") or {}
            descs = [str(d.get("value") or "") for d in (cve.get("descriptions") or []) if isinstance(d, dict) and d.get("lang") == "en"]
            desc = descs[0] if descs else "(no English description)"
            metrics = cve.get("metrics") or {}
            cvss_txt = "N/A"
            for mk in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV40", "cvssMetricV2"):
                mlist = metrics.get(mk) or []
                if mlist and isinstance(mlist[0], dict):
                    cd = mlist[0].get("cvssData") or {}
                    cvss_txt = f"{cd.get('baseScore', '?')} ({cd.get('baseSeverity', mlist[0].get('baseSeverity', ''))}) {cd.get('vectorString', '')}".strip()
                    break
            cwes: list[str] = []
            for w in (cve.get("weaknesses") or []):
                for wd in (w.get("description") or []):
                    val = str(wd.get("value") or "")
                    if val.startswith("CWE-") and val not in cwes:
                        cwes.append(val)
            epss = _fetch_epss(cve_id)
            epss_txt = (
                f"{float(epss['epss']) * 100:.2f}% (percentile {float(epss.get('percentile', 0)) * 100:.1f}%)"
                if epss.get("epss") is not None else "N/A"
            )
            kev = kev_map.get(cve_id)
            kev_txt = (
                f"YES — Added {kev.get('dateAdded', '')}, Due {kev.get('dueDate', '')}; Action: {kev.get('requiredAction', '')}"
                if kev else "No (not currently in CISA KEV)"
            )
            attack_hints = [_CWE_ATTACK_HINTS[c] for c in cwes if c in _CWE_ATTACK_HINTS]
            lines = [
                f"[CVE Threat Intelligence: {cve_id}]",
                f"Published  : {cve.get('published', '')} | Status: {cve.get('vulnStatus', '')}",
                f"CVSS       : {cvss_txt}",
                f"FIRST EPSS : {epss_txt}",
                f"CISA KEV   : {kev_txt}",
                f"CWE        : {', '.join(cwes) if cwes else 'None listed'}",
            ]
            if attack_hints:
                lines.append(f"ATT&CK Map : {'; '.join(attack_hints)}")
            lines.append(f"Summary    : {desc[:1200]}")
            refs = [str(r.get("url") or "") for r in (cve.get("references") or [])[:5] if isinstance(r, dict) and r.get("url")]
            if refs:
                lines.append("References :\n  - " + "\n  - ".join(refs))
            return {"ok": True, "source": "cve-intel", "text": "\n".join(lines)}
        except Exception as ex:
            return {"ok": False, "source": "cve-intel", "text": f"CVE intel lookup failed for {cve_id}: {ex}"}

    n_lim = max(1, min(8, int(max_results)))
    nvd_url = f"https://services.nvd.nist.gov/rest/json/cves/2.0?keywordSearch={urllib.parse.quote(query.strip())}&resultsPerPage={n_lim}"
    try:
        code, raw_b, _ = _http_request(nvd_url, headers={"Accept": "application/json"}, timeout=15.0)
        if code != 200:
            return {"ok": False, "source": "cve-intel", "text": f"NVD 2.0 keyword search returned HTTP {code}."}
        vulns = json.loads(raw_b.decode("utf-8", errors="replace")).get("vulnerabilities") or []
        if not vulns:
            return {"ok": True, "source": "cve-intel", "text": f"No CVEs matched '{query.strip()}'."}
        lines = [f"[NIST NVD + CISA KEV Search for '{query.strip()}']"]
        for v in vulns[:n_lim]:
            cve = v.get("cve") or {}
            cid = str(cve.get("id") or "")
            descs = [str(d.get("value") or "") for d in (cve.get("descriptions") or []) if isinstance(d, dict) and d.get("lang") == "en"]
            dtxt = re.sub(r"\s+", " ", descs[0] if descs else "").strip()[:240]
            kev_tag = " [CISA KEV!]" if cid.upper() in kev_map else ""
            lines.append(f"- {cid}{kev_tag} ({cve.get('published', '')[:10]}): {dtxt}")
        return {"ok": True, "source": "cve-intel", "text": "\n".join(lines)[:5500]}
    except Exception as ex:
        return {"ok": False, "source": "cve-intel", "text": f"CVE search failed: {ex}"}


def query_wordpress_docs(query: str, *, kind: str = "all", max_results: int = 5) -> dict[str, Any]:
    """Query WordPress Developer Reference (functions, hooks, classes, methods) via developer.wordpress.org REST API."""
    if not is_query_safe_for_docs(query):
        return {"ok": False, "source": "wordpress-docs", "text": "Blocked by privacy guardrail or empty query."}
    kind_map = {
        "function": ["wp-parser-function"],
        "hook": ["wp-parser-hook"],
        "class": ["wp-parser-class"],
        "method": ["wp-parser-method"],
        "all": ["wp-parser-function", "wp-parser-hook", "wp-parser-class", "wp-parser-method"],
    }
    endpoints = kind_map.get((kind or "all").strip().lower(), kind_map["all"])
    q_enc = urllib.parse.quote(query.strip())
    hits: list[str] = []
    lim = max(1, min(6, int(max_results)))
    for ep in endpoints:
        url = f"https://developer.wordpress.org/wp-json/wp/v2/{ep}?search={q_enc}&per_page={min(3, lim)}"
        try:
            code, raw_b, _ = _http_request(url, headers={"Accept": "application/json"}, timeout=10.0)
            if code != 200 or not raw_b:
                continue
            rows = json.loads(raw_b.decode("utf-8", errors="replace"))
            if not isinstance(rows, list):
                continue
            for r in rows:
                if not isinstance(r, dict):
                    continue
                title = html.unescape(str((r.get("title") or {}).get("rendered") or "")).strip()
                link = str(r.get("link") or "").strip()
                exc = _strip_html(str((r.get("excerpt") or {}).get("rendered") or ""), max_chars=260).replace("\n", " ")
                hits.append(f"- [{ep.replace('wp-parser-', '')}] {title} ({link})\n  {exc}")
                if len(hits) >= lim:
                    break
        except Exception:
            continue
        if len(hits) >= lim:
            break
    if not hits:
        return {"ok": True, "source": "wordpress-docs", "text": f"No WordPress Developer Reference entries matched '{query.strip()}'."}
    return {"ok": True, "source": "wordpress-docs", "text": f"[WordPress Developer Reference for '{query.strip()}']\n" + "\n".join(hits)}


def _load_python_inventory(cache_dir: Path | None = None) -> list[tuple[str, str, str]]:
    ckey = "python/objects.inv"
    raw_b = _cache_read(ckey, ttl_hours=168, cache_dir=cache_dir)
    if raw_b is None:
        code, fetched, _ = _http_request("https://docs.python.org/3/objects.inv", timeout=14.0)
        if code == 200 and fetched:
            _cache_write(ckey, fetched, cache_dir=cache_dir)
            raw_b = fetched
        else:
            raw_b = _cache_read_stale(ckey, cache_dir=cache_dir)
    if not raw_b:
        return []
    try:
        parts = raw_b.split(b"\n", 4)
        if len(parts) < 5:
            return []
        body = zlib.decompress(parts[4]).decode("utf-8", errors="replace")
        out: list[tuple[str, str, str]] = []
        for line in body.splitlines():
            cols = line.split(" ", 4)
            if len(cols) >= 4:
                name, role, uri = cols[0], cols[1], cols[3]
                if uri.endswith("$"):
                    uri = uri[:-1] + name
                out.append((name, role, uri))
        return out
    except Exception:
        return []


def query_python_docs(query: str, *, fetch_top: bool = True, cache_dir: Path | None = None) -> dict[str, Any]:
    """Search Python 3 Official Documentation (docs.python.org/3/) via Sphinx objects.inv and fetch the top page."""
    if not is_query_safe_for_docs(query):
        return {"ok": False, "source": "python-docs", "text": "Blocked by privacy guardrail or empty query."}
    inv = _load_python_inventory(cache_dir=cache_dir)
    if not inv:
        return {"ok": False, "source": "python-docs", "text": "Could not load Python 3 docs.python.org/3/objects.inv."}
    q = query.strip().lower()
    exact = [x for x in inv if x[0].lower() == q]
    pref = [x for x in inv if x[0].lower().startswith(q) and x not in exact]
    sub = [x for x in inv if q in x[0].lower() and x not in exact and x not in pref]
    matches = (exact + pref + sub)[:8]
    if not matches:
        return {"ok": True, "source": "python-docs", "text": f"No Python 3 stdlib symbol matched '{query.strip()}'."}
    lines = [f"[Python 3 Official Docs for '{query.strip()}']"]
    for name, role, uri in matches:
        lines.append(f"- {name} [{role}]: https://docs.python.org/3/{uri}")
    if fetch_top:
        top_uri = matches[0][2].split("#", 1)[0]
        try:
            code, raw_b, _ = _http_request(f"https://docs.python.org/3/{top_uri}", timeout=10.0)
            if code == 200 and raw_b:
                body_txt = _strip_html(raw_b.decode("utf-8", errors="replace"), max_chars=4000)
                idx = body_txt.lower().find(query.strip().split(".")[-1].lower())
                excerpt = body_txt[max(0, idx - 120):max(0, idx - 120) + 3200] if idx >= 0 else body_txt[:3200]
                lines.append("\n--- Reference Excerpt ---\n" + excerpt)
        except Exception:
            pass
    return {"ok": True, "source": "python-docs", "text": "\n".join(lines)[:6000]}


def query_php_docs(query: str) -> dict[str, Any]:
    """Look up PHP 8.x functions, classes, and methods directly from php.net/manual/en/."""
    if not is_query_safe_for_docs(query):
        return {"ok": False, "source": "php-docs", "text": "Blocked by privacy guardrail or empty query."}
    q = query.strip()
    slug = re.sub(r"[^a-zA-Z0-9-]+", "-", q.replace("_", "-").replace("::", ".").lower()).strip("-")
    candidates = [
        f"https://www.php.net/manual/en/function.{slug}.php",
        f"https://www.php.net/manual/en/class.{slug}.php",
        f"https://www.php.net/manual/en/book.{slug}.php",
        f"https://www.php.net/manual/en/{urllib.parse.quote(q.lower().replace('::', '.').replace('_', '-'))}.php",
    ]
    for u in candidates:
        try:
            code, raw_b, _ = _http_request(u, timeout=10.0)
            if code == 200 and raw_b and (b"refentry" in raw_b.lower() or (b"manual/en" in raw_b.lower() and b"not found" not in raw_b.lower()[:2000])):
                return {"ok": True, "source": "php-docs", "text": f"[PHP Official Manual: {u}]\n{_strip_html(raw_b.decode('utf-8', errors='replace'), max_chars=5200)}"}
        except Exception:
            continue
    return {"ok": False, "source": "php-docs", "text": f"No direct PHP manual page found for '{q}'. Try exact function/class names like 'array_map', 'pdo', 'preg_match'."}


def query_archwiki(query: str, *, fetch_top: bool = True) -> dict[str, Any]:
    """Search ArchWiki's MediaWiki API for authoritative Linux sysadmin guides & troubleshooting."""
    if not is_query_safe_for_docs(query):
        return {"ok": False, "source": "linux-archwiki", "text": "Blocked by privacy guardrail or empty query."}
    url = f"https://wiki.archlinux.org/api.php?action=opensearch&search={urllib.parse.quote(query.strip())}&limit=6&format=json"
    try:
        code, raw_b, _ = _http_request(url, headers={"Accept": "application/json"}, timeout=10.0)
        if code != 200:
            return {"ok": False, "source": "linux-archwiki", "text": f"ArchWiki API returned HTTP {code}."}
        data = json.loads(raw_b.decode("utf-8", errors="replace"))
        titles = data[1] if isinstance(data, list) and len(data) >= 4 else []
        urls = data[3] if isinstance(data, list) and len(data) >= 4 else []
        if not titles:
            return {"ok": True, "source": "linux-archwiki", "text": f"No ArchWiki articles matched '{query.strip()}'."}
        lines = [f"[ArchWiki Linux SysAdmin Reference for '{query.strip()}']"]
        for t, u in zip(titles[:6], urls[:6]):
            lines.append(f"- {t}: {u}")
        if fetch_top and titles:
            p_url = f"https://wiki.archlinux.org/api.php?action=query&prop=extracts&explaintext=1&exchars=3200&titles={urllib.parse.quote(str(titles[0]))}&format=json"
            pc, pb, _ = _http_request(p_url, headers={"Accept": "application/json"}, timeout=10.0)
            if pc == 200 and pb:
                pages = (json.loads(pb.decode("utf-8", errors="replace")).get("query") or {}).get("pages") or {}
                for pg in pages.values():
                    ext = str((pg or {}).get("extract") or "").strip()
                    if ext:
                        lines.append(f"\n--- {titles[0]} ---\n{ext[:3400]}")
                        break
        return {"ok": True, "source": "linux-archwiki", "text": "\n".join(lines)[:6000]}
    except Exception as ex:
        return {"ok": False, "source": "linux-archwiki", "text": f"ArchWiki lookup failed: {ex}"}


def query_mdn_docs(query: str, *, max_results: int = 5) -> dict[str, Any]:
    """Search MDN Web Docs (HTML, CSS, JavaScript, DOM, HTTP headers, CORS, CSP, Web APIs)."""
    if not is_query_safe_for_docs(query):
        return {"ok": False, "source": "mdn-docs", "text": "Blocked by privacy guardrail or empty query."}
    lim = max(1, min(8, int(max_results)))
    url = f"https://developer.mozilla.org/api/v1/search?q={urllib.parse.quote(query.strip())}&locale=en-US&size={lim}"
    try:
        code, raw_b, _ = _http_request(url, headers={"Accept": "application/json"}, timeout=10.0)
        if code != 200:
            return {"ok": False, "source": "mdn-docs", "text": f"MDN API returned HTTP {code}."}
        docs = json.loads(raw_b.decode("utf-8", errors="replace")).get("documents") or []
        if not docs:
            return {"ok": True, "source": "mdn-docs", "text": f"No MDN Web Docs matched '{query.strip()}'."}
        lines = [f"[MDN Web Docs for '{query.strip()}']"]
        for d in docs[:lim]:
            title = str(d.get("title") or "").strip()
            mdn_u = "https://developer.mozilla.org" + str(d.get("mdn_url") or "")
            summ = re.sub(r"\s+", " ", str(d.get("summary") or "")).strip()[:280]
            lines.append(f"- {title} ({mdn_u})\n  {summ}")
        return {"ok": True, "source": "mdn-docs", "text": "\n".join(lines)[:5500]}
    except Exception as ex:
        return {"ok": False, "source": "mdn-docs", "text": f"MDN lookup failed: {ex}"}


_TOOL_DEFS: dict[str, dict[str, Any]] = {
    "microsoft-learn": {
        "name": "docs_ms_learn",
        "description": "Query Microsoft Learn live MCP for Windows Server, AD, GPO, PowerShell, Entra ID, Intune, Azure, C#/.NET, and Excel VBA.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (e.g. 'Get-WinEvent FilterHashtable PowerShell')"},
                "mode": {"type": "string", "enum": ["search", "fetch"], "default": "search"},
                "url": {"type": "string", "description": "Optional learn.microsoft.com URL when mode='fetch'"},
            },
            "required": ["query"],
        },
    },
    "ietf-rfc": {
        "name": "docs_ietf_rfc",
        "description": "Search IETF RFCs or read an RFC number/section (DNS, BGP, OSPF, TLS, HTTP, IPsec, SMTP/SPF/DKIM/DMARC).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Topic search or RFC number (e.g. 'RFC 9110' or 'DMARC')"},
                "rfc_number": {"type": "integer", "description": "Optional exact RFC number"},
                "section_query": {"type": "string", "description": "Optional keyword/heading inside the RFC"},
            },
            "required": ["query"],
        },
    },
    "apple-docs": {
        "name": "docs_apple",
        "description": "Look up Apple Developer / macOS framework & security documentation (developer.apple.com).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Framework or keyword (e.g. 'security', 'systemconfiguration', 'foundation/process')"},
                "framework_path": {"type": "string", "description": "Optional exact path under documentation/"},
            },
            "required": ["query"],
        },
    },
    "context7": {
        "name": "docs_context7",
        "description": "Retrieve version-specific docs via Context7 (Docker, Traefik, Nginx, Linux tools, Python/PHP/C++ libraries).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "library": {"type": "string", "description": "Library or tool name (e.g. 'docker', 'nginx', 'traefik', 'fastapi')"},
                "query": {"type": "string", "description": "Specific configuration, API, or feature question"},
            },
            "required": ["library", "query"],
        },
    },
    "tldr-docs": {
        "name": "docs_tldr",
        "description": "Look up concise CLI usage examples from official TLDR Pages (linux, osx, windows, common; cached offline).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "CLI command (e.g. 'systemctl', 'ip', 'rsync', 'diskutil', 'launchctl', 'openssl')"},
                "platform_os": {"type": "string", "default": "auto", "description": "Optional OS hint: linux, osx, windows, common, auto"},
            },
            "required": ["command"],
        },
    },
    "cve-intel": {
        "name": "docs_cve_intel",
        "description": "Query unified NIST NVD 2.0 + CISA KEV + FIRST EPSS + CWE/MITRE ATT&CK threat intelligence by CVE ID or keyword.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "CVE ID (e.g. 'CVE-2024-3094') or product/keyword"},
                "max_results": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    "wordpress-docs": {
        "name": "docs_wordpress",
        "description": "Query WordPress Developer Reference (functions, hooks, classes, methods, blocks, REST API).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "WordPress function, hook, or class (e.g. 'wp_enqueue_script', 'init')"},
                "kind": {"type": "string", "enum": ["all", "function", "hook", "class", "method"], "default": "all"},
            },
            "required": ["query"],
        },
    },
    "python-docs": {
        "name": "docs_python",
        "description": "Search Python 3 Official Documentation (stdlib modules, functions, classes, exceptions via docs.python.org).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Python module or symbol (e.g. 'pathlib.Path', 'subprocess.Popen', 'sqlite3')"},
                "fetch_top": {"type": "boolean", "default": True},
            },
            "required": ["query"],
        },
    },
    "php-docs": {
        "name": "docs_php",
        "description": "Look up PHP 8.x functions, classes, SPL, and PDO directly from the PHP Official Manual (php.net).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "PHP function or class name (e.g. 'array_map', 'pdo', 'preg_match')"},
            },
            "required": ["query"],
        },
    },
    "linux-archwiki": {
        "name": "docs_linux_wiki",
        "description": "Search ArchWiki for authoritative Linux sysadmin documentation (systemd, nftables, WireGuard, SSH, Nginx, LVM).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Linux topic (e.g. 'systemd', 'WireGuard', 'nftables', 'OpenSSH')"},
                "fetch_top": {"type": "boolean", "default": True},
            },
            "required": ["query"],
        },
    },
    "mdn-docs": {
        "name": "docs_mdn",
        "description": "Search MDN Web Docs for HTML, CSS, JavaScript, DOM, HTTP headers, CORS, CSP, and Web APIs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Web topic or header (e.g. 'Content-Security-Policy', 'CSS Grid', 'fetch')"},
                "max_results": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
}

ALL_DOCS_TOOL_NAMES: tuple[str, ...] = tuple(v["name"] for v in _TOOL_DEFS.values())


def get_enabled_tools(
    registry_path: Path | None = None,
    *,
    project_type: str = "",
) -> list[dict[str, Any]]:
    """Return MCP tools filtered by Data\\mcp_docs_registry.json enabled flags (and optional project_type)."""
    doc = load_docs_registry(registry_path, create_if_missing=True)
    servers = doc.get("mcpServers") or {}
    pt_filter = (project_type or os.environ.get("DOCS_HUB_PROJECT_TYPE") or "").strip().lower()
    out: list[dict[str, Any]] = []
    for sid, tdef in _TOOL_DEFS.items():
        cfg = servers.get(sid)
        if not isinstance(cfg, dict) or not bool(cfg.get("enabled", True)):
            continue
        if pt_filter:
            pts = [str(x).strip().lower() for x in (cfg.get("project_types") or [])]
            if pts and pt_filter not in pts:
                continue
        out.append(tdef)
    return out


def dispatch_tool_call(
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    registry_path: Path | None = None,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute a docs-hub MCP tool with registry enable-check and full fault isolation."""
    args = dict(arguments or {})
    doc = load_docs_registry(registry_path, create_if_missing=True)
    servers = doc.get("mcpServers") or {}
    sid = next((k for k, v in _TOOL_DEFS.items() if v["name"] == tool_name), "")
    if not sid:
        return {"ok": False, "source": "docs-hub", "text": f"Unknown tool: {tool_name}"}
    cfg = servers.get(sid) if isinstance(servers.get(sid), dict) else {}
    if not bool(cfg.get("enabled", True)):
        return {"ok": False, "source": sid, "text": f"Documentation source '{sid}' is disabled in mcp_docs_registry.json."}

    try:
        if tool_name == "docs_ms_learn":
            return query_microsoft_learn(str(args.get("query") or ""), mode=str(args.get("mode") or "search"), url=str(args.get("url") or ""))
        if tool_name == "docs_ietf_rfc":
            rnum = int(args["rfc_number"]) if args.get("rfc_number") is not None else None
            return query_ietf_rfc(str(args.get("query") or ""), rfc_number=rnum, section_query=str(args.get("section_query") or ""), cache_dir=cache_dir)
        if tool_name == "docs_apple":
            return query_apple_docs(str(args.get("query") or ""), framework_path=str(args.get("framework_path") or ""))
        if tool_name == "docs_context7":
            return query_context7(str(args.get("library") or ""), str(args.get("query") or ""))
        if tool_name == "docs_tldr":
            return query_tldr(str(args.get("command") or ""), platform_os=str(args.get("platform_os") or "auto"), cache_dir=cache_dir)
        if tool_name == "docs_cve_intel":
            return query_cve_intel(str(args.get("query") or ""), max_results=int(args.get("max_results") or 5), cache_dir=cache_dir)
        if tool_name == "docs_wordpress":
            return query_wordpress_docs(str(args.get("query") or ""), kind=str(args.get("kind") or "all"))
        if tool_name == "docs_python":
            return query_python_docs(str(args.get("query") or ""), fetch_top=bool(args.get("fetch_top", True)), cache_dir=cache_dir)
        if tool_name == "docs_php":
            return query_php_docs(str(args.get("query") or ""))
        if tool_name == "docs_linux_wiki":
            return query_archwiki(str(args.get("query") or ""), fetch_top=bool(args.get("fetch_top", True)))
        if tool_name == "docs_mdn":
            return query_mdn_docs(str(args.get("query") or ""), max_results=int(args.get("max_results") or 5))
    except Exception as ex:
        return {"ok": False, "source": sid, "text": f"Tool '{tool_name}' failed safely: {ex}"}
    return {"ok": False, "source": sid, "text": f"Unhandled tool: {tool_name}"}


def register_portable_docs_mcp(portable_root: Path, data_dir: Path | None = None) -> Path:
    """Register portable 'docs-hub' MCP server in isolated cline_mcp_settings.json & seed Data\\mcp_docs_registry.json."""
    import storage as _hp

    root = Path(portable_root).resolve()
    load_docs_registry(root / "Data" / "mcp_docs_registry.json", create_if_missing=True)
    base = data_dir if data_dir is not None else _hp.get_portable_cline_data_dir(root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {}
    if mcp_path.is_file():
        try:
            doc = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {}
    servers = doc.setdefault("mcpServers", {})
    existing = servers.get("docs-hub") if isinstance(servers.get("docs-hub"), dict) else {}
    web_on = any(
        k in servers and isinstance(servers[k], dict) and not servers[k].get("disabled", True)
        for k in ("web-search", "duckduckgo", "searxng")
    )
    was_disabled = bool(existing.get("disabled", not web_on))
    py_exe = _hp.find_portable_python(root) or sys.executable
    script_path = _hp.get_bin_dir() / "mcp.py"
    if getattr(sys, "frozen", False) and script_path.is_file():
        perm_script = base.parent / "mcp.py"
        try:
            perm_script.parent.mkdir(parents=True, exist_ok=True)
            perm_script.write_bytes(script_path.read_bytes())
            script_path = perm_script
        except Exception:
            pass
    elif not script_path.is_file():
        script_path = root / "bin" / "mcp.py"
    servers["docs-hub"] = {
        "command": py_exe,
        "args": [str(script_path), "--mode", "docs"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)},
        "disabled": was_disabled,
        "autoApprove": list(ALL_DOCS_TOOL_NAMES),
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _docs_serve_mcp_stdio() -> int:
    """Pure-stdlib JSON-RPC 2.0 MCP stdio server (newline-delimited JSON)."""
    return serve_stdio(
        MCPServerConfig(server_name="ai-primer-agent-docs-hub", strict_methods=False),
        get_enabled_tools,
        dispatch_tool_call,
    )


# ===========================================================================
# Remote Operations MCP (absorbed from hub_remote_ops.py)
# ===========================================================================

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import storage as _hp
import storage as vault

_NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

DEFAULT_PROTOCOL_PORTS: dict[str, int] = {
    "local": 0, "ssh": 22, "ssh-dpapi": 22, "ssh-key": 22,
    "winrm": 5985, "winrm-https": 5986, "powershell": 5985,
    "rdp": 3389, "http": 80, "https": 443,
}

_DESTRUCTIVE_RE = re.compile(
    r"(?i)\b(?:rm\s+-rf|del\s+/[sqf]|rmdir\s+/s|remove-item\s+.*-recurse|format\s+[a-z]:|"
    r"mkfs\.|dd\s+if=|shutdown\b|reboot\b|restart-computer|stop-computer|"
    r"drop\s+database|drop\s+table|truncate\s+table|ufw\s+disable|iptables\s+-F)\b"
)


def is_localhost(host: str) -> bool:
    return (host or "").strip().lower() in ("", "localhost", "127.0.0.1", "::1", ".")


def resolve_port(protocol: str, port: int | str | None = None) -> int:
    try:
        p = int(str(port or "0").strip())
        if p > 0:
            return p
    except ValueError:
        pass
    return int(DEFAULT_PROTOCOL_PORTS.get((protocol or "local").strip().lower(), 22))


def is_windows_os(os_type: str) -> bool:
    return "win" in (os_type or "").strip().lower()


def _audit_remote(action: str, detail: dict[str, Any], result: str = "OK", app_root: Path | None = None) -> None:
    try:
        import storage as _hlog

        root = Path(app_root) if app_root else _hp.get_app_root()
        ldir = root / "Logs"
        safe = {k: (vault.redact_secrets(v) if isinstance(v, str) else v) for k, v in (detail or {}).items()}
        st = "ok" if str(result or "").strip().upper() == "OK" else "error"
        _hlog.log_event("remote_ops", str(action or "remote"), status=st, details={"result": result, **safe}, log_dir=ldir)
    except Exception:
        pass


def test_remote_connectivity(
    host: str, *, protocol: str = "local", port: int | str | None = None,
    os_type: str = "", timeout: float = 2.5,
) -> dict[str, Any]:
    """Fast non-destructive TCP reachability probe (instant OK for localhost)."""
    h, proto = (host or "").strip(), (protocol or "local").strip().lower()
    eff_port = resolve_port(proto, port)
    if is_localhost(h) or proto == "local":
        return {"ok": True, "host": h or "127.0.0.1", "protocol": "local", "port": 0, "latency_ms": 0, "summary": "Localhost ready."}
    t0 = time.perf_counter()
    try:
        with socket.create_connection((h, eff_port), timeout=max(0.5, float(timeout))):
            ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "host": h, "protocol": proto, "port": eff_port, "latency_ms": ms, "summary": f"Reachable: {h}:{eff_port} ({proto}, {ms} ms)."}
    except OSError as ex:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": False, "host": h, "protocol": proto, "port": eff_port, "latency_ms": ms, "summary": f"Unreachable: {h}:{eff_port} ({proto}) — {ex}"}


def find_ssh_exe(app_root: Path | None = None) -> str:
    root = Path(app_root) if app_root else _hp.get_app_root()
    cand = _hp.resolve_software_path(Path("OpenSSH") / "ssh.exe", root)
    if cand.is_file():
        return str(cand)
    sys_ssh = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
    if sys_ssh.is_file():
        return str(sys_ssh)
    return shutil.which("ssh") or "ssh"


def open_remote_session(
    host: str, *, os_type: str = "", protocol: str = "local", port: int | str | None = None,
    kind: str = "auto", user: str = "", app_root: Path | None = None,
) -> tuple[bool, str]:
    """Launch an interactive external session (RDP mstsc.exe, PowerShell WinRM, SSH+Bash, or local shell)."""
    h, proto, k = (host or "").strip(), (protocol or "local").strip().lower(), (kind or "auto").strip().lower()
    eff_port = resolve_port(proto, port)

    if k == "rdp" or proto == "rdp":
        if is_localhost(h):
            return False, "Remote Desktop is for remote computers (not localhost)."
        if not IS_WINDOWS:
            return False, "Native mstsc.exe Remote Desktop requires Windows."
        rdp_target = f"{h}:{eff_port}" if eff_port and eff_port != 3389 else h
        try:
            with _hp.isolated_child_dll_dir():
                subprocess.Popen(["mstsc.exe", f"/v:{rdp_target}"])
            _audit_remote("open_rdp", {"host": h, "port": eff_port}, "OK", app_root=app_root)
            return True, f"Launched Remote Desktop (mstsc.exe) for {rdp_target}."
        except Exception as ex:
            return False, f"Failed to launch Remote Desktop: {ex}"

    if is_localhost(h) or proto == "local":
        cmd = ["powershell.exe", "-NoProfile"] if IS_WINDOWS else [shutil.which("bash") or "/bin/sh"]
        try:
            kw: dict[str, Any] = {"creationflags": _NEW_CONSOLE} if IS_WINDOWS else {}
            with _hp.isolated_child_dll_dir():
                subprocess.Popen(cmd, **kw)
            return True, "Opened local terminal session."
        except Exception as ex:
            return False, f"Failed to open local terminal: {ex}"

    use_winrm = (k in ("powershell", "winrm")) or (
        k == "auto" and (proto in ("winrm", "winrm-https", "powershell") or (is_windows_os(os_type) and proto not in ("ssh", "ssh-dpapi", "ssh-key")))
    )
    if use_winrm and IS_WINDOWS:
        safe_h = h.replace("'", "''")
        ps_cmd = f"Enter-PSSession -ComputerName '{safe_h}'"
        if eff_port and eff_port not in (5985, 5986):
            ps_cmd += f" -Port {eff_port}"
        if proto == "winrm-https" or eff_port == 5986:
            ps_cmd += " -UseSSL"
        try:
            with _hp.isolated_child_dll_dir():
                subprocess.Popen(["powershell.exe", "-NoProfile", "-NoExit", "-Command", ps_cmd], creationflags=_NEW_CONSOLE)
            _audit_remote("open_winrm", {"host": h, "port": eff_port}, "OK", app_root=app_root)
            return True, f"Opened PowerShell Remoting session to {h}."
        except Exception as ex:
            return False, f"Failed to open PowerShell Remoting session: {ex}"

    ssh_exe = find_ssh_exe(app_root)
    target_spec = f"{user}@{h}" if user else h
    ssh_args = [ssh_exe, "-o", "ConnectTimeout=10"]
    if eff_port and eff_port != 22:
        ssh_args.extend(["-p", str(eff_port)])
    ssh_args.append(target_spec)
    try:
        kw = {"creationflags": _NEW_CONSOLE} if IS_WINDOWS else {}
        with _hp.isolated_child_dll_dir():
            subprocess.Popen(ssh_args, **kw)
        _audit_remote("open_ssh", {"host": h, "port": eff_port}, "OK", app_root=app_root)
        return True, f"Opened SSH terminal session to {h}:{eff_port}."
    except Exception as ex:
        return False, f"Failed to open SSH terminal session: {ex}"


def _make_dpapi_ssh_askpass_env(
    host: str, port: int, protocol: str, *, app_root: Path | None = None, vault_path: Path | None = None,
) -> tuple[dict[str, str] | None, Path | None]:
    """Create a zero-plaintext-secret SSH_ASKPASS wrapper backed directly by Data\\vault.dpapi."""
    import tempfile
    root = Path(app_root) if app_root else _hp.get_app_root()
    py_exe = _hp.find_portable_python(root)
    script = root / "bin" / "mcp.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "mcp.py"
    if not script.is_file():
        return None, None
    vpath = Path(vault_path) if vault_path else vault.default_vault_path()
    suffix = ".cmd" if IS_WINDOWS else ".sh"
    fd, tmp_name = tempfile.mkstemp(prefix="ai_primer_askpass_", suffix=suffix)
    os.close(fd)
    helper = Path(tmp_name)
    if IS_WINDOWS:
        helper.write_text(f'@echo off\r\n"{py_exe}" -u "{script}" --ssh-askpass %*\r\n', encoding="ascii")
    else:
        helper.write_text(f'#!/usr/bin/env sh\nexec "{py_exe}" -u "{script}" --ssh-askpass "$@"\n', encoding="utf-8")
        os.chmod(helper, 0o700)
    vault.tighten_file_acl(helper)
    env = _hp.clean_subprocess_env()
    env.update({
        "SSH_ASKPASS": str(helper), "SSH_ASKPASS_REQUIRE": "force", "DISPLAY": "1",
        "AI_PRIMER_ASKPASS_HOST": str(host), "AI_PRIMER_ASKPASS_PORT": str(int(port or 0)),
        "AI_PRIMER_ASKPASS_PROTO": str(protocol), "AI_PRIMER_VAULT_PATH": str(vpath),
    })
    return env, helper


def _run_ssh_askpass_mode(prompt_args: list[str]) -> int:
    """OpenSSH SSH_ASKPASS callback: decrypt password strictly from DPAPI vault; refuse host-key prompts."""
    ptxt = " ".join(prompt_args).lower()
    if any(k in ptxt for k in ("continue connecting", "fingerprint", "(yes/no")):
        return 1
    h = os.environ.get("AI_PRIMER_ASKPASS_HOST", "")
    p = os.environ.get("AI_PRIMER_ASKPASS_PORT", "22")
    pr = os.environ.get("AI_PRIMER_ASKPASS_PROTO", "ssh-dpapi")
    vp = os.environ.get("AI_PRIMER_VAULT_PATH", "")
    cred = vault.get_target_credential(h, p, pr, vault_path=(Path(vp) if vp else None))
    pw = str(cred.get("password") or "")
    if not pw:
        return 1
    sys.stdout.write(pw + "\n")
    sys.stdout.flush()
    return 0


def run_remote_command(
    host: str, command: str, *, os_type: str = "", protocol: str = "ssh-dpapi",
    port: int | str | None = None, user: str = "", timeout: float = 30.0,
    readonly: bool = True, app_root: Path | None = None, vault_path: Path | None = None,
) -> dict[str, Any]:
    """Execute a command locally or remotely via SSH+Bash or PowerShell/WinRM (DPAPI vault auth, zero plaintext CLI)."""
    cmd_txt = (command or "").strip()
    if not cmd_txt:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Empty command."}
    if readonly and _DESTRUCTIVE_RE.search(cmd_txt):
        _audit_remote("remote_exec_blocked", {"host": host, "cmd": cmd_txt[:120]}, "Blocked", app_root=app_root)
        return {"ok": False, "returncode": -2, "stdout": "", "stderr": "Blocked by read-only guardrail. Pass readonly=false only after user approval."}

    h, proto = (host or "").strip(), (protocol or "local").strip().lower()
    eff_port = resolve_port(proto, port)
    cred = vault.get_target_credential(h, eff_port, proto, vault_path=vault_path) if not (is_localhost(h) or proto == "local") else {}
    eff_user = (user or str(cred.get("user") or "")).strip()
    eff_pw = str(cred.get("password") or "")
    eff_key = str(cred.get("key_path") or "").strip()
    stdin_payload: str | None = None
    proc_env: dict[str, str] | None = None
    askpass_helper: Path | None = None

    if is_localhost(h) or proto == "local":
        argv = (["powershell.exe", "-NoProfile", "-Command", cmd_txt] if IS_WINDOWS else ["bash", "-lc", cmd_txt])
    elif proto in ("winrm", "winrm-https", "powershell") or (is_windows_os(os_type) and proto not in ("ssh", "ssh-dpapi", "ssh-key")):
        safe_h = h.replace("'", "''")
        ssl_arg = " -UseSSL" if (proto == "winrm-https" or eff_port == 5986) else ""
        port_arg = f" -Port {eff_port}" if eff_port and eff_port not in (5985, 5986) else ""
        if eff_user and eff_pw and str(cred.get("auth_mode") or "password") != "sso":
            safe_u = eff_user.replace("'", "''")
            ps_script = (
                "$pw = [Console]::In.ReadLine() | ConvertTo-SecureString -AsPlainText -Force; "
                f"$cred = New-Object System.Management.Automation.PSCredential('{safe_u}', $pw); "
                f"Invoke-Command -ComputerName '{safe_h}'{port_arg}{ssl_arg} -Credential $cred -ScriptBlock {{ {cmd_txt} }}"
            )
            stdin_payload = eff_pw + "\n"
        else:
            ps_script = f"Invoke-Command -ComputerName '{safe_h}'{port_arg}{ssl_arg} -ScriptBlock {{ {cmd_txt} }}"
        argv = ["powershell.exe", "-NoProfile", "-Command", ps_script]
    else:
        ssh_exe = find_ssh_exe(app_root)
        target_spec = f"{eff_user}@{h}" if eff_user else h
        use_dpapi_pw = bool(eff_pw and str(cred.get("auth_mode") or "password") == "password")
        argv = [ssh_exe, "-o", ("BatchMode=no" if use_dpapi_pw else "BatchMode=yes"), "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new"]
        if eff_key and Path(eff_key).is_file():
            argv.extend(["-i", eff_key])
        if eff_port and eff_port != 22:
            argv.extend(["-p", str(eff_port)])
        argv.extend([target_spec, cmd_txt])
        if use_dpapi_pw:
            proc_env, askpass_helper = _make_dpapi_ssh_askpass_env(h, eff_port, proto, app_root=app_root, vault_path=vault_path)

    try:
        with _hp.isolated_child_dll_dir():
            run_kw: dict[str, Any] = {
                "env": proc_env, "capture_output": True, "text": True,
                "encoding": "utf-8", "errors": "replace",
                "timeout": max(2.0, float(timeout)), "creationflags": _NO_WIN,
            }
            if stdin_payload is not None:
                run_kw["input"] = stdin_payload
            else:
                run_kw["stdin"] = subprocess.DEVNULL
            proc = subprocess.run(argv, **run_kw)
        out = vault.redact_secrets((proc.stdout or "").strip())[:16000]
        err = vault.redact_secrets((proc.stderr or "").strip())[:4000]
        ok = proc.returncode == 0
        if not ok and ("permission denied" in err.lower() or "access is denied" in err.lower()) and not cred.get("has_credential"):
            err = (err + " — Save encrypted login credentials via 'Login Credentials...' on Workspace Details.").strip()
        _audit_remote("remote_exec", {"host": h or "localhost", "protocol": proto, "rc": proc.returncode}, "OK" if ok else "Failed", app_root=app_root)
        return {"ok": ok, "returncode": int(proc.returncode), "stdout": out, "stderr": err}
    except subprocess.TimeoutExpired:
        _audit_remote("remote_exec", {"host": h or "localhost", "protocol": proto, "error": "timeout"}, "Timeout", app_root=app_root)
        return {"ok": False, "returncode": -3, "stdout": "", "stderr": f"Command timed out after {timeout}s."}
    except Exception as ex:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": vault.redact_secrets(str(ex))}
    finally:
        if askpass_helper is not None:
            try:
                askpass_helper.unlink(missing_ok=True)
            except OSError:
                pass


def find_scp_exe(app_root: Path | None = None) -> str:
    root = Path(app_root) if app_root else _hp.get_app_root()
    cand = _hp.resolve_software_path(Path("OpenSSH") / "scp.exe", root)
    if cand.is_file():
        return str(cand)
    sys_scp = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "scp.exe"
    if sys_scp.is_file():
        return str(sys_scp)
    return shutil.which("scp") or "scp"


def transfer_remote_file(
    host: str,
    local_path: str,
    remote_path: str,
    *,
    direction: str = "upload",
    port: int | str | None = None,
    user: str = "",
    recursive: bool = False,
    timeout: float = 60.0,
    app_root: Path | None = None,
    vault_path: Path | None = None,
) -> dict[str, Any]:
    """Transfer files to/from a remote Linux/macOS host via native OpenSSH scp.exe (DPAPI vault auth, audited)."""
    h = (host or "").strip()
    lpath, rpath = (local_path or "").strip(), (remote_path or "").strip()
    dir_norm = (direction or "upload").strip().lower()
    if not h or is_localhost(h):
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Remote host is required for SCP file transfer."}
    if not lpath or not rpath or dir_norm not in ("upload", "download"):
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Valid local_path, remote_path, and direction ('upload'|'download') are required."}
    if dir_norm == "upload" and not Path(lpath).exists():
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": f"Local source path does not exist: {lpath}"}
    eff_port = resolve_port("ssh", port)
    cred = vault.get_target_credential(h, eff_port, "ssh-dpapi", vault_path=vault_path)
    eff_user = (user or str(cred.get("user") or "")).strip()
    eff_pw = str(cred.get("password") or "")
    eff_key = str(cred.get("key_path") or "").strip()
    use_dpapi_pw = bool(eff_pw and str(cred.get("auth_mode") or "password") == "password")
    scp_exe = find_scp_exe(app_root)
    target_spec = f"{eff_user}@{h}" if eff_user else h
    argv = [scp_exe, "-o", ("BatchMode=no" if use_dpapi_pw else "BatchMode=yes"), "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new"]
    if eff_key and Path(eff_key).is_file():
        argv.extend(["-i", eff_key])
    if eff_port and eff_port != 22:
        argv.extend(["-P", str(eff_port)])
    if recursive:
        argv.append("-r")
    remote_arg = f"{target_spec}:{rpath}"
    argv.extend([lpath, remote_arg] if dir_norm == "upload" else [remote_arg, lpath])
    proc_env: dict[str, str] | None = None
    askpass_helper: Path | None = None
    if use_dpapi_pw:
        proc_env, askpass_helper = _make_dpapi_ssh_askpass_env(h, eff_port, "ssh-dpapi", app_root=app_root, vault_path=vault_path)
    try:
        with _hp.isolated_child_dll_dir():
            proc = subprocess.run(
                argv, env=proc_env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=max(5.0, float(timeout)), creationflags=_NO_WIN,
            )
        ok = proc.returncode == 0
        out = vault.redact_secrets((proc.stdout or "").strip())[:4000]
        err = vault.redact_secrets((proc.stderr or "").strip())[:4000]
        _audit_remote("remote_transfer", {"host": h, "direction": dir_norm, "rc": proc.returncode}, "OK" if ok else "Failed", app_root=app_root)
        return {"ok": ok, "returncode": int(proc.returncode), "direction": dir_norm, "stdout": out, "stderr": err}
    except subprocess.TimeoutExpired:
        _audit_remote("remote_transfer", {"host": h, "direction": dir_norm, "error": "timeout"}, "Timeout", app_root=app_root)
        return {"ok": False, "returncode": -3, "stdout": "", "stderr": f"SCP transfer timed out after {timeout}s."}
    except Exception as ex:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": vault.redact_secrets(str(ex))}
    finally:
        if askpass_helper is not None:
            try:
                askpass_helper.unlink(missing_ok=True)
            except OSError:
                pass


def _safe_tmux_session(session: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "_", (session or "ai-primer").strip())[:40]
    return clean or "ai-primer"


def tmux_send_command(
    host: str,
    command: str,
    *,
    session: str = "ai-primer",
    port: int | str | None = None,
    user: str = "",
    readonly: bool = True,
    wait_sec: float = 0.8,
    timeout: float = 25.0,
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Send a live command into the shared side-by-side Linux tmux session and return recent pane output."""
    cmd_txt = (command or "").strip()
    if not cmd_txt:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Empty command."}
    if readonly and _DESTRUCTIVE_RE.search(cmd_txt):
        _audit_remote("remote_tmux_blocked", {"host": host, "cmd": cmd_txt[:120]}, "Blocked", app_root=app_root)
        return {"ok": False, "returncode": -2, "stdout": "", "stderr": "Blocked by read-only guardrail. Pass readonly=false only after user approval."}
    sess = _safe_tmux_session(session)
    sq_cmd = cmd_txt.replace("'", "'\"'\"'")
    sleep_s = max(0.1, min(5.0, float(wait_sec or 0.8)))
    bash_script = (
        f"command -v tmux >/dev/null 2>&1 || {{ echo 'TMUX_MISSING: install tmux on target for shared side-by-side console'; exit 127; }}; "
        f"tmux has-session -t '{sess}' 2>/dev/null || tmux new-session -d -s '{sess}'; "
        f"tmux send-keys -t '{sess}' -l -- '{sq_cmd}'; tmux send-keys -t '{sess}' C-m; "
        f"sleep {sleep_s:.2f}; tmux capture-pane -t '{sess}' -p -S -80"
    )
    return run_remote_command(
        host, bash_script, os_type="Linux", protocol="ssh-dpapi",
        port=port, user=user, timeout=timeout, readonly=False, app_root=app_root,
    )


def tmux_capture_pane(
    host: str,
    *,
    session: str = "ai-primer",
    lines: int = 120,
    port: int | str | None = None,
    user: str = "",
    timeout: float = 15.0,
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Read the latest live screen output from the shared side-by-side Linux tmux session."""
    sess = _safe_tmux_session(session)
    n_lines = max(20, min(500, int(lines or 120)))
    bash_script = (
        f"command -v tmux >/dev/null 2>&1 || {{ echo 'TMUX_MISSING'; exit 127; }}; "
        f"tmux has-session -t '{sess}' 2>/dev/null || {{ echo 'TMUX_NO_SESSION:{sess}'; exit 0; }}; "
        f"tmux capture-pane -t '{sess}' -p -S -{n_lines}"
    )
    return run_remote_command(
        host, bash_script, os_type="Linux", protocol="ssh-dpapi",
        port=port, user=user, timeout=timeout, readonly=True, app_root=app_root,
    )


def _remote_mcp_tools_spec() -> list[dict[str, Any]]:
    return [
        {
            "name": "remote_list_workspaces",
            "description": "List configured AI Primer Agent Workspaces (host, OS, protocol, port, services — zero credentials).",
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "remote_test_connection",
            "description": "Test TCP reachability for a remote host/workspace over SSH (:22), WinRM (:5985/:5986), RDP (:3389), or custom port.",
            "inputSchema": {
                "type": "object",
                "properties": {"host": {"type": "string"}, "protocol": {"type": "string", "default": "ssh-dpapi"}, "port": {"type": "integer", "default": 0}},
                "required": ["host"],
            },
        },
        {
            "name": "remote_exec_command",
            "description": "Execute a command on localhost or remote Windows (PowerShell/WinRM), Linux/macOS/Network Device (SSH+Bash). Read-only guarded by default.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "host": {"type": "string"}, "command": {"type": "string"},
                    "os_type": {"type": "string", "default": ""}, "protocol": {"type": "string", "default": "ssh-dpapi"},
                    "port": {"type": "integer", "default": 0}, "user": {"type": "string", "default": ""},
                    "readonly": {"type": "boolean", "default": True}, "timeout": {"type": "number", "default": 30},
                },
                "required": ["host", "command"],
            },
        },
        {
            "name": "remote_open_desktop",
            "description": "Launch an external interactive Remote Desktop (mstsc.exe), SSH, or PowerShell session window for a target.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "host": {"type": "string"}, "kind": {"type": "string", "enum": ["rdp", "ssh", "powershell", "auto"], "default": "rdp"},
                    "os_type": {"type": "string", "default": ""}, "port": {"type": "integer", "default": 0},
                },
                "required": ["host"],
            },
        },
        {
            "name": "remote_transfer_file",
            "description": "Upload or download files/folders over native OpenSSH SCP to/from a Linux/macOS Workspace (audited, zero plaintext credentials).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "host": {"type": "string"}, "local_path": {"type": "string"}, "remote_path": {"type": "string"},
                    "direction": {"type": "string", "enum": ["upload", "download"], "default": "upload"},
                    "port": {"type": "integer", "default": 0}, "user": {"type": "string", "default": ""},
                    "recursive": {"type": "boolean", "default": False}, "timeout": {"type": "number", "default": 60},
                },
                "required": ["host", "local_path", "remote_path"],
            },
        },
        {
            "name": "remote_tmux_send",
            "description": "Send a command into the shared side-by-side Linux tmux terminal session ('ai-primer') so both user and Cline see live execution concurrently (read-only guarded by default).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "host": {"type": "string"}, "command": {"type": "string"},
                    "session": {"type": "string", "default": "ai-primer"},
                    "port": {"type": "integer", "default": 0}, "user": {"type": "string", "default": ""},
                    "readonly": {"type": "boolean", "default": True}, "wait_sec": {"type": "number", "default": 0.8},
                },
                "required": ["host", "command"],
            },
        },
        {
            "name": "remote_tmux_capture",
            "description": "Read the latest visible output from the shared side-by-side Linux tmux session ('ai-primer') to inspect what the user or Open Interpreter just ran.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "host": {"type": "string"}, "session": {"type": "string", "default": "ai-primer"},
                    "lines": {"type": "integer", "default": 120}, "port": {"type": "integer", "default": 0},
                    "user": {"type": "string", "default": ""},
                },
                "required": ["host"],
            },
        },
    ]


def dispatch_remote_mcp_tool(name: str, args: dict[str, Any], *, db_path: Path | None = None, app_root: Path | None = None) -> dict[str, Any]:
    import storage as db
    a = args or {}
    if name == "remote_list_workspaces":
        rows = db.list_targets(db_path=db_path)
        clean = [
            {k: r.get(k) for k in ("id", "name", "short_name", "target_type", "host", "port", "protocol", "os_type", "service_app", "uri_or_path")}
            for r in rows if str(r.get("status") or "").lower() not in ("deleted", "removed")
        ]
        return {"ok": True, "text": json.dumps(clean, indent=2)}
    if name == "remote_test_connection":
        res = test_remote_connectivity(str(a.get("host") or ""), protocol=str(a.get("protocol") or "ssh-dpapi"), port=a.get("port"))
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    if name == "remote_exec_command":
        res = run_remote_command(
            str(a.get("host") or ""), str(a.get("command") or ""),
            os_type=str(a.get("os_type") or ""), protocol=str(a.get("protocol") or "ssh-dpapi"),
            port=a.get("port"), user=str(a.get("user") or ""),
            timeout=float(a.get("timeout") or 30.0), readonly=bool(a.get("readonly", True)),
            app_root=app_root,
        )
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    if name == "remote_open_desktop":
        ok, msg = open_remote_session(
            str(a.get("host") or ""), os_type=str(a.get("os_type") or ""),
            port=a.get("port"), kind=str(a.get("kind") or "rdp"), app_root=app_root,
        )
        return {"ok": ok, "text": msg}
    if name == "remote_transfer_file":
        res = transfer_remote_file(
            str(a.get("host") or ""), str(a.get("local_path") or ""), str(a.get("remote_path") or ""),
            direction=str(a.get("direction") or "upload"), port=a.get("port"), user=str(a.get("user") or ""),
            recursive=bool(a.get("recursive", False)), timeout=float(a.get("timeout") or 60.0), app_root=app_root,
        )
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    if name == "remote_tmux_send":
        res = tmux_send_command(
            str(a.get("host") or ""), str(a.get("command") or ""),
            session=str(a.get("session") or "ai-primer"), port=a.get("port"), user=str(a.get("user") or ""),
            readonly=bool(a.get("readonly", True)), wait_sec=float(a.get("wait_sec") or 0.8), app_root=app_root,
        )
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    if name == "remote_tmux_capture":
        res = tmux_capture_pane(
            str(a.get("host") or ""), session=str(a.get("session") or "ai-primer"),
            lines=int(a.get("lines") or 120), port=a.get("port"), user=str(a.get("user") or ""), app_root=app_root,
        )
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    return {"ok": False, "text": f"Unknown tool: {name}"}


def register_portable_remote_ops_mcp(portable_root: Path, *, data_dir: Path | None = None) -> Path:
    """Register pure-stdlib remote-ops MCP in isolated Software\\Cline\\data\\settings\\cline_mcp_settings.json."""
    root = Path(portable_root)
    base = Path(data_dir) if data_dir is not None else _hp.get_portable_cline_data_dir(root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = json.loads(mcp_path.read_text(encoding="utf-8-sig")) if mcp_path.is_file() else {}
    except Exception:
        doc = {}
    servers = doc.setdefault("mcpServers", {})
    py_exe = _hp.find_portable_python(root)
    script = root / "bin" / "mcp.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "mcp.py"
    servers["remote-ops"] = {
        "command": py_exe, "args": ["-u", str(script), "--mode", "remote"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)}, "disabled": False,
        "autoApprove": ["remote_list_workspaces", "remote_test_connection"],
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _remote_run_mcp_stdio() -> None:
    serve_stdio(
        MCPServerConfig(server_name="ai-primer-agent-remote-ops"),
        _remote_mcp_tools_spec,
        dispatch_remote_mcp_tool,
    )


# ===========================================================================
# Open Interpreter Bridge MCP (absorbed from hub_open_interpreter.py)
# ===========================================================================

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

import storage as _hp
import storage as vault


_DESTRUCTIVE_PROMPT_RE = re.compile(
    r"(?i)\b(?:delete\s+all|rm\s+-rf|format\s+drive|wipe\s+disk|drop\s+database|shutdown\s+server|disable\s+firewall)\b"
)


def _toml_str(value: str) -> str:
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def _audit_oi(action: str, detail: dict[str, Any], result: str = "OK", app_root: Path | None = None) -> None:
    try:
        import storage as _hlog

        root = Path(app_root) if app_root else _hp.get_app_root()
        ldir = root / "Logs"
        safe = {k: (vault.redact_secrets(v) if isinstance(v, str) else v) for k, v in (detail or {}).items()}
        st = "ok" if str(result or "").strip().upper() == "OK" else "error"
        _hlog.log_event("open_interpreter", str(action or "oi"), status=st, details={"result": result, **safe}, log_dir=ldir)
    except Exception:
        pass


def find_local_open_interpreter() -> str:
    """Locate local native Open Interpreter binary (`interpreter.exe` / `interpreter`)."""
    candidates: list[Path] = []
    if IS_WINDOWS:
        la = os.environ.get("LOCALAPPDATA", "")
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        if la:
            candidates.append(Path(la) / "Programs" / "Open Interpreter" / "bin" / "interpreter.exe")
        candidates.extend([
            Path(pf) / "Open Interpreter" / "bin" / "interpreter.exe",
            Path(pf86) / "Open Interpreter" / "bin" / "interpreter.exe",
            Path.home() / ".local" / "bin" / "interpreter.exe",
            Path.home() / ".openinterpreter" / "bin" / "interpreter.exe",
        ])
    else:
        candidates.extend([
            Path.home() / ".local" / "bin" / "interpreter",
            Path("/opt/homebrew/bin/interpreter"),
            Path("/usr/local/bin/interpreter"),
            Path("/usr/bin/interpreter"),
        ])
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return shutil.which("interpreter") or shutil.which("open-interpreter") or ""


def default_local_oi_config_dir() -> Path:
    return Path.home() / ".openinterpreter"


def get_deploy_scripts_dir(app_root: Path | None = None) -> Path:
    root = Path(app_root) if app_root else _hp.get_app_root()
    cand = root / "SysAdmin" / "OpenInterpreter"
    if cand.is_dir():
        return cand
    return _hp.get_bundle_root() / "SysAdmin" / "OpenInterpreter"


def read_oi_config(config_dir: str | Path) -> dict[str, Any]:
    """Read-only parse of an Open Interpreter instance's config.toml (as-is adoption, redacted)."""
    cfg = Path(config_dir) / "config.toml"
    if not cfg.is_file():
        return {"found": False, "path": str(cfg), "llm": None}
    try:
        data = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))
    except (tomllib.TOMLDecodeError, OSError):
        return {"found": False, "path": str(cfg), "llm": None}
    prov_id = str(data.get("model_provider") or "network_ollama")
    prov = (data.get("model_providers") or {}).get(prov_id) or {}
    llm = {
        "provider": prov_id,
        "model": str(data.get("model") or ""),
        "base_url": vault.redact_secrets(str(prov.get("base_url") or "")),
        "wire_api": str(prov.get("wire_api") or "chat"),
        "name": str(prov.get("name") or prov_id),
    }
    return {"found": True, "path": str(cfg), "llm": llm}


def build_oi_config_toml(llm: dict[str, Any], *, instructions: str = "", sandbox: str = "") -> str:
    """Build a minimal secret-free Open Interpreter config.toml for fresh deployments."""
    prov = str(llm.get("provider") or "network_ollama")
    lines = [
        f'model_provider = "{_toml_str(prov)}"',
        f'model = "{_toml_str(str(llm.get("model") or ""))}"',
    ]
    if instructions:
        lines.append(f'instructions = "{_toml_str(instructions)}"')
    lines.extend([
        "suppress_unstable_features_warning = true", "",
        f"[model_providers.{prov}]",
        f'name = "{_toml_str(str(llm.get("name") or prov))}"',
        f'base_url = "{_toml_str(str(llm.get("base_url") or ""))}"',
        f'wire_api = "{_toml_str(str(llm.get("wire_api") or "chat"))}"', "",
    ])
    if sandbox:
        lines.extend(["[windows]", f'sandbox = "{_toml_str(sandbox)}"', ""])
    return "\n".join(lines).rstrip() + "\n"


def set_oi_instance_llm(config_dir: str | Path, llm: dict[str, Any], *, backup: bool = True) -> Path:
    """Surgically update only LLM keys in config.toml, preserving [tui]/[projects]/[windows] byte-for-byte."""
    cfg = Path(config_dir) / "config.toml"
    if not cfg.is_file():
        raise FileNotFoundError(f"Open Interpreter config.toml not found: {cfg}")
    text = cfg.read_text(encoding="utf-8-sig")
    prov = str(llm.get("provider") or "network_ollama")
    text, _ = re.subn(r'(?m)^model_provider\s*=\s*"[^"]*"', lambda _m: f'model_provider = "{_toml_str(prov)}"', text, count=1)
    text, _ = re.subn(r'(?m)^model\s*=\s*"[^"]*"', lambda _m: f'model = "{_toml_str(str(llm.get("model") or ""))}"', text, count=1)
    repl = [f"[model_providers.{prov}]", f'name = "{_toml_str(str(llm.get("name") or prov))}"']
    if llm.get("base_url"):
        repl.append(f'base_url = "{_toml_str(str(llm["base_url"]))}"')
    repl.append(f'wire_api = "{_toml_str(str(llm.get("wire_api") or "chat"))}"')
    sec_re = rf"(?ms)^\[model_providers\.{re.escape(prov)}\][^\[]*"
    text, n = re.subn(sec_re, lambda _m: "\n".join(repl) + "\n\n", text, count=1)
    if not n:
        text = text.rstrip() + "\n\n" + "\n".join(repl) + "\n"
    if backup:
        bak = cfg.with_suffix(cfg.suffix + ".bak")
        if not bak.exists():
            shutil.copy2(cfg, bak)
    tmp = cfg.with_suffix(cfg.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, cfg)
    return cfg


def probe_oi_workspace(
    host: str = "localhost", *, os_type: str = "", protocol: str = "local",
    port: int | str | None = None, user: str = "", config_dir: str = "",
    app_root: Path | None = None, vault_path: Path | None = None,
    include_version: bool = True,
) -> dict[str, Any]:
    """Read-only check whether Open Interpreter is already installed & configured on localhost or a remote Workspace."""
    if is_localhost(host) or (protocol or "").strip().lower() == "local":
        exe = find_local_open_interpreter()
        cdir = Path(config_dir) if config_dir else default_local_oi_config_dir()
        cfg = read_oi_config(cdir)
        ver = ""
        if exe and include_version:
            try:
                with _hp.isolated_child_dll_dir():
                    vp = subprocess.run([exe, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=4.0, creationflags=_NO_WIN)
                if vp.returncode == 0:
                    ver = (vp.stdout or vp.stderr or "").strip().splitlines()[0][:100]
            except Exception:
                ver = ""
        installed = bool(exe)
        ok = installed and bool(cfg["found"])
        mdl = (cfg.get("llm") or {}).get("model") or ""
        if ok:
            summary = f"Open Interpreter already installed & ready ({mdl or 'configured'})" + (f" [{ver}]" if ver else "")
        elif installed:
            summary = f"Open Interpreter already installed ({ver or Path(exe).name}) — LLM config not set yet"
        else:
            summary = f"Open Interpreter not installed locally (config={'OK' if cfg['found'] else 'missing'})"
        return {
            "ok": ok, "host": "localhost", "installed": installed, "binary": exe, "version": ver,
            "config_found": bool(cfg["found"]), "llm": cfg.get("llm"), "summary": summary,
        }
    if is_windows_os(os_type):
        probe_cmd = (
            "$b = @(\"$env:LOCALAPPDATA\\Programs\\Open Interpreter\\bin\\interpreter.exe\", \"$env:ProgramFiles\\Open Interpreter\\bin\\interpreter.exe\") | Where-Object { Test-Path $_ } | Select-Object -First 1; "
            "if (-not $b) { $gc = Get-Command interpreter -ErrorAction SilentlyContinue; if ($gc) { $b = $gc.Source } }; "
            "$cfg = Test-Path \"$env:USERPROFILE\\.openinterpreter\\config.toml\"; "
            "if ($b) { $v = (& $b --version 2>$null | Select-Object -First 1); Write-Output \"INSTALLED|$v|$cfg|$b\" } else { Write-Output \"MISSING||$cfg|\" }"
        )
    else:
        probe_cmd = (
            'PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"; '
            'B=$(command -v interpreter || command -v open-interpreter || true); '
            'CFG=false; [ -f "$HOME/.openinterpreter/config.toml" ] && CFG=true; '
            'if [ -n "$B" ]; then V=$("$B" --version 2>/dev/null | head -n 1); echo "INSTALLED|$V|$CFG|$B"; else echo "MISSING||$CFG|"; fi'
        )
    res = run_remote_command(
        host, probe_cmd, os_type=os_type, protocol=protocol, port=port, user=user,
        readonly=True, timeout=15.0, app_root=app_root, vault_path=vault_path,
    )
    raw_out = (res.get("stdout") or "").strip()
    installed, ver, cfg_ok, bin_p = False, "", False, ""
    for ln in raw_out.splitlines():
        if ln.startswith("INSTALLED|") or ln.startswith("MISSING|"):
            parts = ln.split("|")
            installed = parts[0] == "INSTALLED"
            ver = (parts[1] if len(parts) > 1 else "").strip()[:100]
            cfg_ok = (parts[2] if len(parts) > 2 else "").strip().lower() == "true"
            bin_p = (parts[3] if len(parts) > 3 else "").strip()
            break
    else:
        installed = bool(res["ok"]) and bool(raw_out) and "MISSING" not in raw_out
        ver = raw_out[:120]
    err_s = (res.get("stderr") or "").strip()[:240]
    auth_req = (not res["ok"]) and any(k in err_s.lower() for k in ("permission denied", "access is denied", "login credentials", "authentication"))
    if installed:
        summary = f"Open Interpreter already installed on {host}" + (f" ({ver})" if ver else "") + (" — configured" if cfg_ok else " — needs LLM config")
    elif auth_req:
        summary = f"Login credentials required to check {host} — click 'Login Credentials...' (DPAPI)."
    elif not res["ok"]:
        summary = f"Could not reach {host}: {err_s or 'connection failed'}"
    else:
        summary = f"Open Interpreter not installed on {host}"
    return {
        "ok": installed, "host": host, "installed": installed, "binary": bin_p,
        "version": ver, "config_found": cfg_ok, "auth_required": auth_req,
        "error": err_s, "summary": summary,
    }


def talk_to_open_interpreter(
    prompt: str, *, host: str = "localhost", os_type: str = "", protocol: str = "local",
    port: int | str | None = None, user: str = "", readonly: bool = True,
    timeout: float = 90.0, local_bin: str = "", app_root: Path | None = None,
) -> dict[str, Any]:
    """Cline <-> Open Interpreter bridge: execute a prompt non-interactively via `interpreter exec` on localhost or a remote Workspace."""
    p_txt = (prompt or "").strip()
    if not p_txt:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Empty prompt."}
    if readonly and _DESTRUCTIVE_PROMPT_RE.search(p_txt):
        _audit_oi("oi_talk_blocked", {"host": host or "localhost", "prompt": p_txt[:120]}, "Blocked", app_root=app_root)
        return {"ok": False, "returncode": -2, "stdout": "", "stderr": "Blocked by read-only guardrail. Pass readonly=false only after user confirmation."}

    eff_prompt = (f"[READ-ONLY MODE: inspect/report only; do not modify files or system state] {p_txt}" if readonly else p_txt)

    if is_localhost(host) or (protocol or "").strip().lower() == "local":
        exe = local_bin or find_local_open_interpreter()
        if not exe:
            return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Local Open Interpreter binary (interpreter.exe) not found."}
        try:
            with _hp.isolated_child_dll_dir():
                proc = subprocess.run(
                    [exe, "exec", eff_prompt], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=max(5.0, float(timeout)), creationflags=_NO_WIN,
                )
            out = vault.redact_secrets((proc.stdout or "").strip())[:16000]
            err = vault.redact_secrets((proc.stderr or "").strip())[:4000]
            ok = proc.returncode == 0
            _audit_oi("oi_talk_local", {"host": "localhost", "rc": proc.returncode, "readonly": readonly}, "OK" if ok else "Failed", app_root=app_root)
            return {"ok": ok, "returncode": int(proc.returncode), "stdout": out, "stderr": err}
        except subprocess.TimeoutExpired:
            return {"ok": False, "returncode": -3, "stdout": "", "stderr": f"Open Interpreter timed out after {timeout}s."}
        except Exception as ex:
            return {"ok": False, "returncode": -1, "stdout": "", "stderr": vault.redact_secrets(str(ex))}

    if is_windows_os(os_type) or (protocol or "").strip().lower() in ("winrm", "winrm-https", "powershell"):
        safe_p = eff_prompt.replace("'", "''")
        rem_cmd = f'& "$env:LOCALAPPDATA\\Programs\\Open Interpreter\\bin\\interpreter.exe" exec \'{safe_p}\''
    else:
        rem_cmd = f"interpreter exec {shlex.quote(eff_prompt)}"
    res = run_remote_command(
        host, rem_cmd, os_type=os_type, protocol=protocol, port=port, user=user,
        timeout=timeout, readonly=readonly, app_root=app_root,
    )
    _audit_oi("oi_talk_remote", {"host": host, "protocol": protocol, "rc": res.get("returncode"), "readonly": readonly}, "OK" if res.get("ok") else "Failed", app_root=app_root)
    return res


def resolve_oi_deploy_script(os_type: str, app_root: Path | None = None) -> Path:
    """Return the OS-appropriate Open Interpreter deploy script under SysAdmin\\OpenInterpreter\\."""
    base = get_deploy_scripts_dir(app_root)
    osl = (os_type or "").strip().lower()
    if "win" in osl:
        return base / "windows" / "deploy_open_interpreter.ps1"
    if any(k in osl for k in ("mac", "darwin", "osx")):
        return base / "macos" / "deploy_open_interpreter.sh"
    return base / "linux" / "deploy_open_interpreter.sh"


def _deploy_oi_local(
    script: Path, eff_os: str, is_win: bool, model: str, base_url: str,
    prov: str, pname: str, repair: bool, timeout: float, app_root: Path | None,
) -> dict[str, Any]:
    if IS_WINDOWS and is_win:
        argv = [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
            "-Model", model, "-BaseUrl", base_url, "-Provider", prov, "-ProviderName", pname,
        ] + (["-Repair"] if repair else [])
    else:
        argv = [
            "bash", str(script), "--model", model, "--base-url", base_url,
            "--provider", prov, "--provider-name", pname,
        ] + (["--repair"] if repair else [])
    try:
        with _hp.isolated_child_dll_dir():
            proc = subprocess.run(
                argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=max(15.0, float(timeout)), creationflags=_NO_WIN,
            )
        ok = proc.returncode == 0
        _audit_oi("oi_deploy_local", {"host": "localhost", "model": model, "rc": proc.returncode}, "OK" if ok else "Failed", app_root=app_root)
        return {
            "ok": ok, "host": "localhost", "os_type": eff_os, "protocol": "local", "script": str(script),
            "stdout": vault.redact_secrets((proc.stdout or "").strip())[:12000],
            "stderr": vault.redact_secrets((proc.stderr or "").strip())[:4000],
            "summary": f"Local Open Interpreter deploy {'succeeded' if ok else 'failed'}.",
        }
    except Exception as ex:
        return {"ok": False, "host": "localhost", "os_type": eff_os, "protocol": "local", "script": str(script), "stdout": "", "stderr": vault.redact_secrets(str(ex)), "summary": f"Local deploy error: {ex}"}


def _deploy_oi_remote(
    h: str, script: Path, eff_os: str, is_win: bool, proto: str, port: int | str | None, user: str,
    model: str, base_url: str, prov: str, pname: str, repair: bool, timeout: float, app_root: Path | None,
    vault_path: Path | None = None,
) -> dict[str, Any]:
    if is_win and proto in ("winrm", "winrm-https", "powershell"):
        import base64
        b64 = base64.b64encode(script.read_text(encoding="utf-8-sig").encode("utf-8")).decode("ascii")
        sq = lambda s: s.replace("'", "''")
        rem_ps = (
            f"$t=Join-Path $env:TEMP 'deploy_oi.ps1';"
            f"[IO.File]::WriteAllBytes($t,[Convert]::FromBase64String('{b64}'));"
            f"try{{& $t -Model '{sq(model)}' -BaseUrl '{sq(base_url)}' -Provider '{sq(prov)}' -ProviderName '{sq(pname)}'{' -Repair' if repair else ''}}}"
            f"finally{{Remove-Item -LiteralPath $t -Force -ErrorAction SilentlyContinue}}"
        )
        res = run_remote_command(h, rem_ps, os_type=eff_os, protocol=proto, port=port, user=user, timeout=timeout, readonly=False, app_root=app_root, vault_path=vault_path)
        _audit_oi("oi_deploy_remote", {"host": h, "os": eff_os, "protocol": proto, "rc": res.get("returncode")}, "OK" if res.get("ok") else "Failed", app_root=app_root)
        return {"ok": bool(res.get("ok")), "host": h, "os_type": eff_os, "protocol": proto, "script": str(script), "stdout": str(res.get("stdout") or ""), "stderr": str(res.get("stderr") or ""), "summary": f"Remote Windows Open Interpreter deploy on '{h}' {'succeeded' if res.get('ok') else 'failed'}."}

    remote_tmp = "/tmp/deploy_open_interpreter.sh"
    up = transfer_remote_file(h, str(script), remote_tmp, direction="upload", port=port, user=user, timeout=min(60.0, float(timeout)), app_root=app_root, vault_path=vault_path)
    if not up.get("ok"):
        _audit_oi("oi_deploy_remote_upload", {"host": h, "os": eff_os, "rc": up.get("returncode")}, "Failed", app_root=app_root)
        return {"ok": False, "host": h, "os_type": eff_os, "protocol": proto, "script": str(script), "stdout": str(up.get("stdout") or ""), "stderr": str(up.get("stderr") or ""), "summary": f"Failed to upload deploy script to '{h}' via SCP: {up.get('stderr') or 'connection error'}"}
    run_cmd = f"chmod +x {remote_tmp} && {remote_tmp} --model {shlex.quote(model)} --base-url {shlex.quote(base_url)} --provider {shlex.quote(prov)} --provider-name {shlex.quote(pname)}{' --repair' if repair else ''}; rc=$?; rm -f {remote_tmp}; exit $rc"
    res = run_remote_command(h, run_cmd, os_type=eff_os, protocol=proto, port=port, user=user, timeout=timeout, readonly=False, app_root=app_root, vault_path=vault_path)
    _audit_oi("oi_deploy_remote", {"host": h, "os": eff_os, "protocol": proto, "rc": res.get("returncode")}, "OK" if res.get("ok") else "Failed", app_root=app_root)
    return {"ok": bool(res.get("ok")), "host": h, "os_type": eff_os, "protocol": proto, "script": str(script), "stdout": str(res.get("stdout") or ""), "stderr": str(res.get("stderr") or ""), "summary": f"Remote {eff_os} Open Interpreter deploy on '{h}' {'succeeded' if res.get('ok') else 'failed'}."}


def deploy_oi_to_workspace(
    host: str = "localhost", *, os_type: str = "", protocol: str = "local",
    port: int | str | None = None, user: str = "", model: str = "qwen3:32b-q4_K_M",
    base_url: str = "http://127.0.0.1:11434/v1", provider: str = "network_ollama",
    provider_name: str = "Network Ollama", repair: bool = False, dry_run: bool = False,
    timeout: float = 120.0, app_root: Path | None = None, vault_path: Path | None = None,
) -> dict[str, Any]:
    """Deploy/configure Open Interpreter on localhost or a remote Windows/Linux/macOS Workspace."""
    h = (host or "localhost").strip() or "localhost"
    is_local = is_localhost(h) or (protocol or "").strip().lower() == "local"
    eff_os = (os_type or ("Windows 11" if (is_local and IS_WINDOWS) else "Linux")).strip()
    import workspace as _hte
    if not _hte.supports_open_interpreter(eff_os):
        return {
            "ok": False, "host": h, "os_type": eff_os, "protocol": (protocol or "local").strip().lower(), "dry_run": dry_run,
            "summary": f"Open Interpreter deployment is only supported on Windows 11, macOS, and Linux Servers/Workstations (not '{eff_os}').",
            "stdout": "", "stderr": "Unsupported target OS/device for Open Interpreter.",
        }
    is_win = is_windows_os(eff_os)
    proto = "local" if is_local else (protocol or ("winrm" if is_win else "ssh-dpapi")).strip().lower()
    if not is_local and proto not in ("ssh", "ssh-dpapi", "ssh-key", "winrm", "winrm-https", "powershell"):
        return {
            "ok": False, "host": h, "os_type": eff_os, "protocol": proto, "dry_run": dry_run,
            "summary": f"Cannot deploy Open Interpreter over '{proto}'. Add an SSH (Linux/macOS) or WinRM (Windows) connection first.",
            "stdout": "", "stderr": "Unsupported deploy protocol.",
        }
    script = resolve_oi_deploy_script(eff_os, app_root)
    if not script.is_file():
        return {"ok": False, "host": h, "os_type": eff_os, "protocol": proto, "dry_run": dry_run, "summary": f"Deploy script not found: {script}", "stdout": "", "stderr": "Missing deploy script."}
    eff_model = (model or "qwen3:32b-q4_K_M").strip()
    eff_url = (base_url or "http://127.0.0.1:11434/v1").strip()
    eff_prov = re.sub(r"[^A-Za-z0-9_.-]+", "_", (provider or "network_ollama").strip()) or "network_ollama"
    eff_pname = (provider_name or eff_prov).strip()
    eff_port = resolve_port(proto, port)
    plan_steps = (
        [f"Run local '{script.name}' with model '{eff_model}' ({eff_url})."] if is_local else (
            [f"Run '{script.name}' on Windows target '{h}' via {proto.upper()} (:{eff_port}) for '{eff_model}' -> {eff_url}."] if is_win else [
                f"Upload '{script.name}' to '{h}:/tmp/deploy_open_interpreter.sh' via SCP (:{eff_port}).",
                f"Execute '/tmp/deploy_open_interpreter.sh --model {eff_model} --base-url {eff_url} --provider {eff_prov}' via SSH and clean up.",
            ]
        )
    )
    if dry_run:
        return {"ok": True, "host": h, "os_type": eff_os, "protocol": proto, "dry_run": True, "script": str(script), "plan": plan_steps, "summary": f"[Dry Run] Ready to deploy Open Interpreter to '{h}' ({eff_os}) via {proto.upper()} using {script.name}.", "stdout": "\n".join(plan_steps), "stderr": ""}
    if is_local:
        return _deploy_oi_local(script, eff_os, is_win, eff_model, eff_url, eff_prov, eff_pname, repair, timeout, app_root)
    return _deploy_oi_remote(h, script, eff_os, is_win, proto, port, user, eff_model, eff_url, eff_prov, eff_pname, repair, timeout, app_root, vault_path=vault_path)


def _oi_mcp_tools_spec() -> list[dict[str, Any]]:
    return [
        {"name": "oi_list_instances", "description": "List local Open Interpreter status plus registered Workspaces.", "inputSchema": {"type": "object", "properties": {}}},
        {
            "name": "oi_probe_instance",
            "description": "Check Open Interpreter installation/config on localhost or a remote Workspace (read-only).",
            "inputSchema": {"type": "object", "properties": {"host": {"type": "string", "default": "localhost"}, "os_type": {"type": "string", "default": ""}, "protocol": {"type": "string", "default": "local"}, "port": {"type": "integer", "default": 0}}},
        },
        {
            "name": "oi_configure_llm",
            "description": "Surgically update LLM provider/model/base_url in a local Open Interpreter config.toml (.bak backup, zero API keys).",
            "inputSchema": {"type": "object", "properties": {"provider": {"type": "string", "default": "network_ollama"}, "model": {"type": "string"}, "base_url": {"type": "string"}, "name": {"type": "string", "default": ""}, "config_dir": {"type": "string", "default": ""}}, "required": ["model"]},
        },
        {
            "name": "oi_talk",
            "description": "Talk from Cline to a local or remote Open Interpreter instance via `interpreter exec`.",
            "inputSchema": {"type": "object", "properties": {"prompt": {"type": "string"}, "host": {"type": "string", "default": "localhost"}, "os_type": {"type": "string", "default": ""}, "protocol": {"type": "string", "default": "local"}, "port": {"type": "integer", "default": 0}, "user": {"type": "string", "default": ""}, "readonly": {"type": "boolean", "default": True}, "timeout": {"type": "number", "default": 90}}, "required": ["prompt"]},
        },
        {
            "name": "oi_deploy_workspace",
            "description": "Deploy/configure Open Interpreter onto localhost or a remote Windows/Linux/macOS server or workstation (supports dry_run=true preview).",
            "inputSchema": {"type": "object", "properties": {"host": {"type": "string", "default": "localhost"}, "os_type": {"type": "string", "default": ""}, "protocol": {"type": "string", "default": "ssh-dpapi"}, "port": {"type": "integer", "default": 0}, "user": {"type": "string", "default": ""}, "model": {"type": "string", "default": ""}, "base_url": {"type": "string", "default": ""}, "provider": {"type": "string", "default": "network_ollama"}, "repair": {"type": "boolean", "default": False}, "dry_run": {"type": "boolean", "default": False}}, "required": ["host"]},
        },
    ]


def dispatch_oi_mcp_tool(name: str, args: dict[str, Any], *, db_path: Path | None = None, app_root: Path | None = None) -> dict[str, Any]:
    import storage as db
    a = args or {}
    if name == "oi_list_instances":
        ws = [{k: r.get(k) for k in ("id", "name", "short_name", "host", "os_type", "protocol", "port")} for r in db.list_targets(db_path=db_path) if str(r.get("status") or "").lower() not in ("deleted", "removed") and r.get("target_type") == "computer"]
        return {"ok": True, "text": json.dumps({"local": probe_oi_workspace("localhost", app_root=app_root), "workspaces": ws, "deploy_dir": str(get_deploy_scripts_dir(app_root))}, indent=2)}
    if name == "oi_probe_instance":
        res = probe_oi_workspace(str(a.get("host") or "localhost"), os_type=str(a.get("os_type") or ""), protocol=str(a.get("protocol") or "local"), port=a.get("port"), app_root=app_root)
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    if name == "oi_configure_llm":
        cdir = Path(str(a.get("config_dir") or "")) if a.get("config_dir") else default_local_oi_config_dir()
        llm = {"provider": str(a.get("provider") or "network_ollama"), "model": str(a.get("model") or ""), "base_url": str(a.get("base_url") or ""), "name": str(a.get("name") or a.get("provider") or "network_ollama")}
        try:
            p = set_oi_instance_llm(cdir, llm, backup=True)
            _audit_oi("oi_configure_llm", {"path": str(p), "model": llm["model"]}, "OK", app_root=app_root)
            return {"ok": True, "text": f"Updated Open Interpreter LLM in {p} -> {llm['model']}"}
        except Exception as ex:
            return {"ok": False, "text": str(ex)}
    if name == "oi_talk":
        res = talk_to_open_interpreter(str(a.get("prompt") or ""), host=str(a.get("host") or "localhost"), os_type=str(a.get("os_type") or ""), protocol=str(a.get("protocol") or "local"), port=a.get("port"), user=str(a.get("user") or ""), readonly=bool(a.get("readonly", True)), timeout=float(a.get("timeout") or 90.0), app_root=app_root)
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    if name == "oi_deploy_workspace":
        res = deploy_oi_to_workspace(
            str(a.get("host") or "localhost"), os_type=str(a.get("os_type") or ""),
            protocol=str(a.get("protocol") or "ssh-dpapi"), port=a.get("port"), user=str(a.get("user") or ""),
            model=str(a.get("model") or ""), base_url=str(a.get("base_url") or ""),
            provider=str(a.get("provider") or "network_ollama"), repair=bool(a.get("repair", False)),
            dry_run=bool(a.get("dry_run", False)), app_root=app_root,
        )
        return {"ok": bool(res["ok"]), "text": json.dumps(res, indent=2)}
    return {"ok": False, "text": f"Unknown tool: {name}"}


def register_portable_open_interpreter_mcp(portable_root: Path, *, data_dir: Path | None = None) -> Path:
    root = Path(portable_root)
    base = Path(data_dir) if data_dir is not None else _hp.get_portable_cline_data_dir(root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = json.loads(mcp_path.read_text(encoding="utf-8-sig")) if mcp_path.is_file() else {}
    except Exception:
        doc = {}
    servers = doc.setdefault("mcpServers", {})
    py_exe = _hp.find_portable_python(root)
    script = root / "bin" / "mcp.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "mcp.py"
    servers["open-interpreter"] = {
        "command": py_exe, "args": ["-u", str(script), "--mode", "oi"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)}, "disabled": False,
        "autoApprove": ["oi_list_instances", "oi_probe_instance"],
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _oi_run_mcp_stdio() -> None:
    serve_stdio(
        MCPServerConfig(server_name="ai-primer-agent-open-interpreter"),
        _oi_mcp_tools_spec,
        dispatch_oi_mcp_tool,
    )


# ===========================================================================
# Self-Repair Operations MCP (absorbed from hub_self_repair.py)
# ===========================================================================

import ast
import datetime as _dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import storage as hlog
import storage as _hp
import storage as vault

_STACK_FILE_RE = re.compile(r'File\s+"([^"]+\.py)",\s+line\s+(\d+)')
_BIN_PY_RE = re.compile(r"\b(hub_[a-z0-9_]+\.py|dev_hub\.py|sysadmin_backend\.py|build_exe\.ps1)\b", re.I)

LEARNED_REGRESSIONS_REL = Path("Data") / "self_repair_regressions.json"

READONLY_MCP_TOOLS: tuple[str, ...] = (
    "self_repair_list_issues",
    "self_repair_inspect_issue",
    "self_repair_diagnose_environment",
)

_ALLOWED_CALLABLE_PREFIXES: tuple[str, ...] = (
    "hub_backend.",
    
    "storage.",
    "app.",
    "ui_views.",
    "workspace.",
    "models.",
    
    "llm.",
    "cline.",
    
    
    "hub_db.",
    "mcp.",
)
_BLOCKED_CALLABLE_TOKENS: tuple[str, ...] = (
    "delete", "remove", "purge", "drop", "exec", "eval", "spawn", "start_",
    "stop_", "kill", "write", "save", "upsert", "set_", "rebuild", "register_",
    "sync_", "install", "uninstall", "run_remote", "subprocess", "system",
)


def _resolve_roots(app_root: Path | None = None) -> tuple[Path, Path]:
    if app_root is not None:
        wr = Path(app_root).resolve()
        ir = _hp.get_install_root() if _hp.is_shortcut_work_root(wr) else wr
        return wr, ir
    env_root = os.environ.get("AI_PRIMER_APP_ROOT", "").strip()
    if env_root:
        wr = Path(env_root).resolve()
        ir = _hp.get_install_root() if _hp.is_shortcut_work_root(wr) else wr
        return wr, ir
    return _hp.get_app_root(), _hp.get_install_root()


def _is_source_editable(install_root: Path) -> bool:
    return (install_root / "bin" / "app.py").is_file() and (install_root / "Scripts" / "build_exe.ps1").is_file()


def _golden_cases_path(install_root: Path) -> Path:
    for cand in (
        install_root / "tests" / "regression_cases.json",
        _hp.get_bundle_root() / "tests" / "regression_cases.json",
        _hp.get_tests_dir() / "regression_cases.json",
        install_root / "bin" / "regression_cases.json",
        _hp.get_bundle_root() / "bin" / "regression_cases.json",
    ):
        if cand.is_file():
            return cand
    return _hp.get_tests_dir() / "regression_cases.json"


def _learned_cases_paths(work_root: Path, install_root: Path) -> list[Path]:
    paths: list[Path] = []
    for base in (install_root, work_root):
        p = base / LEARNED_REGRESSIONS_REL
        if p not in paths:
            paths.append(p)
    return paths


def _read_cases_file(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = doc.get("cases", []) if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
        return [dict(c) for c in rows if isinstance(c, dict) and str(c.get("id") or "").strip()]
    except Exception:
        return []


def load_all_regression_cases(
    *,
    app_root: Path | None = None,
    include_golden: bool = True,
    include_learned: bool = True,
) -> list[dict[str, Any]]:
    """Load golden cases (bin/regression_cases.json) + learned self-repair cases."""
    work_root, install_root = _resolve_roots(app_root)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    sources: list[tuple[str, Path]] = []
    if include_golden:
        sources.append(("golden", _golden_cases_path(install_root)))
    if include_learned:
        for lp in _learned_cases_paths(work_root, install_root):
            sources.append(("learned", lp))
    for origin, path in sources:
        for c in _read_cases_file(path):
            cid = str(c.get("id") or "").strip()
            if not cid or cid in seen:
                continue
            seen.add(cid)
            rec = dict(c)
            rec.setdefault("_origin", origin)
            rec.setdefault("_source_path", str(path))
            out.append(rec)
    return out


def _as_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, (list, tuple)):
        return [str(x) for x in val if str(x)]
    s = str(val)
    return [s] if s else []


def _default_eval_slots() -> list[dict[str, Any]]:
    return [
        {"slot": 1, "name": "Local Workstation", "tier": "Local", "provider": "lmstudio", "model": "local-8b", "enabled": 1, "context_window": 32768},
        {"slot": 2, "name": "Dell-XEON", "tier": "LAN", "provider": "ollama", "model": "lan-32b", "enabled": 1, "context_window": 32768},
        {"slot": 3, "name": "Cloud Frontier", "tier": "Cloud", "provider": "gemini", "model": "gemini-2.5-pro", "enabled": 1, "context_window": 1000000},
    ]


def _resolve_whitelisted_callable(target: str):
    t = str(target or "").strip()
    if not any(t.startswith(p) for p in _ALLOWED_CALLABLE_PREFIXES):
        raise ValueError(f"Callable '{t}' is outside whitelisted hub_* modules")
    mod_name, _, fn_name = t.partition(".")
    if not fn_name or "." in fn_name or fn_name.startswith("_"):
        raise ValueError(f"Callable '{t}' must reference a public top-level function")
    low = fn_name.lower()
    if any(tok in low for tok in _BLOCKED_CALLABLE_TOKENS):
        raise ValueError(f"Callable '{t}' is not permitted in read-only declarative regression assertions")
    mod = __import__(mod_name)
    fn = getattr(mod, fn_name, None)
    if not callable(fn):
        raise ValueError(f"Callable '{t}' not found")
    return fn


def _eval_golden_kind(kind: str, cid: str, case: dict[str, Any]) -> tuple[str, str] | None:
    import workspace as bk

    if kind == "auto_select":
        prompt = str(case.get("prompt") or "")
        rep = case.get("prompt_repeat")
        if isinstance(rep, list) and len(rep) == 2:
            prompt = str(rep[0]) * int(rep[1])
        states = {int(k): (str(v), "") for k, v in (case.get("slot_states") or {}).items()}
        raw_ctx = case.get("live_ctx_map")
        ctx_map = {int(k): int(v) for k, v in raw_ctx.items()} if isinstance(raw_ctx, dict) else None
        min_ctx = (max(1, len(prompt) // 4) + (2500 if len(prompt) > 200 else 0)) if (case.get("is_cline") and ctx_map) else 0
        chosen, reason = bk.select_auto_llm(
            prompt, _default_eval_slots(), states,
            allow_local_classifier=False, min_context_tokens=min_ctx, live_ctx_map=ctx_map,
        )
        got_slot = int(chosen["slot"]) if isinstance(chosen, dict) and chosen.get("slot") is not None else None
        exp_slot = int(case["expected_slot"]) if case.get("expected_slot") is not None else None
        return ("Pass", f"{cid}: slot={got_slot}") if got_slot == exp_slot else ("Fail", f"{cid}: expected {exp_slot}, got {got_slot} ({reason})")

    if kind == "sanitize_alias":
        got, exp = bk.sanitize_alias(str(case.get("input") or "")), str(case.get("expected") or "")
        return ("Pass", f"{cid}: '{got}'") if got == exp else ("Fail", f"{cid}: expected '{exp}', got '{got}'")

    if kind == "format_cli_error":
        llm_ctx = case.get("llm") or {"name": "Dell-XEON", "provider": "ollama", "base_url": "http://192.168.0.16:11434"}
        got = bk.format_cli_error(str(case.get("raw") or ""), llm=llm_ctx)
        for needle in _as_list(case.get("must_contain")):
            if needle not in got:
                return "Fail", f"{cid}: missing '{needle}'"
        for bad in _as_list(case.get("must_not_contain")):
            if bad in got:
                return "Fail", f"{cid}: leaked '{bad}'"
        return "Pass", f"{cid}: error format ok"

    if kind == "sanitize_text":
        got = hlog.sanitize_text(str(case.get("input") or ""))
        for needle in _as_list(case.get("must_contain")):
            if needle not in got:
                return "Fail", f"{cid}: missing '{needle}'"
        for bad in _as_list(case.get("must_not_contain")):
            if bad in got:
                return "Fail", f"{cid}: leaked '{bad}'"
        return "Pass", f"{cid}: redaction ok"

    if kind == "prompt_intent":
        act, why = bk.classify_prompt_intent(str(case.get("prompt") or ""))
        if act != bool(case.get("expected_actionable")):
            return "Fail", f"{cid}: expected actionable={bool(case.get('expected_actionable'))}, got {act} ({why})"
        cap = bk.format_llm_response_caption(
            "Cline", slot={"slot": 1, "name": "Local Workstation", "model": "local-8b"}, is_actionable=act, mode="Plan",
        )
        for needle in _as_list(case.get("expect_caption_contains")):
            if needle not in cap:
                return "Fail", f"{cid}: caption missing '{needle}'"
        return "Pass", f"{cid}: actionable={act}"
    return None


def evaluate_regression_case(case: dict[str, Any], *, app_root: Path | None = None) -> tuple[str, str]:
    """Execute one declarative regression case safely and return ('Pass'|'Fail'|'N/A', detail)."""
    import workspace as bk
    import storage as db

    _work_root, install_root = _resolve_roots(app_root)
    cid = str(case.get("id") or "unnamed")
    kind = str(case.get("kind") or "").strip().lower()
    try:
        golden_res = _eval_golden_kind(kind, cid, case)
        if golden_res is not None:
            return golden_res

        if kind == "regex_file_assert":
            rel = str(case.get("path") or "").strip()
            if not rel:
                return "Fail", f"{cid}: missing 'path'"
            target = (install_root / rel).resolve()
            try:
                target.relative_to(install_root.resolve())
            except ValueError:
                return "Fail", f"{cid}: path escapes install_root"
            if not target.is_file():
                return ("N/A", f"{cid}: '{rel}' absent in frozen build") if not _is_source_editable(install_root) else ("Fail", f"{cid}: not found {rel}")
            txt = target.read_text(encoding="utf-8", errors="replace")
            for pat in _as_list(case.get("must_match")):
                if not re.search(pat, txt, re.M | re.S):
                    return "Fail", f"{cid}: pattern not found in {rel}: {pat[:80]}"
            for pat in _as_list(case.get("must_not_match")):
                if re.search(pat, txt, re.M | re.S):
                    return "Fail", f"{cid}: forbidden pattern matched in {rel}: {pat[:80]}"
            return "Pass", f"{cid}: regex ok ({rel})"

        if kind == "ast_syntax":
            rel = str(case.get("path") or "").strip()
            if rel:
                target = (install_root / rel).resolve()
                if not target.is_file():
                    return ("N/A", f"{cid}: '{rel}' absent in frozen build") if not _is_source_editable(install_root) else ("Fail", f"{cid}: not found {rel}")
                ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
                return "Pass", f"{cid}: AST ok ({rel})"
            py_files = sorted((install_root / "bin").glob("*.py"))
            if not py_files:
                return "N/A", f"{cid}: no .py files in frozen build"
            for pf in py_files:
                ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
            return "Pass", f"{cid}: {len(py_files)} Python files AST ok"

        if kind == "callable_assert":
            fn = _resolve_whitelisted_callable(str(case.get("callable") or ""))
            got = fn(*list(case.get("args") or []), **dict(case.get("kwargs") or {}))
            got_s = str(got)
            if "expected" in case and got != case["expected"]:
                return "Fail", f"{cid}: expected {case['expected']!r}, got {got!r}"
            if "expected_bool" in case and bool(got) != bool(case["expected_bool"]):
                return "Fail", f"{cid}: expected bool {bool(case['expected_bool'])}, got {got!r}"
            for needle in _as_list(case.get("must_contain")):
                if needle not in got_s:
                    return "Fail", f"{cid}: missing '{needle}'"
            for bad in _as_list(case.get("must_not_contain")):
                if bad in got_s:
                    return "Fail", f"{cid}: leaked '{bad}'"
            return "Pass", f"{cid}: callable assertion ok"

        if kind == "issue_redaction":
            with tempfile.TemporaryDirectory(prefix="sr_issue_") as td:
                tp = Path(td)
                pdir = tp / "ProjA"
                pdir.mkdir(parents=True, exist_ok=True)
                res = bk.record_auto_issue(
                    project_dir=pdir,
                    error_message=str(case.get("error_detail") or "Bearer secret_tok_999 failed"),
                    source=str(case.get("source") or "self_repair_test"),
                    project_name="ProjA",
                    db_path=tp / "Data" / "hub.db", log_dir=tp / "Logs", mirror_to_admin_root=False,
                )
                md = Path(res["md_path"]).read_text(encoding="utf-8")
                for bad in _as_list(case.get("must_not_contain") or ["secret_tok_999"]):
                    if bad in md:
                        return "Fail", f"{cid}: secret '{bad}' leaked in Issue task.md"
                rec_type = str((res.get("record") or {}).get("item_type") or "")
                if rec_type != "Issue":
                    return "Fail", f"{cid}: item_type={rec_type!r}"
            return "Pass", f"{cid}: auto-issue persistence & redaction ok"

        if kind == "db_integrity":
            with tempfile.TemporaryDirectory(prefix="sr_db_") as td:
                dbp = Path(td) / "hub.db"
                db.init_db(dbp)
                con = sqlite3.connect(str(dbp))
                try:
                    chk = con.execute("PRAGMA integrity_check").fetchone()
                    ok = bool(chk and str(chk[0]).lower() == "ok")
                finally:
                    con.close()
                return ("Pass", f"{cid}: SQLite ok") if ok else ("Fail", f"{cid}: integrity_check={chk}")

        return "Fail", f"{cid}: unsupported regression case kind '{kind}'"
    except Exception as ex:
        return "Fail", f"{cid}: {type(ex).__name__}: {ex}"


def run_declarative_regression_cases(
    *,
    app_root: Path | None = None,
    include_golden: bool = True,
    include_learned: bool = True,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Execute golden + learned regression cases and return structured counts + failures."""
    cases = load_all_regression_cases(app_root=app_root, include_golden=include_golden, include_learned=include_learned)
    if case_id:
        cases = [c for c in cases if str(c.get("id") or "") == str(case_id).strip()]
    results: list[dict[str, Any]] = []
    passed = failed = na = 0
    for c in cases:
        v, detail = evaluate_regression_case(c, app_root=app_root)
        if v == "Pass":
            passed += 1
        elif v == "N/A":
            na += 1
        else:
            failed += 1
        results.append({
            "id": str(c.get("id") or ""), "kind": str(c.get("kind") or ""),
            "origin": str(c.get("_origin") or ""), "issue_id": str(c.get("issue_id") or ""),
            "verdict": v, "detail": detail,
        })
    return {
        "total": len(cases), "passed": passed, "na": na, "failed": failed,
        "failures": [r for r in results if r["verdict"] == "Fail"], "results": results,
    }


def _upsert_case_into_file(path: Path, case_obj: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {"version": 1, "cases": []}
    else:
        doc = {"version": 1, "cases": []}
    if not isinstance(doc, dict):
        doc = {"version": 1, "cases": list(doc) if isinstance(doc, list) else []}
    cases = [c for c in (doc.get("cases") or []) if isinstance(c, dict)]
    cid = str(case_obj["id"])
    for idx, existing in enumerate(cases):
        if str(existing.get("id") or "") == cid:
            cases[idx] = case_obj
            break
    else:
        cases.append(case_obj)
    doc["version"] = int(doc.get("version") or 1)
    doc["cases"] = cases
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def add_regression_case(
    *,
    case_id: str,
    kind: str,
    spec: dict[str, Any],
    issue_id: str = "",
    title: str = "",
    target: str = "auto",
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Validate, secret-scrub, live-execute, and persist a new regression case for a fixed error."""
    cid = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(case_id or "").strip()).strip("_")
    k = str(kind or "").strip().lower()
    if not cid or not k:
        return {"ok": False, "error": "Both case_id and kind are required"}

    work_root, install_root = _resolve_roots(app_root)
    clean_spec = hlog.sanitize_value(dict(spec or {}))
    if not isinstance(clean_spec, dict):
        clean_spec = {}
    case_obj: dict[str, Any] = {
        "id": cid, "kind": k,
        "title": vault.redact_secrets(str(title or cid).strip()),
        "issue_id": str(issue_id or "").strip(),
        "added_at": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    for key, val in clean_spec.items():
        if key not in ("id", "kind", "_origin", "_source_path"):
            case_obj[key] = val

    # Mandatory proof: execute BEFORE writing; refuse to save a failing/broken regression test
    verdict, detail = evaluate_regression_case(case_obj, app_root=work_root)
    if verdict == "Fail":
        return {"ok": False, "verdict": verdict, "detail": detail, "error": f"Regression case failed validation: {detail}"}

    written: list[str] = []
    tgt = str(target or "auto").strip().lower()
    if tgt in ("auto", "learned", "both"):
        lp = work_root / LEARNED_REGRESSIONS_REL
        _upsert_case_into_file(lp, case_obj)
        written.append(str(lp))
        if install_root != work_root:
            ip = install_root / LEARNED_REGRESSIONS_REL
            _upsert_case_into_file(ip, case_obj)
            written.append(str(ip))
    if tgt in ("golden", "both") or (tgt == "auto" and _is_source_editable(install_root)):
        gp = install_root / "tests" / "regression_cases.json"
        if not gp.is_file():
            gp = install_root / "bin" / "regression_cases.json"
        if gp.is_file():
            _upsert_case_into_file(gp, case_obj)
            written.append(str(gp))
    try:
        hlog.log_event(
            "self_repair", "regression_case_added", "ok",
            {"case_id": cid, "kind": k, "issue_id": str(issue_id or ""), "verdict": verdict, "written": written},
            log_dir=_hp.get_logs_dir(work_root),
        )
    except Exception:
        pass
    return {"ok": True, "case_id": cid, "verdict": verdict, "detail": detail, "written_paths": written}


def _collect_db_paths(work_root: Path, install_root: Path) -> list[Path]:
    out: list[Path] = []
    for base in (install_root, work_root):
        p = base / "Data" / "hub.db"
        if p.is_file() and p not in out:
            out.append(p)
    return out


def list_issues(*, app_root: Path | None = None, status: str = "Open", limit: int = 30) -> list[dict[str, Any]]:
    """List Issue and Error Report rows across install_root and work_root databases."""
    import storage as db

    work_root, install_root = _resolve_roots(app_root)
    want_status = str(status or "").strip().lower()
    seen: set[str] = set()
    rows_out: list[dict[str, Any]] = []
    for dbp in _collect_db_paths(work_root, install_root):
        try:
            tasks = db.list_tasks(db_path=dbp)
        except Exception:
            continue
        for t in tasks:
            it = str(t.get("item_type") or "").strip()
            if it not in ("Issue", "Error Report"):
                continue
            st = str(t.get("status") or "Open").strip()
            if want_status and want_status != "all" and st.lower() != want_status:
                continue
            tdir = str(t.get("task_dir") or "").strip()
            dedup_key = tdir.lower() if tdir else f"{str(t.get('project_folder') or '').lower()}|{str(t.get('title') or '').lower()}"
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            rows_out.append({
                "id": t.get("id"), "item_type": it,
                "title": vault.redact_secrets(str(t.get("title") or "")),
                "status": st, "priority": str(t.get("priority") or "High"),
                "project_name": str(t.get("project_name") or ""),
                "project_folder": str(t.get("project_folder") or ""),
                "task_dir": tdir, "created_at": str(t.get("created_at") or ""),
                "actual_date": str(t.get("actual_date") or ""), "db_path": str(dbp),
            })
            if len(rows_out) >= max(1, int(limit or 30)):
                return rows_out
    return rows_out


def _find_issue(issue_ref: str, *, app_root: Path | None = None) -> dict[str, Any] | None:
    ref = str(issue_ref or "").strip()
    if not ref:
        return None
    all_rows = list_issues(app_root=app_root, status="all", limit=200)
    for r in all_rows:
        if r.get("task_dir"):
            try:
                if Path(r["task_dir"]).resolve() == Path(ref).resolve():
                    return r
            except Exception:
                pass
    if ref.isdigit():
        nid = int(ref)
        for r in all_rows:
            if r.get("id") == nid:
                return r
    low = ref.lower()
    for r in all_rows:
        if low in str(r.get("title") or "").lower() or low in str(r.get("task_dir") or "").lower():
            return r
    p = Path(ref)
    if p.is_dir() and ((p / "task.md").is_file() or (p / "task.json").is_file()):
        return {"id": None, "item_type": "Issue", "title": p.name, "status": "Open", "task_dir": str(p), "project_folder": str(p.parent.parent)}
    return None


def _tail_sanitized_logs(log_dir: Path, max_lines: int = 80) -> list[str]:
    if not log_dir.is_dir():
        return []
    logs = sorted(log_dir.glob("cline_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not logs:
        logs = sorted(log_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not logs:
        return []
    try:
        lines = logs[0].read_text(encoding="utf-8", errors="replace").splitlines()
        tail = lines[-max(10, min(300, int(max_lines or 80))):]
        return [vault.redact_secrets(hlog.sanitize_text(ln)) for ln in tail]
    except Exception:
        return []


def inspect_issue(issue_ref: str, *, app_root: Path | None = None, tail_log_lines: int = 80) -> dict[str, Any]:
    """Return full sanitized diagnostic bundle for an Issue (task.md, task.json, logs, stack hints, mode)."""
    work_root, install_root = _resolve_roots(app_root)
    rec = _find_issue(issue_ref, app_root=work_root)
    if not rec:
        return {"ok": False, "error": f"Issue not found: {issue_ref}"}
    tdir = Path(rec["task_dir"]) if rec.get("task_dir") else None
    md_text = vault.redact_secrets((tdir / "task.md").read_text(encoding="utf-8", errors="replace")) if (tdir and (tdir / "task.md").is_file()) else ""
    json_doc: dict[str, Any] = {}
    if tdir and (tdir / "task.json").is_file():
        try:
            json_doc = hlog.sanitize_value(json.loads((tdir / "task.json").read_text(encoding="utf-8-sig")))
        except Exception:
            json_doc = {}
    issue_logs = _tail_sanitized_logs(tdir / "Logs", tail_log_lines) if tdir else []
    proj_dir = Path(rec["project_folder"]) if rec.get("project_folder") else work_root
    proj_logs = _tail_sanitized_logs(proj_dir / "Logs", min(tail_log_lines, 60))
    combined = md_text + "\n" + "\n".join(issue_logs) + "\n" + "\n".join(proj_logs)
    return {
        "ok": True, "issue": rec,
        "workspace_mode": "source_editable" if _is_source_editable(install_root) else "frozen_runtime",
        "install_root": str(install_root), "work_root": str(work_root),
        "task_md": md_text[:12000], "task_json": json_doc,
        "stack_hints": [f"{Path(f).name}:{ln}" for f, ln in _STACK_FILE_RE.findall(combined)][:12],
        "mentioned_source_files": sorted({m.group(1) for m in _BIN_PY_RE.finditer(combined)}),
        "issue_log_tail": issue_logs, "project_log_tail": proj_logs,
    }


def diagnose_environment(*, app_root: Path | None = None) -> dict[str, Any]:
    """Run a fast, read-only health check across DB, LLM slots, LocalLLM, Cline, Logs & Regression Packs."""
    import storage as db
    import llm as pllm

    work_root, install_root = _resolve_roots(app_root)
    db_path = work_root / "Data" / "hub.db"
    db_ok, db_msg = False, "missing"
    if db_path.is_file():
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                chk = con.execute("PRAGMA integrity_check").fetchone()
                db_ok = bool(chk and str(chk[0]).lower() == "ok")
                db_msg = str(chk[0]) if chk else "unknown"
            finally:
                con.close()
        except Exception as ex:
            db_msg = str(ex)
    slots: list[dict[str, Any]] = []
    try:
        slots = [
            {k: s.get(k) for k in ("slot", "name", "tier", "provider", "model", "enabled", "base_url")}
            for s in db.get_llm_slots(db_path=db_path)
        ]
    except Exception:
        pass
    try:
        pllm_info: dict[str, Any] = {"dir": str(pllm.portable_llm_dir(work_root)), "models_count": len(pllm.list_local_models(work_root))}
    except Exception as ex:
        pllm_info = {"error": str(ex)}
    golden_n = len(load_all_regression_cases(app_root=work_root, include_golden=True, include_learned=False))
    learned_n = len(load_all_regression_cases(app_root=work_root, include_golden=False, include_learned=True))
    recent_errs = [
        ln for ln in _tail_sanitized_logs(_hp.get_logs_dir(work_root), 120)
        if any(tok in ln.lower() for tok in ("error", "fail", "exception", "traceback", "auto_issue_created"))
    ][-20:]
    return {
        "ok": True,
        "workspace_mode": "source_editable" if _is_source_editable(install_root) else "frozen_runtime",
        "work_root": str(work_root), "install_root": str(install_root),
        "is_shortcut_workspace": _hp.is_shortcut_work_root(work_root),
        "python_exe": _hp.find_portable_python(work_root), "node_exe": _hp.find_portable_node(work_root),
        "cline_data_dir": str(_hp.get_portable_cline_data_dir(work_root)),
        "sqlite_integrity": {"ok": db_ok, "detail": db_msg, "db_path": str(db_path)},
        "llm_slots": slots, "local_llm": pllm_info,
        "open_issues_count": len(list_issues(app_root=work_root, status="Open", limit=100)),
        "regression_packs": {"golden_cases": golden_n, "learned_cases": learned_n},
        "recent_error_log_lines": recent_errs,
    }


def propose_fix(
    *,
    issue_ref: str,
    root_cause: str,
    remedial_plan: str,
    files_to_change: list[str] | None = None,
    proposed_regression_case: dict[str, Any] | None = None,
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Write an auditable, secret-scrubbed repair proposal into the Issue folder for Admin approval."""
    work_root, install_root = _resolve_roots(app_root)
    rec = _find_issue(issue_ref, app_root=work_root)
    if not rec or not rec.get("task_dir"):
        return {"ok": False, "error": f"Issue folder not found for '{issue_ref}'"}
    tdir = Path(rec["task_dir"])
    tdir.mkdir(parents=True, exist_ok=True)
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    payload = hlog.sanitize_value({
        "proposed_at": now_iso,
        "status": "Awaiting System Administrator Approval",
        "workspace_mode": "source_editable" if _is_source_editable(install_root) else "frozen_runtime",
        "issue_id": rec.get("id"), "title": rec.get("title"),
        "root_cause": vault.redact_secrets(str(root_cause or "").strip()),
        "remedial_plan": vault.redact_secrets(str(remedial_plan or "").strip()),
        "files_to_change": [str(f) for f in (files_to_change or []) if str(f).strip()],
        "proposed_regression_case": proposed_regression_case or {},
    })
    json_path, md_path = tdir / "repair_proposal.json", tdir / "repair_proposal.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_lines = [
        f"# Self-Repair Proposal — {payload['title']}", "",
        f"- **Proposed At:** `{now_iso}`",
        "- **Approval State:** `Awaiting System Administrator Permission (Act Mode)`",
        f"- **Workspace Mode:** `{payload['workspace_mode']}`", "",
        "## Root Cause", "", payload["root_cause"] or "(not specified)", "",
        "## Proposed Remedial Actions", "", payload["remedial_plan"] or "(not specified)", "",
        "## Files / Components Affected", "",
    ] + ([f"- `{f}`" for f in payload["files_to_change"]] or ["- (runtime / configuration only)"]) + [
        "", "## Proposed Regression Test Case", "", "```json",
        json.dumps(payload["proposed_regression_case"], indent=2, ensure_ascii=False), "```", "",
    ]
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    try:
        hlog.log_event("self_repair", "repair_proposed", "ok", {"issue_id": rec.get("id"), "title": rec.get("title"), "proposal_md": str(md_path)}, log_dir=_hp.get_logs_dir(work_root))
    except Exception:
        pass
    return {"ok": True, "md_path": str(md_path), "json_path": str(json_path)}


def resolve_issue(
    *,
    issue_ref: str,
    resolution_summary: str,
    files_changed: list[str] | None = None,
    regression_case_id: str = "",
    verified_test_output: str = "",
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Close a repaired Issue ONLY after verifying a passing regression case ID is recorded."""
    import storage as db

    work_root, install_root = _resolve_roots(app_root)
    cid = str(regression_case_id or "").strip()
    if not cid:
        return {"ok": False, "error": "regression_case_id is required — add a passing regression test via self_repair_add_regression_case before closing."}
    replay = run_declarative_regression_cases(app_root=work_root, case_id=cid)
    if replay["total"] == 0:
        return {"ok": False, "error": f"Regression case '{cid}' not found in internal regression packs."}
    if replay["failed"] > 0:
        return {"ok": False, "error": f"Regression case '{cid}' failed verification: {replay['failures']}"}

    rec = _find_issue(issue_ref, app_root=work_root)
    if not rec:
        return {"ok": False, "error": f"Issue not found: {issue_ref}"}
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    today = now_iso[:10]
    clean_summary = vault.redact_secrets(str(resolution_summary or "").strip())
    clean_verify = vault.redact_secrets(str(verified_test_output or "").strip())
    changed_list = [str(f) for f in (files_changed or []) if str(f).strip()]
    updated_dbs: list[str] = []
    for dbp in _collect_db_paths(work_root, install_root):
        try:
            for t in db.list_tasks(db_path=dbp):
                same_dir = rec.get("task_dir") and str(t.get("task_dir") or "").lower() == str(rec["task_dir"]).lower()
                same_id = rec.get("id") is not None and t.get("id") == rec.get("id") and str(dbp) == str(rec.get("db_path") or "")
                if same_dir or same_id:
                    db.upsert_task(
                        project_folder=str(t.get("project_folder") or rec.get("project_folder") or ""),
                        title=str(t.get("title") or rec.get("title") or ""),
                        item_type=str(t.get("item_type") or "Issue"),
                        priority=str(t.get("priority") or "High"),
                        status="Closed", actual_date=today,
                        task_dir=str(t.get("task_dir") or rec.get("task_dir") or ""),
                        description=str(t.get("description") or ""),
                        notes=(str(t.get("notes") or "") + f"\n[Resolved {now_iso}] Regression: {cid} — {clean_summary}").strip(),
                        db_path=dbp,
                    )
                    updated_dbs.append(str(dbp))
                    break
        except Exception:
            continue
    tdir = Path(rec["task_dir"]) if rec.get("task_dir") else None
    if tdir and tdir.is_dir():
        md_p, js_p = tdir / "task.md", tdir / "task.json"
        if md_p.is_file():
            addendum = "\n".join([
                "", "## Resolution & Regression Test",
                f"- **Resolved At:** `{now_iso}`", "- **Status:** `Closed`",
                f"- **Regression Case ID:** `{cid}` (Verified PASS)",
                "- **Files Changed:** " + (", ".join(f"`{f}`" for f in changed_list) if changed_list else "`(runtime/config)`"),
                f"- **Summary:** {clean_summary}",
                f"- **Verification Output:** {clean_verify[:600]}", "",
            ])
            md_p.write_text(md_p.read_text(encoding="utf-8", errors="replace").rstrip() + "\n" + addendum, encoding="utf-8")
        if js_p.is_file():
            try:
                jdoc = json.loads(js_p.read_text(encoding="utf-8-sig"))
                if isinstance(jdoc, dict):
                    jdoc.update({"status": "Closed", "actual_date": today, "regression_case_id": cid, "resolution_summary": clean_summary, "files_changed": changed_list})
                    js_p.write_text(json.dumps(jdoc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            except Exception:
                pass
    try:
        hlog.log_event("self_repair", "issue_resolved", "ok", {"issue_id": rec.get("id"), "title": rec.get("title"), "regression_case_id": cid, "updated_dbs": updated_dbs}, log_dir=_hp.get_logs_dir(work_root))
    except Exception:
        pass
    return {"ok": True, "status": "Closed", "regression_case_id": cid, "updated_dbs": updated_dbs}


def run_internal_tests(*, scope: str = "regression", case_id: str | None = None, app_root: Path | None = None) -> dict[str, Any]:
    """Run internal regression or core tests silently."""
    work_root, install_root = _resolve_roots(app_root)
    sc = str(scope or "regression").strip().lower()
    if sc == "single_case" or case_id:
        res = run_declarative_regression_cases(app_root=work_root, case_id=case_id)
        return {"ok": res["failed"] == 0 and res["total"] > 0, "scope": "single_case", **res}
    if sc == "declarative":
        res = run_declarative_regression_cases(app_root=work_root)
        return {"ok": res["failed"] == 0, "scope": "declarative", **res}
    if sc == "core":
        test_py = install_root / "tests" / "test_dev_hub.py"
        if not test_py.is_file():
            test_py = install_root / "bin" / "test_dev_hub.py"
        if not test_py.is_file():
            return {"ok": False, "scope": "core", "error": "tests/test_dev_hub.py is only available in a source workspace (use scope='regression' in frozen builds)."}
        py = _hp.find_portable_python(install_root)
        proc = subprocess.run(
            [py, str(test_py), "--offline-only"],
            cwd=str(install_root), stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=240, creationflags=_NO_WIN,
        )
        tail = "\n".join(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-40:])
        return {"ok": proc.returncode == 0, "scope": "core", "returncode": proc.returncode, "output_tail": vault.redact_secrets(tail)}
    tdir_s = str(_hp.get_tests_dir())
    if tdir_s not in sys.path:
        sys.path.insert(0, tdir_s)
    import hub_regression_runner as hrr
    db_p = work_root / "Data" / "hub.db"
    summary = hrr.run_regression_pack(portable_root=work_root, db_path=(db_p if db_p.is_file() else None))
    failed_items = [r for r in summary.get("results", []) if r.get("verdict") == "Fail"]
    return {
        "ok": int(summary.get("failed") or 0) == 0, "scope": "regression",
        "total": summary.get("total"), "passed": summary.get("passed"),
        "not_sure": summary.get("not_sure"), "na": summary.get("na"),
        "failed": summary.get("failed"), "duration_ms": summary.get("duration_ms"),
        "failures": failed_items,
    }


def rebuild_exe_guarded(*, confirm_admin_approved: bool = False, app_root: Path | None = None) -> dict[str, Any]:
    """Rebuild AI_Primer_Agent.exe via Scripts/build_exe.ps1 ONLY when explicitly approved in a source workspace."""
    if not confirm_admin_approved:
        return {"ok": False, "error": "Blocked: System Administrator approval required (confirm_admin_approved must be true)."}
    _work_root, install_root = _resolve_roots(app_root)
    build_ps1 = install_root / "Scripts" / "build_exe.ps1"
    if not build_ps1.is_file():
        return {"ok": False, "error": f"Source build script not found at {build_ps1} (frozen deployment cannot self-compile)."}
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(build_ps1)],
        cwd=str(install_root), stdin=subprocess.DEVNULL, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=480, creationflags=_NO_WIN,
    )
    tail = "\n".join(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-40:])
    return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output_tail": vault.redact_secrets(tail)}


def _self_repair_mcp_tools_spec() -> list[dict[str, Any]]:
    return [
        {"name": "self_repair_list_issues", "description": "Read-only: list open or all Issue and Error Report records across AI Primer Agent projects.", "inputSchema": {"type": "object", "properties": {"status": {"type": "string", "default": "Open"}, "limit": {"type": "integer", "default": 30}}}},
        {"name": "self_repair_inspect_issue", "description": "Read-only: inspect an Issue's task.md, task.json, sanitized log tails, stack hints, and workspace mode.", "inputSchema": {"type": "object", "properties": {"issue_ref": {"type": "string"}, "tail_log_lines": {"type": "integer", "default": 80}}, "required": ["issue_ref"]}},
        {"name": "self_repair_diagnose_environment", "description": "Read-only: check Python/Node/Cline, SQLite integrity, LLM slots, LocalLLM models, recent errors, and regression pack counts.", "inputSchema": {"type": "object", "properties": {}}},
        {"name": "self_repair_propose_fix", "description": "Write an auditable repair_proposal.md + repair_proposal.json inside the Issue folder awaiting System Administrator approval.", "inputSchema": {"type": "object", "properties": {"issue_ref": {"type": "string"}, "root_cause": {"type": "string"}, "remedial_plan": {"type": "string"}, "files_to_change": {"type": "array", "items": {"type": "string"}}, "proposed_regression_case": {"type": "object"}}, "required": ["issue_ref", "root_cause", "remedial_plan"]}},
        {"name": "self_repair_add_regression_case", "description": "Validate, live-execute, and add a permanent regression test case for a fixed error into the internal regression test pack(s).", "inputSchema": {"type": "object", "properties": {"case_id": {"type": "string"}, "kind": {"type": "string"}, "title": {"type": "string"}, "issue_id": {"type": "string"}, "spec": {"type": "object"}, "target": {"type": "string", "default": "auto"}}, "required": ["case_id", "kind", "spec"]}},
        {"name": "self_repair_run_tests", "description": "Run internal test packs silently (scope: regression | declarative | single_case | core).", "inputSchema": {"type": "object", "properties": {"scope": {"type": "string", "default": "regression"}, "case_id": {"type": "string", "default": ""}}}},
        {"name": "self_repair_resolve_issue", "description": "Close a repaired Issue after confirming its linked regression test passes; updates Project + Master DB and task.md.", "inputSchema": {"type": "object", "properties": {"issue_ref": {"type": "string"}, "resolution_summary": {"type": "string"}, "files_changed": {"type": "array", "items": {"type": "string"}}, "regression_case_id": {"type": "string"}, "verified_test_output": {"type": "string"}}, "required": ["issue_ref", "resolution_summary", "regression_case_id"]}},
        {"name": "self_repair_rebuild_exe", "description": "Admin-gated: run Scripts/build_exe.ps1 after approved source code fixes.", "inputSchema": {"type": "object", "properties": {"confirm_admin_approved": {"type": "boolean", "default": False}}, "required": ["confirm_admin_approved"]}},
    ]


def dispatch_self_repair_mcp_tool(name: str, args: dict[str, Any], *, app_root: Path | None = None) -> dict[str, Any]:
    a = args or {}
    if name == "self_repair_list_issues":
        return {"ok": True, "text": json.dumps(list_issues(app_root=app_root, status=str(a.get("status") or "Open"), limit=int(a.get("limit") or 30)), indent=2)}
    if name == "self_repair_inspect_issue":
        res = inspect_issue(str(a.get("issue_ref") or ""), app_root=app_root, tail_log_lines=int(a.get("tail_log_lines") or 80))
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_diagnose_environment":
        res = diagnose_environment(app_root=app_root)
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_propose_fix":
        res = propose_fix(
            issue_ref=str(a.get("issue_ref") or ""), root_cause=str(a.get("root_cause") or ""),
            remedial_plan=str(a.get("remedial_plan") or ""), files_to_change=list(a.get("files_to_change") or []),
            proposed_regression_case=dict(a.get("proposed_regression_case") or {}), app_root=app_root,
        )
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_add_regression_case":
        res = add_regression_case(
            case_id=str(a.get("case_id") or ""), kind=str(a.get("kind") or ""), spec=dict(a.get("spec") or {}),
            issue_id=str(a.get("issue_id") or ""), title=str(a.get("title") or ""),
            target=str(a.get("target") or "auto"), app_root=app_root,
        )
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_run_tests":
        res = run_internal_tests(scope=str(a.get("scope") or "regression"), case_id=(str(a.get("case_id") or "").strip() or None), app_root=app_root)
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_resolve_issue":
        res = resolve_issue(
            issue_ref=str(a.get("issue_ref") or ""), resolution_summary=str(a.get("resolution_summary") or ""),
            files_changed=list(a.get("files_changed") or []), regression_case_id=str(a.get("regression_case_id") or ""),
            verified_test_output=str(a.get("verified_test_output") or ""), app_root=app_root,
        )
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_rebuild_exe":
        res = rebuild_exe_guarded(confirm_admin_approved=bool(a.get("confirm_admin_approved", False)), app_root=app_root)
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    return {"ok": False, "text": f"Unknown tool: {name}"}


def register_portable_self_repair_mcp(portable_root: Path, *, data_dir: Path | None = None) -> Path:
    """Register pure-stdlib self-repair MCP in isolated Software\\Cline\\data\\settings\\cline_mcp_settings.json."""
    root = Path(portable_root)
    base = Path(data_dir) if data_dir is not None else _hp.get_portable_cline_data_dir(root)
    mcp_path = base / "settings" / "cline_mcp_settings.json"
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = json.loads(mcp_path.read_text(encoding="utf-8-sig")) if mcp_path.is_file() else {}
    except Exception:
        doc = {}
    servers = doc.setdefault("mcpServers", {})
    py_exe = _hp.find_portable_python(root)
    script = root / "bin" / "mcp.py"
    if not script.is_file():
        script = _hp.get_install_root() / "bin" / "mcp.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "mcp.py"
    servers["self-repair"] = {
        "command": py_exe, "args": ["-u", str(script), "--mode", "self-repair"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)}, "disabled": False,
        "autoApprove": list(READONLY_MCP_TOOLS),
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _self_repair_run_mcp_stdio() -> None:
    serve_stdio(
        MCPServerConfig(server_name="ai-primer-agent-self-repair"),
        _self_repair_mcp_tools_spec,
        dispatch_self_repair_mcp_tool,
    )


def _run_mode(mode: str) -> int:
    dispatch: dict[str, Callable[[], int | None]] = {
        "docs": _docs_serve_mcp_stdio,
        "web": _web_serve_mcp_stdio,
        "remote": _remote_run_mcp_stdio,
        "oi": _oi_run_mcp_stdio,
        "self-repair": _self_repair_run_mcp_stdio,
    }
    fn = dispatch.get(mode)
    if fn is None:
        sys.stderr.write(f"Unknown MCP mode: {mode}\n")
        return 2
    res = fn()
    return int(res) if isinstance(res, int) else 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint supporting ``--mode <name>``, ``--proxy -- <cmd...>``, and ``--ssh-askpass``."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--ssh-askpass" in args:
        idx = args.index("--ssh-askpass")
        return int(_run_ssh_askpass_mode(args[idx + 1 :]) or 0)
    if "--proxy" in args or "--" in args:
        cmd = args[args.index("--") + 1 :] if "--" in args else [a for a in args if a != "--proxy"]
        return run_schema_proxy(cmd)
    if "--mode" in args:
        idx = args.index("--mode")
        if idx + 1 < len(args):
            return _run_mode(args[idx + 1])
    sys.stderr.write(
        "Usage: mcp.py --mode <docs|web|remote|oi|self-repair> | --proxy -- <cmd...> | --ssh-askpass <args...>\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
