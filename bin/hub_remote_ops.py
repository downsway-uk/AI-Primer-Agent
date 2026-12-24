"""Integrated Cross-OS Remote Access (SSH+Bash, PowerShell/WinRM, RDP/GUI) & Stdio MCP Server.

Pure Python 3.11+ stdlib only. Never stores or logs plaintext credentials.
Run as MCP stdio server: python -u bin/hub_remote_ops.py --mcp
"""

from __future__ import annotations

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

import hub_paths as _hp
import hub_vault as vault

IS_WINDOWS = sys.platform == "win32"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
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
        root = Path(app_root) if app_root else _hp.get_app_root()
        ldir = root / "Logs"
        ldir.mkdir(parents=True, exist_ok=True)
        safe = {k: (vault.redact_secrets(v) if isinstance(v, str) else v) for k, v in (detail or {}).items()}
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "action": action, "result": result, "detail": safe}
        with (ldir / "remote_actions.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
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
    script = root / "bin" / "hub_remote_ops.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "hub_remote_ops.py"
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


def _mcp_tools_spec() -> list[dict[str, Any]]:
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


def dispatch_mcp_tool(name: str, args: dict[str, Any], *, db_path: Path | None = None, app_root: Path | None = None) -> dict[str, Any]:
    import hub_db as db
    a = args or {}
    if name == "remote_list_workspaces":
        rows = db.list_targets(db_path=db_path)
        clean = [
            {k: r.get(k) for k in ("id", "name", "short_name", "target_type", "host", "port", "protocol", "os_type", "service_app", "uri_or_path")}
            for r in rows if not r.get("is_deleted")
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
    script = root / "bin" / "hub_remote_ops.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "hub_remote_ops.py"
    servers["remote-ops"] = {
        "command": py_exe, "args": ["-u", str(script), "--mcp"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)}, "disabled": False,
        "autoApprove": ["remote_list_workspaces", "remote_test_connection"],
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
            _send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                "serverInfo": {"name": "ai-primer-agent-remote-ops", "version": "1.0.0"},
            }})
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
    if "--ssh-askpass" in sys.argv:
        idx = sys.argv.index("--ssh-askpass")
        sys.exit(_run_ssh_askpass_mode(sys.argv[idx + 1:]))
    if "--mcp" in sys.argv:
        run_mcp_stdio()


