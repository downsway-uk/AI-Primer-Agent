"""Standalone live verification script for the unified `docs-hub` MCP server.

Connects to `bin/hub_docs_mcp.py --mcp` over JSON-RPC 2.0 stdio, lists discovered tools,
runs one read-only smoke query per enabled documentation repository, and prints a summary table.

Usage:
    Software\\Thonny\\python.exe bin\\verify_docs_mcp.py
    Software\\Thonny\\python.exe bin\\verify_docs_mcp.py --only microsoft-learn,ietf-rfc
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent
APP_ROOT = BIN_DIR.parent

SMOKE_QUERIES: dict[str, tuple[str, dict]] = {
    "docs_ms_learn": ("microsoft-learn", {"query": "Get-WinEvent PowerShell FilterHashtable"}),
    "docs_ietf_rfc": ("ietf-rfc", {"query": "RFC 9110", "rfc_number": 9110}),
    "docs_apple": ("apple-docs", {"query": "security"}),
    "docs_context7": ("context7", {"library": "docker", "query": "compose healthcheck"}),
    "docs_tldr": ("tldr-docs", {"command": "systemctl", "platform_os": "linux"}),
    "docs_cve_intel": ("cve-intel", {"query": "CVE-2024-3094"}),
    "docs_wordpress": ("wordpress-docs", {"query": "wp_enqueue_script", "kind": "function"}),
    "docs_python": ("python-docs", {"query": "pathlib.Path", "fetch_top": True}),
    "docs_php": ("php-docs", {"query": "array_map"}),
    "docs_linux_wiki": ("linux-archwiki", {"query": "systemd", "fetch_top": True}),
    "docs_mdn": ("mdn-docs", {"query": "Content-Security-Policy"}),
}


def _rpc(proc: subprocess.Popen, req_id: int, method: str, params: dict | None = None) -> dict:
    assert proc.stdin is not None and proc.stdout is not None
    payload = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    proc.stdin.write(json.dumps(payload) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    return json.loads(line) if line else {}


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify AI Primer Agent docs-hub MCP server")
    ap.add_argument("--only", default="", help="Comma-separated source IDs to test (default: all enabled)")
    args = ap.parse_args()
    only = {s.strip().lower() for s in args.only.split(",") if s.strip()}

    env = os.environ.copy()
    env["AI_PRIMER_APP_ROOT"] = str(APP_ROOT)
    proc = subprocess.Popen(
        [sys.executable, "-u", str(BIN_DIR / "hub_docs_mcp.py"), "--mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    try:
        init = _rpc(proc, 1, "initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "verify", "version": "1.0"}})
        srv = (init.get("result") or {}).get("serverInfo") or {}
        print(f"Connected: {srv.get('name', '?')} v{srv.get('version', '?')}")
        tl = _rpc(proc, 2, "tools/list")
        tools = (tl.get("result") or {}).get("tools") or []
        print(f"Discovered {len(tools)} enabled tool(s): {', '.join(t['name'] for t in tools)}\n")

        passed, failed = 0, 0
        rid = 10
        for t in tools:
            tname = t["name"]
            sid, qargs = SMOKE_QUERIES.get(tname, (tname, {}))
            if only and sid.lower() not in only and tname.lower() not in only:
                continue
            rid += 1
            t0 = time.monotonic()
            resp = _rpc(proc, rid, "tools/call", {"name": tname, "arguments": qargs})
            dt = time.monotonic() - t0
            res = resp.get("result") or {}
            is_err = bool(res.get("isError"))
            txt = "".join(str(c.get("text") or "") for c in (res.get("content") or []) if isinstance(c, dict)).strip()
            preview = txt.splitlines()[0][:95] if txt else "(empty)"
            ok = (not is_err) and len(txt) > 30
            status = "PASS" if ok else "FAIL"
            if ok:
                passed += 1
            else:
                failed += 1
            print(f"  [{status}] {sid:<16} ({tname:<16}) {dt:4.1f}s | {len(txt):5d} chars | {preview}")
        print(f"\n=== SUMMARY: {passed}/{passed + failed} passed ({failed} failed) ===")
        return 0 if failed == 0 else 1
    finally:
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.wait(timeout=3)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
