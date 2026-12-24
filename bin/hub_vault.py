"""Per-user Windows DPAPI confidential credential vault and secret redaction.

Stores confidential credentials (target usernames, API keys, and optional secret metadata)
strictly encrypted with Windows CryptProtectData (DPAPI, scoped to the logged-in user)
outside project workspaces (%LOCALAPPDATA%\\DevHub\\vault.dpapi). Zero external packages.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CRYPTPROTECT_UI_FORBIDDEN = 0x01

if IS_WINDOWS:
    import ctypes.wintypes as wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
else:
    wintypes = None  # type: ignore[assignment]
    _DATA_BLOB = None  # type: ignore[assignment,misc]


def default_vault_path() -> Path:
    import hub_paths as _hp
    return _hp.get_default_vault_path()


def tighten_file_acl(path: Path) -> None:
    """Restrict a sensitive file to the current Windows user (or chmod 600 on POSIX)."""
    try:
        if not path.exists():
            return
        if IS_WINDOWS:
            user = os.environ.get("USERNAME") or ""
            domain = os.environ.get("USERDOMAIN") or ""
            principal = f"{domain}\\{user}" if (domain and user) else user
            if principal:
                subprocess.run(
                    ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:(F)"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, creationflags=_NO_WIN,
                )
        else:
            os.chmod(path, 0o600)
    except Exception:
        pass


def dpapi_protect(raw: bytes) -> bytes:
    """Encrypt bytes using per-user Windows DPAPI (CryptProtectData)."""
    if not IS_WINDOWS:
        raise RuntimeError("Windows DPAPI is only available on Windows.")
    if not raw:
        return b""
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), buf)
    blob_out = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in), "DevHubVault", None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(f"CryptProtectData failed (error {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def dpapi_unprotect(enc: bytes) -> bytes:
    """Decrypt bytes previously encrypted with per-user Windows DPAPI."""
    if not IS_WINDOWS:
        raise RuntimeError("Windows DPAPI is only available on Windows.")
    if not enc:
        return b""
    buf = ctypes.create_string_buffer(enc, len(enc))
    blob_in = _DATA_BLOB(len(enc), buf)
    blob_out = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(f"CryptUnprotectData failed (error {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _read_vault(vault_path: Path | None = None) -> dict:
    p = vault_path or default_vault_path()
    if not p.is_file():
        return {"targets": {}, "api_keys": {}}
    try:
        raw = p.read_bytes()
        plain = dpapi_unprotect(raw) if IS_WINDOWS else raw
        doc = json.loads(plain.decode("utf-8"))
        if isinstance(doc, dict):
            doc.setdefault("targets", {})
            doc.setdefault("api_keys", {})
            return doc
    except Exception:
        pass
    return {"targets": {}, "api_keys": {}}


def _write_vault(doc: dict, vault_path: Path | None = None) -> None:
    p = vault_path or default_vault_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(doc, indent=2).encode("utf-8")
    payload = dpapi_protect(raw) if IS_WINDOWS else raw
    p.write_bytes(payload)
    tighten_file_acl(p)


def _target_key(host: str, port: int | str, protocol: str) -> str:
    return f"{(protocol or '').strip().lower()}|{(host or '').strip().lower()}|{int(port or 0)}"


def save_target_username(
    host: str,
    port: int | str,
    protocol: str,
    username: str,
    vault_path: Path | None = None,
) -> None:
    """Securely store a target computer username in the per-user DPAPI vault."""
    u = (username or "").strip()
    h = (host or "").strip()
    if not u or not h:
        return
    doc = _read_vault(vault_path)
    key = _target_key(h, port, protocol)
    prev = doc["targets"].get(key) if isinstance(doc["targets"].get(key), dict) else {}
    prev["user"] = u
    doc["targets"][key] = prev
    _write_vault(doc, vault_path)


def get_target_username(
    host: str,
    port: int | str,
    protocol: str,
    vault_path: Path | None = None,
) -> str:
    """Retrieve a target computer username from the per-user DPAPI vault."""
    h = (host or "").strip()
    if not h:
        return ""
    doc = _read_vault(vault_path)
    rec = doc.get("targets", {}).get(_target_key(h, port, protocol))
    return str(rec.get("user") or "") if isinstance(rec, dict) else ""


def save_target_credential(
    host: str,
    port: int | str,
    protocol: str,
    username: str,
    password: str = "",
    *,
    auth_mode: str = "password",
    key_path: str = "",
    keep_existing_password: bool = True,
    vault_path: Path | None = None,
) -> dict[str, object]:
    """Encrypt & store remote login credentials strictly in per-user Windows DPAPI (zero plaintext on disk)."""
    h = (host or "").strip()
    if not h:
        raise ValueError("Host / IP is required to store encrypted credentials.")
    u = (username or "").strip()
    mode = (auth_mode or "password").strip().lower()
    if mode not in ("password", "ssh_key", "sso"):
        mode = "password"
    kp = (key_path or "").strip()
    doc = _read_vault(vault_path)
    key = _target_key(h, port, protocol)
    prev = doc.get("targets", {}).get(key) if isinstance(doc.get("targets", {}).get(key), dict) else {}
    eff_pw = password if password else (str(prev.get("password") or "") if (keep_existing_password and mode == "password") else "")
    rec = {"user": u, "password": eff_pw, "auth_mode": mode, "key_path": kp}
    doc["targets"][key] = rec
    _write_vault(doc, vault_path)
    return {"saved": True, "host": h, "user": u, "auth_mode": mode, "has_password": bool(eff_pw), "has_key": bool(kp)}


def get_target_credential(
    host: str,
    port: int | str = 0,
    protocol: str = "",
    *,
    vault_path: Path | None = None,
) -> dict[str, object]:
    """Retrieve decrypted remote login credentials from per-user Windows DPAPI vault (in-memory only)."""
    empty: dict[str, object] = {"has_credential": False, "user": "", "password": "", "auth_mode": "password", "key_path": ""}
    h = (host or "").strip().lower()
    if not h:
        return empty
    doc = _read_vault(vault_path)
    targets = doc.get("targets") or {}
    proto = (protocol or "").strip().lower()
    try:
        p_int = int(port or 0)
    except (TypeError, ValueError):
        p_int = 0
    # 1) Exact match (protocol|host|port), 2) protocol|host|0, 3) any saved credential for same host
    cand_keys = [_target_key(h, p_int, proto), _target_key(h, 0, proto)]
    rec = None
    for ck in cand_keys:
        if isinstance(targets.get(ck), dict):
            rec = targets[ck]
            break
    if rec is None:
        for k, v in targets.items():
            parts = str(k).split("|")
            if len(parts) == 3 and parts[1] == h and isinstance(v, dict):
                if v.get("user") or v.get("password") or v.get("key_path") or v.get("auth_mode") == "sso":
                    rec = v
                    break
    if not isinstance(rec, dict):
        return empty
    u = str(rec.get("user") or "")
    pw = str(rec.get("password") or "")
    mode = str(rec.get("auth_mode") or "password")
    kp = str(rec.get("key_path") or "")
    has_c = bool(u or pw or kp or mode == "sso")
    return {"has_credential": has_c, "user": u, "password": pw, "auth_mode": mode, "key_path": kp}


def has_target_credential(
    host: str,
    port: int | str = 0,
    protocol: str = "",
    *,
    vault_path: Path | None = None,
) -> bool:
    """Return True if encrypted DPAPI login credentials exist for this remote Workspace."""
    return bool(get_target_credential(host, port, protocol, vault_path=vault_path).get("has_credential"))


def delete_target_credential(
    host: str,
    port: int | str = 0,
    protocol: str = "",
    *,
    vault_path: Path | None = None,
) -> bool:
    """Remove stored DPAPI login credentials for a remote host (specific key or all entries for host)."""
    h = (host or "").strip().lower()
    if not h:
        return False
    doc = _read_vault(vault_path)
    targets = doc.get("targets") or {}
    removed = False
    if protocol:
        for ck in (_target_key(h, port, protocol), _target_key(h, 0, protocol)):
            if ck in targets:
                targets.pop(ck, None)
                removed = True
    if not removed:
        for k in list(targets.keys()):
            parts = str(k).split("|")
            if len(parts) == 3 and parts[1] == h:
                targets.pop(k, None)
                removed = True
    if removed:
        doc["targets"] = targets
        _write_vault(doc, vault_path)
    return removed


def save_api_key(provider: str, api_key: str, vault_path: Path | None = None) -> None:
    """Securely store an LLM API key in the per-user DPAPI vault."""
    p = (provider or "").strip().lower()
    k = (api_key or "").strip()
    if not p or not k or k == "local-key":
        return
    doc = _read_vault(vault_path)
    doc["api_keys"][p] = k
    _write_vault(doc, vault_path)


def get_api_key(provider: str, vault_path: Path | None = None) -> str:
    """Retrieve an LLM API key from the per-user DPAPI vault."""
    p = (provider or "").strip().lower()
    if not p:
        return ""
    doc = _read_vault(vault_path)
    return str(doc.get("api_keys", {}).get(p) or "")


_SECRET_PATTERNS = [
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsk-(?:proj-|ant-)?[0-9A-Za-z\-_]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(\b(?:password|passwd|api[_-]?key|secret[_-]?key|token)\s*[:=]\s*)([^\s,;\"'`]+)"), r"\1[REDACTED]"),
]


def redact_secrets(text: str) -> str:
    """Scrub accidental API keys, bearer tokens, and passwords before writing Task files."""
    out = str(text or "")
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out
