"""Transparent MCP Stdio JSON-RPC Proxy with Ollama/OpenAI JSON Schema Normalizer.

Fixes strict JSON Schema validators (such as Ollama's tool-call schema check:
``JSON schema error at #: properties must be an object``) for MCP servers like
``dbgp`` that emit ``{"type": "object"}`` schemas without a ``"properties": {}`` dict.

Usage:
    python.exe hub_mcp_schema_proxy.py -- <command> [args...]
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from typing import Any


def normalize_json_schema(schema: Any) -> Any:
    """Recursively ensure every object JSON Schema has a valid dict ``properties``."""
    if not isinstance(schema, dict):
        return schema
    out = dict(schema)
    stype = out.get("type")
    is_obj = (stype == "object") or (isinstance(stype, list) and "object" in stype)
    if "properties" in out:
        if not isinstance(out["properties"], dict):
            out["properties"] = {}
        else:
            out["properties"] = {k: normalize_json_schema(v) for k, v in out["properties"].items()}
    elif is_obj:
        out["properties"] = {}
    if isinstance(out.get("items"), dict):
        out["items"] = normalize_json_schema(out["items"])
    elif isinstance(out.get("items"), list):
        out["items"] = [normalize_json_schema(x) for x in out["items"]]
    for kw in ("anyOf", "oneOf", "allOf"):
        if isinstance(out.get(kw), list):
            out[kw] = [normalize_json_schema(x) for x in out[kw]]
    if isinstance(out.get("additionalProperties"), dict):
        out["additionalProperties"] = normalize_json_schema(out["additionalProperties"])
    for defs_key in ("$defs", "definitions"):
        if isinstance(out.get(defs_key), dict):
            out[defs_key] = {k: normalize_json_schema(v) for k, v in out[defs_key].items()}
    return out


def normalize_mcp_response_line(raw_line: bytes) -> bytes:
    """Normalize ``inputSchema`` on MCP ``tools/list`` JSON-RPC responses; pass all else unchanged."""
    stripped = raw_line.strip()
    if not stripped.startswith(b"{"):
        return raw_line
    try:
        msg = json.loads(stripped.decode("utf-8"))
    except Exception:
        return raw_line
    if not isinstance(msg, dict):
        return raw_line
    res = msg.get("result")
    if isinstance(res, dict) and isinstance(res.get("tools"), list):
        changed = False
        new_tools = []
        for tool in res["tools"]:
            if isinstance(tool, dict):
                tcopy = dict(tool)
                raw_schema = tcopy.get("inputSchema")
                if not isinstance(raw_schema, dict):
                    norm_schema = {"type": "object", "properties": {}}
                else:
                    norm_schema = normalize_json_schema(raw_schema)
                    if "type" not in norm_schema:
                        norm_schema["type"] = "object"
                    if not isinstance(norm_schema.get("properties"), dict):
                        norm_schema["properties"] = {}
                if norm_schema != raw_schema:
                    changed = True
                tcopy["inputSchema"] = norm_schema
                new_tools.append(tcopy)
            else:
                new_tools.append(tool)
        if changed:
            msg = dict(msg)
            msg["result"] = dict(res, tools=new_tools)
            return (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    return raw_line


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--" in args:
        cmd = args[args.index("--") + 1:]
    else:
        cmd = args
    if not cmd:
        sys.stderr.write("Usage: hub_mcp_schema_proxy.py -- <command> [args...]\n")
        return 2

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=sys.stderr,
        creationflags=creationflags,
    )
    assert proc.stdin is not None and proc.stdout is not None

    def _pump_stdin() -> None:
        try:
            in_buf = sys.stdin.buffer
            while True:
                line = in_buf.readline()
                if not line:
                    break
                proc.stdin.write(line)
                proc.stdin.flush()
        except Exception:
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    t_in = threading.Thread(target=_pump_stdin, daemon=True)
    t_in.start()

    out_buf = sys.stdout.buffer
    try:
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            out_buf.write(normalize_mcp_response_line(line))
            out_buf.flush()
    except KeyboardInterrupt:
        pass
    finally:
        if proc.poll() is None:
            proc.terminate()
    return int(proc.wait() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
