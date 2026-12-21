"""Integrated Open Interpreter Management & Cline <-> Target OI Bridge (Stdio MCP Server).

Pure Python 3.11+ stdlib only (uses tomllib). Reuses AI Primer Agent Workspaces & hub_remote_ops
so Cline can probe, configure, and talk to local or remote Open Interpreter instances via `interpreter exec`.
Run as MCP stdio server: python -u bin/hub_open_interpreter.py --mcp
"""

from __future__ import annotations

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

import hub_paths as _hp
import hub_remote_ops as hrem
import hub_vault as vault

IS_WINDOWS = sys.platform == "win32"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_DESTRUCTIVE_PROMPT_RE = re.compile(
    r"(?i)\b(?:delete\s+all|rm\s+-rf|format\s+drive|wipe\s+disk|drop\s+database|shutdown\s+server|disable\s+firewall)\b"
)


def _toml_str(value: str) -> str:
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def _audit_oi(action: str, detail: dict[str, Any], result: str = "OK", app_root: Path | None = None) -> None:
    try:
        root = Path(app_root) if app_root else _hp.get_app_root()
        ldir = root / "Logs"
        ldir.mkdir(parents=True, exist_ok=True)
        safe = {k: (vault.redact_secrets(v) if isinstance(v, str) else v) for k, v in (detail or {}).items()}
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "action": action, "result": result, "detail": safe}
        with (ldir / "oi_actions.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def find_local_open_interpreter() -> str:
    """Locate local native Open Interpreter binary (`interpreter.exe` / `interpreter`)."""
    if IS_WINDOWS:
        cand = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Open Interpreter" / "bin" / "interpreter.exe"
        if cand.is_file():
            return str(cand)
    return shutil.which("interpreter") or ""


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
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Read-only check whether Open Interpreter is installed and configured on localhost or a remote Workspace."""
    if hrem.is_localhost(host) or (protocol or "").strip().lower() == "local":
        exe = find_local_open_interpreter()
        cdir = Path(config_dir) if config_dir else default_local_oi_config_dir()
        cfg = read_oi_config(cdir)
        ok = bool(exe) and bool(cfg["found"])
        return {
            "ok": ok, "host": "localhost", "installed": bool(exe), "binary": exe,
            "config_found": bool(cfg["found"]), "llm": cfg.get("llm"),
            "summary": (f"Local Open Interpreter ready ({(cfg.get('llm') or {}).get('model') or 'configured'})" if ok else f"Local Open Interpreter: binary={'OK' if exe else 'missing'}, config={'OK' if cfg['found'] else 'missing'}"),
        }
    probe_cmd = (
        'if (Test-Path "$env:LOCALAPPDATA\\Programs\\Open Interpreter\\bin\\interpreter.exe") { & "$env:LOCALAPPDATA\\Programs\\Open Interpreter\\bin\\interpreter.exe" --version } else { Write-Output "MISSING" }'
        if hrem.is_windows_os(os_type)
        else "command -v interpreter >/dev/null 2>&1 && interpreter --version || echo MISSING"
    )
    res = hrem.run_remote_command(host, probe_cmd, os_type=os_type, protocol=protocol, port=port, user=user, readonly=True, timeout=15.0, app_root=app_root)
    installed = bool(res["ok"]) and "MISSING" not in (res.get("stdout") or "")
    return {
        "ok": installed, "host": host, "installed": installed,
        "version": (res.get("stdout") or "").strip()[:120],
        "error": (res.get("stderr") or "").strip()[:200],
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

    if hrem.is_localhost(host) or (protocol or "").strip().lower() == "local":
        exe = local_bin or find_local_open_interpreter()
        if not exe:
            return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Local Open Interpreter binary (interpreter.exe) not found."}
        try:
            with _hp.isolated_child_dll_dir():
                proc = subprocess.run(
                    [exe, "exec", eff_prompt], capture_output=True, text=True,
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

    if hrem.is_windows_os(os_type) or (protocol or "").strip().lower() in ("winrm", "winrm-https", "powershell"):
        safe_p = eff_prompt.replace("'", "''")
        rem_cmd = f'& "$env:LOCALAPPDATA\\Programs\\Open Interpreter\\bin\\interpreter.exe" exec \'{safe_p}\''
    else:
        rem_cmd = f"interpreter exec {shlex.quote(eff_prompt)}"
    res = hrem.run_remote_command(
        host, rem_cmd, os_type=os_type, protocol=protocol, port=port, user=user,
        timeout=timeout, readonly=readonly, app_root=app_root,
    )
    _audit_oi("oi_talk_remote", {"host": host, "protocol": protocol, "rc": res.get("returncode"), "readonly": readonly}, "OK" if res.get("ok") else "Failed", app_root=app_root)
    return res


def _mcp_tools_spec() -> list[dict[str, Any]]:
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
    ]


def dispatch_mcp_tool(name: str, args: dict[str, Any], *, db_path: Path | None = None, app_root: Path | None = None) -> dict[str, Any]:
    import hub_db as db
    a = args or {}
    if name == "oi_list_instances":
        ws = [{k: r.get(k) for k in ("id", "name", "short_name", "host", "os_type", "protocol", "port")} for r in db.list_targets(db_path=db_path) if not r.get("is_deleted") and r.get("target_type") == "computer"]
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
    script = root / "bin" / "hub_open_interpreter.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "hub_open_interpreter.py"
    servers["open-interpreter"] = {
        "command": py_exe, "args": ["-u", str(script), "--mcp"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)}, "disabled": False,
        "autoApprove": ["oi_list_instances", "oi_probe_instance"],
    }
    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return mcp_path


def run_mcp_stdio() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    def _send(obj: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
        sys.stdout.flush()

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        rid, method = req.get("id"), str(req.get("method") or "")
        if method == "initialize":
            _send({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "ai-primer-agent-open-interpreter", "version": "1.0.0"}}})
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": rid, "result": {"tools": _mcp_tools_spec()}})
        elif method == "tools/call":
            p = req.get("params") or {}
            res = dispatch_mcp_tool(str(p.get("name") or ""), dict(p.get("arguments") or {}))
            _send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": res["text"]}], "isError": not bool(res["ok"])}})
        elif rid is not None:
            _send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}})


if __name__ == "__main__":
    if "--mcp" in sys.argv:
        run_mcp_stdio()
