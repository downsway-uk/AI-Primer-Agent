"""Unified Portable Authoritative Documentation MCP Server (`docs-hub`) for AI Primer Agent.

Pure-stdlib, zero-dependency, AV-safe (Windows System32 curl.exe --ssl-no-revoke with urllib fallback)
JSON-RPC 2.0 MCP stdio server driven by external config `<APP_ROOT>\\Data\\mcp_docs_registry.json`.

Provides 11 best-in-class, zero-auth authoritative repositories:
  1. microsoft-learn  - Live Streamable HTTP MCP (https://learn.microsoft.com/api/mcp)
  2. ietf-rfc         - IETF Datatracker & RFC Editor (DNS, BGP, OSPF, TLS, HTTP, SMTP, IPsec)
  3. apple-docs       - Apple Developer Documentation JSON API (macOS/Apple frameworks & security)
  4. context7         - Context7 version-specific library/infra docs (Docker, Traefik, Nginx, libs)
  5. tldr-docs        - Official TLDR Pages CLI examples (linux/osx/windows/common, offline cached)
  6. cve-intel        - Unified NIST NVD 2.0 + CISA KEV + FIRST EPSS + CWE / MITRE ATT&CK hints
  7. wordpress-docs   - WordPress Developer Reference REST API (functions, hooks, classes, blocks)
  8. python-docs      - Python 3 Official Documentation (docs.python.org/3/objects.inv + pages)
  9. php-docs         - PHP Official Manual (php.net/manual/en/)
 10. linux-archwiki   - ArchWiki MediaWiki API (authoritative Linux sysadmin encyclopedia)
 11. mdn-docs         - MDN Web Docs API (HTML, CSS, JS, DOM, HTTP headers, CORS, CSP)

Usage:
    python.exe bin/hub_docs_mcp.py --mcp
"""

from __future__ import annotations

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

IS_WINDOWS = sys.platform == "win32"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_UA = "AI-Primer-Agent/2.0 (+https://github.com/downsway-uk/AI-Primer-Agent)"

_SENSITIVE_RE = re.compile(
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
    return bool(q) and (not bool(_SENSITIVE_RE.search(q)))


def _resolve_app_root() -> Path:
    env_root = str(os.environ.get("AI_PRIMER_APP_ROOT") or "").strip()
    if env_root and Path(env_root).is_dir():
        return Path(env_root).resolve()
    try:
        import hub_paths as _hp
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


def _curl_exe() -> str:
    if IS_WINDOWS:
        p = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        if p.is_file():
            return str(p)
    return shutil.which("curl.exe") or shutil.which("curl") or ""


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
    import hub_paths as _hp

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
    script_path = _hp.get_bin_dir() / "hub_docs_mcp.py"
    if getattr(sys, "frozen", False) and script_path.is_file():
        perm_script = base.parent / "hub_docs_mcp.py"
        try:
            perm_script.parent.mkdir(parents=True, exist_ok=True)
            perm_script.write_bytes(script_path.read_bytes())
            script_path = perm_script
        except Exception:
            pass
    elif not script_path.is_file():
        script_path = root / "bin" / "hub_docs_mcp.py"
    servers["docs-hub"] = {
        "command": py_exe,
        "args": [str(script_path), "--mcp"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)},
        "disabled": was_disabled,
        "autoApprove": list(ALL_DOCS_TOOL_NAMES),
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def _serve_mcp_stdio() -> int:
    """Pure-stdlib JSON-RPC 2.0 MCP stdio server (newline-delimited JSON)."""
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
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ai-primer-agent-docs-hub", "version": "1.0.0"},
                },
            })
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": rid, "result": {"tools": get_enabled_tools()}})
        elif method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            res = dispatch_tool_call(tname, targs)
            _send({
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": str(res.get("text") or "")}],
                    "isError": not bool(res.get("ok")),
                },
            })
        elif rid is not None:
            _send({"jsonrpc": "2.0", "id": rid, "result": {}})
    return 0


if __name__ == "__main__":
    if "--mcp" in sys.argv:
        raise SystemExit(_serve_mcp_stdio())
