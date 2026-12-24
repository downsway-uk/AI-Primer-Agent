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
    if hrem.is_localhost(host) or (protocol or "").strip().lower() == "local":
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
    if hrem.is_windows_os(os_type):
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
    res = hrem.run_remote_command(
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

    if hrem.is_localhost(host) or (protocol or "").strip().lower() == "local":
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
        res = hrem.run_remote_command(h, rem_ps, os_type=eff_os, protocol=proto, port=port, user=user, timeout=timeout, readonly=False, app_root=app_root, vault_path=vault_path)
        _audit_oi("oi_deploy_remote", {"host": h, "os": eff_os, "protocol": proto, "rc": res.get("returncode")}, "OK" if res.get("ok") else "Failed", app_root=app_root)
        return {"ok": bool(res.get("ok")), "host": h, "os_type": eff_os, "protocol": proto, "script": str(script), "stdout": str(res.get("stdout") or ""), "stderr": str(res.get("stderr") or ""), "summary": f"Remote Windows Open Interpreter deploy on '{h}' {'succeeded' if res.get('ok') else 'failed'}."}

    remote_tmp = "/tmp/deploy_open_interpreter.sh"
    up = hrem.transfer_remote_file(h, str(script), remote_tmp, direction="upload", port=port, user=user, timeout=min(60.0, float(timeout)), app_root=app_root, vault_path=vault_path)
    if not up.get("ok"):
        _audit_oi("oi_deploy_remote_upload", {"host": h, "os": eff_os, "rc": up.get("returncode")}, "Failed", app_root=app_root)
        return {"ok": False, "host": h, "os_type": eff_os, "protocol": proto, "script": str(script), "stdout": str(up.get("stdout") or ""), "stderr": str(up.get("stderr") or ""), "summary": f"Failed to upload deploy script to '{h}' via SCP: {up.get('stderr') or 'connection error'}"}
    run_cmd = f"chmod +x {remote_tmp} && {remote_tmp} --model {shlex.quote(model)} --base-url {shlex.quote(base_url)} --provider {shlex.quote(prov)} --provider-name {shlex.quote(pname)}{' --repair' if repair else ''}; rc=$?; rm -f {remote_tmp}; exit $rc"
    res = hrem.run_remote_command(h, run_cmd, os_type=eff_os, protocol=proto, port=port, user=user, timeout=timeout, readonly=False, app_root=app_root, vault_path=vault_path)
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
    is_local = hrem.is_localhost(h) or (protocol or "").strip().lower() == "local"
    eff_os = (os_type or ("Windows 11" if (is_local and IS_WINDOWS) else "Linux")).strip()
    import hub_template_engine as _hte
    if not _hte.supports_open_interpreter(eff_os):
        return {
            "ok": False, "host": h, "os_type": eff_os, "protocol": (protocol or "local").strip().lower(), "dry_run": dry_run,
            "summary": f"Open Interpreter deployment is only supported on Windows 11, macOS, and Linux Servers/Workstations (not '{eff_os}').",
            "stdout": "", "stderr": "Unsupported target OS/device for Open Interpreter.",
        }
    is_win = hrem.is_windows_os(eff_os)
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
    eff_port = hrem.resolve_port(proto, port)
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
        {
            "name": "oi_deploy_workspace",
            "description": "Deploy/configure Open Interpreter onto localhost or a remote Windows/Linux/macOS server or workstation (supports dry_run=true preview).",
            "inputSchema": {"type": "object", "properties": {"host": {"type": "string", "default": "localhost"}, "os_type": {"type": "string", "default": ""}, "protocol": {"type": "string", "default": "ssh-dpapi"}, "port": {"type": "integer", "default": 0}, "user": {"type": "string", "default": ""}, "model": {"type": "string", "default": ""}, "base_url": {"type": "string", "default": ""}, "provider": {"type": "string", "default": "network_ollama"}, "repair": {"type": "boolean", "default": False}, "dry_run": {"type": "boolean", "default": False}}, "required": ["host"]},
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
