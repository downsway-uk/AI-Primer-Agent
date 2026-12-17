"""Portable AV-Safe Web Search Engine & MCP Stdio Server for AI Primer Agent.

Works with ANY LLM server (Local llama-server, LAN Ollama, Cloud Gemini):
  - Provider 1: LAN SearXNG (default http://192.168.0.16:8081/search?format=json or SEARXNG_URL)
  - Provider 2: AV-safe Windows System32 curl.exe (--ssl-no-revoke) DuckDuckGo Lite HTML + Wikipedia API fallback
  - Can run standalone as a JSON-RPC 2.0 MCP stdio server (`python.exe bin/hub_web_search.py --mcp`).
"""

from __future__ import annotations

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
    import hub_paths as _hp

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
    script_path = _hp.get_bin_dir() / "hub_web_search.py"
    if getattr(sys, "frozen", False) and script_path.is_file():
        perm_script = base.parent / "hub_web_search.py"
        try:
            perm_script.parent.mkdir(parents=True, exist_ok=True)
            perm_script.write_bytes(script_path.read_bytes())
            script_path = perm_script
        except Exception:
            pass
    elif not script_path.is_file():
        script_path = root / "bin" / "hub_web_search.py"
    servers["web-search"] = {
        "command": py_exe,
        "args": [str(script_path), "--mcp"],
        "env": {"SEARXNG_URL": DEFAULT_SEARXNG_URL},
        "disabled": was_disabled,
        "autoApprove": ["web_search", "fetch_url"],
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _serve_mcp_stdio() -> int:
    """Minimal pure-stdlib JSON-RPC 2.0 MCP server over stdin/stdout (newline-delimited JSON)."""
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

    def _send(obj: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
        sys.stdout.flush()

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        rid = req.get("id")
        method = str(req.get("method") or "")
        params = req.get("params") or {}
        if method == "notifications/initialized":
            continue
        if method == "initialize":
            _send({
                "jsonrpc": "2.0", "id": rid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ai-agent-assistant-web-search", "version": "1.0.0"},
                },
            })
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": rid, "result": {"tools": tools_list}})
        elif method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            if tname == "web_search":
                res = search_web(str(targs.get("query") or ""), max_results=int(targs.get("max_results") or 5))
                txt = format_search_results_for_llm(res, str(targs.get("query") or "")) or res.get("detail", "No results.")
                _send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": txt}], "isError": not res["ok"]}})
            elif tname == "fetch_url":
                res = fetch_url_text(str(targs.get("url") or ""), max_length=int(targs.get("max_length") or 6000))
                txt = res["text"] if res["ok"] else f"Fetch failed: {res['detail']}"
                _send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": txt}], "isError": not res["ok"]}})
            else:
                _send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Unknown tool: {tname}"}})
        elif rid is not None:
            _send({"jsonrpc": "2.0", "id": rid, "result": {}})
    return 0


if __name__ == "__main__":
    if "--mcp" in sys.argv:
        raise SystemExit(_serve_mcp_stdio())
