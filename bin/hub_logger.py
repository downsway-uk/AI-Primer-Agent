"""Sanitized structured usage/error logger and regression-case exporter for Dev & SysAdmin Hub.

Writes rotating JSON-Lines events to %LOCALAPPDATA%\\DevHub\\logs\\hub_events.jsonl (user-only ACL).
Strict redaction gate strips usernames (Windows, macOS/Linux home paths, registered target users),
passwords, API keys, and Bearer tokens BEFORE any data is written to disk.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import getpass
import json
import os
import re
import threading
import traceback
from pathlib import Path

import hub_vault as vault

MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB per rotated file
MAX_BACKUPS = 3

_LOCK = threading.Lock()
_ACTIVE_CLINE_LOGS: dict[str, Path] = {}
_EVENT_PREFIX = "[EVENT] "
_SENSITIVE_USERS: set[str] = set()
_SENSITIVE_KEY_RE = re.compile(r"(?i)(pass|pwd|secret|api[_-]?key|token|cred|auth|user(name)?)")
_WIN_USER_PATH_RE = re.compile(r"(?i)([A-Z]:\\Users\\)([^\\/:*?\"<>|\s]+)")
_POSIX_USER_PATH_RE = re.compile(r"(/(?:Users|home)/)([^/\s:;,\"']+)")


def _collect_local_usernames() -> set[str]:
    names: set[str] = set()
    for cand in (os.environ.get("USERNAME"), os.environ.get("USER")):
        if cand and len(cand.strip()) >= 2:
            names.add(cand.strip())
    try:
        u = getpass.getuser()
        if u and len(u.strip()) >= 2:
            names.add(u.strip())
    except Exception:
        pass
    return names


def register_sensitive_usernames(usernames: list[str] | set[str]) -> None:
    """Register target usernames so the logger redacts them automatically."""
    with _LOCK:
        for u in usernames:
            s = (u or "").strip()
            if len(s) >= 2:
                _SENSITIVE_USERS.add(s)


def default_log_dir() -> Path:
    import hub_paths as _hp
    if _hp.is_portable_install():
        return _hp.get_app_root() / "Logs"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DevHub" / "logs"


def register_active_cline_log(log_path: str | Path, mirror_path: str | Path | None = None) -> None:
    """Register the active cline_*.log path for its Logs\\ folder so all operational/error/audit events write into it."""
    with _LOCK:
        for cand in (log_path, mirror_path):
            if not cand:
                continue
            try:
                p = Path(cand).resolve()
                key = str(p.parent).lower()
                _ACTIVE_CLINE_LOGS[key] = p
            except Exception:
                pass


def events_log_path(log_dir: Path | None = None) -> Path:
    """Return the active Logs\\cline_*.log file for log_dir (never creating separate .jsonl files)."""
    base = Path(log_dir) if log_dir is not None else default_log_dir()
    try:
        key = str(base.resolve()).lower()
    except Exception:
        key = str(base).lower()
    with _LOCK:
        active = _ACTIVE_CLINE_LOGS.get(key)
        if active is not None:
            return active
        if base.is_dir():
            try:
                existing = sorted(
                    [p for p in base.glob("cline_*.log") if p.is_file()],
                    key=lambda x: x.stat().st_mtime,
                    reverse=True,
                )
                if existing and existing[0].stat().st_size < MAX_LOG_BYTES:
                    _ACTIVE_CLINE_LOGS[key] = existing[0]
                    return existing[0]
            except Exception:
                pass
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        target = base / f"cline_{stamp}.log"
        _ACTIVE_CLINE_LOGS[key] = target
        return target


def extract_event_lines(log_path: str | Path | None) -> list[str]:
    """Return existing [EVENT] {...} lines already stored in log_path so screen-capture rewrites preserve them."""
    if not log_path:
        return []
    p = Path(log_path)
    if not p.is_file():
        return []
    try:
        return [
            ln.rstrip("\r\n") for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines()
            if ln.startswith(_EVENT_PREFIX)
        ]
    except Exception:
        return []


def format_preserved_events_section(log_paths: list[Path | None]) -> str:
    """Merge & deduplicate preserved [EVENT] lines from active/mirror cline_*.log files for clean rewrite preservation."""
    seen: set[str] = set()
    ordered: list[str] = []
    for lp in log_paths:
        for ln in extract_event_lines(lp):
            if ln not in seen:
                seen.add(ln)
                ordered.append(ln)
    if not ordered:
        return ""
    header = [
        "",
        "================================================================================",
        f"Application Events & Audit Log ({len(ordered)} event(s))",
        "================================================================================",
    ]
    return "\n".join(header + ordered) + "\n"


def sanitize_text(text: str, extra_usernames: list[str] | set[str] | None = None) -> str:
    """Scrub passwords, API keys, tokens, user home paths, and known usernames."""
    out = vault.redact_secrets(str(text or ""))
    out = _WIN_USER_PATH_RE.sub(r"\1[USER]", out)
    out = _POSIX_USER_PATH_RE.sub(r"\1[USER]", out)
    users = _collect_local_usernames() | set(_SENSITIVE_USERS)
    if extra_usernames:
        users |= {str(u).strip() for u in extra_usernames if str(u).strip() and len(str(u).strip()) >= 2}
    for u in sorted(users, key=len, reverse=True):
        out = re.sub(rf"(?i)\b{re.escape(u)}\b", "[REDACTED_USER]", out)
    return out


def sanitize_value(obj, extra_usernames: list[str] | set[str] | None = None):
    """Recursively sanitize dicts/lists/strings, masking any credential-named keys."""
    if isinstance(obj, dict):
        clean = {}
        for k, v in obj.items():
            ks = str(k)
            if _SENSITIVE_KEY_RE.search(ks):
                clean[ks] = "[REDACTED]"
            else:
                clean[ks] = sanitize_value(v, extra_usernames=extra_usernames)
        return clean
    if isinstance(obj, (list, tuple)):
        return [sanitize_value(x, extra_usernames=extra_usernames) for x in obj]
    if isinstance(obj, (int, float, bool)) or obj is None:
        return obj
    return sanitize_text(str(obj), extra_usernames=extra_usernames)


def _rotate_if_needed(path: Path, max_bytes: int = MAX_LOG_BYTES) -> None:
    try:
        if not path.is_file() or path.stat().st_size < max_bytes:
            return
        for idx in range(MAX_BACKUPS, 0, -1):
            src = path.with_name(f"{path.name}.{idx}")
            dst = path.with_name(f"{path.name}.{idx + 1}")
            if src.is_file():
                if idx == MAX_BACKUPS:
                    src.unlink(missing_ok=True)
                else:
                    src.replace(dst)
        path.replace(path.with_name(f"{path.name}.1"))
    except Exception:
        pass


def _append_jsonl(path: Path, rec: dict, max_bytes: int = MAX_LOG_BYTES) -> None:
    """Thread-safe sanitized event append into cline_*.log with user-only ACL (zero separate .jsonl files)."""
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_if_needed(path, max_bytes=max_bytes)
        is_new = not path.is_file()
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(_EVENT_PREFIX + json.dumps(rec, ensure_ascii=True) + "\n")
        if is_new:
            vault.tighten_file_acl(path)


def log_event(
    category: str,
    action: str,
    status: str = "ok",
    details: dict | None = None,
    duration_ms: float | None = None,
    log_dir: Path | None = None,
    extra_usernames: list[str] | set[str] | None = None,
    max_bytes: int = MAX_LOG_BYTES,
    project_dir: str | Path | None = None,
    task_dir: str | Path | None = None,
) -> dict:
    """Append one sanitized event record to the active Logs\\cline_*.log (and mirror to Project/Task Logs\\cline_*.log on errors)."""
    rec = {
        "ts": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "level": "error" if status == "error" else ("warn" if status == "warn" else "info"),
        "category": sanitize_text(category, extra_usernames),
        "action": sanitize_text(action, extra_usernames),
        "status": sanitize_text(status, extra_usernames),
        "details": sanitize_value(details or {}, extra_usernames=extra_usernames),
    }
    if duration_ms is not None:
        rec["duration_ms"] = round(float(duration_ms), 1)
    primary_target = events_log_path(log_dir)
    _append_jsonl(primary_target, rec, max_bytes=max_bytes)
    if rec["level"] == "error":
        mirror_error_to_workspace_logs(
            rec, project_dir=project_dir, task_dir=task_dir, max_bytes=max_bytes, skip_path=primary_target,
        )
    return rec


def mirror_error_to_workspace_logs(
    rec: dict,
    project_dir: str | Path | None = None,
    task_dir: str | Path | None = None,
    max_bytes: int = MAX_LOG_BYTES,
    skip_path: Path | None = None,
) -> list[Path]:
    """Mirror a sanitized error record into <Task>\\Logs\\cline_*.log and <Project>\\Logs\\cline_*.log (zero errors.jsonl)."""
    written: list[Path] = []
    seen: set[str] = set()
    if skip_path is not None:
        try:
            seen.add(str(skip_path.resolve()).lower())
        except Exception:
            seen.add(str(skip_path).lower())
    for d in (task_dir, project_dir):
        if not d or not str(d).strip():
            continue
        base = Path(d)
        if not base.is_dir():
            continue
        target = events_log_path(base / "Logs")
        try:
            key = str(target.resolve()).lower()
        except Exception:
            key = str(target).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            _append_jsonl(target, rec, max_bytes=max_bytes)
            written.append(target)
        except Exception:
            pass
    return written


def log_error(
    source: str,
    exc_or_msg,
    context: dict | None = None,
    log_dir: Path | None = None,
    project_dir: str | Path | None = None,
    task_dir: str | Path | None = None,
) -> dict:
    """Log an error or exception with sanitized message, mirroring to Task & Project Logs\\ folders."""
    if isinstance(exc_or_msg, BaseException):
        msg = f"{type(exc_or_msg).__name__}: {exc_or_msg}"
        tb = "".join(traceback.format_exception(type(exc_or_msg), exc_or_msg, exc_or_msg.__traceback__))[-800:]
    else:
        msg = str(exc_or_msg)
        tb = ""
    det = dict(context or {})
    det["error"] = msg
    if tb:
        det["trace"] = tb
    return log_event(
        "error", source, status="error", details=det, log_dir=log_dir,
        project_dir=project_dir, task_dir=task_dir,
    )


def read_recent_events(
    limit: int = 120,
    level: str = "",
    category: str = "",
    log_dir: Path | None = None,
) -> list[dict]:
    """Read newest sanitized event records from Logs\\cline_*.log filtered optionally by level/category."""
    p = events_log_path(log_dir)
    if not p.is_file():
        return []
    out: list[dict] = []
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    lv = (level or "").strip().lower()
    cat = (category or "").strip().lower()
    for ln in reversed(lines):
        s = ln.strip()
        if not s:
            continue
        if s.startswith(_EVENT_PREFIX.strip()):
            s = s[len(_EVENT_PREFIX.strip()):].strip()
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if lv and lv != "all" and str(obj.get("level", "")).lower() != lv:
            continue
        if cat and cat != "all" and str(obj.get("category", "")).lower() != cat:
            continue
        out.append(obj)
        if len(out) >= limit:
            break
    return out


def clear_logs(log_dir: Path | None = None) -> int:
    """Delete active and rotated cline_*.log (and any legacy .jsonl) files cleanly."""
    base = Path(log_dir) if log_dir is not None else default_log_dir()
    removed = 0
    with _LOCK:
        try:
            key = str(base.resolve()).lower()
        except Exception:
            key = str(base).lower()
        _ACTIVE_CLINE_LOGS.pop(key, None)
        if base.is_dir():
            for pat in ("cline_*.log*", "hub_events.jsonl*", "errors.jsonl*", "remote_actions.jsonl*", "oi_actions.jsonl*"):
                for cand in base.glob(pat):
                    if cand.is_file():
                        try:
                            cand.unlink()
                            removed += 1
                        except OSError:
                            pass
    return removed


def export_regression_cases(out_path: Path, log_dir: Path | None = None, limit: int = 25) -> int:
    """Merge sanitized recent routing/error/outcome snapshots into regression_cases.json."""
    existing = {"version": 1, "cases": []}
    if out_path.is_file():
        try:
            doc = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("cases"), list):
                existing = doc
        except Exception:
            pass
    seen_ids = {str(c.get("id") or "") for c in existing["cases"]}
    events = read_recent_events(limit=200, log_dir=log_dir)
    added = 0
    for ev in events:
        cat = str(ev.get("category") or "")
        act = str(ev.get("action") or "")
        if cat not in ("llm", "project", "task", "error"):
            continue
        cid = f"cap_{ev.get('ts', '')}_{cat}_{act}".replace(":", "").replace("-", "")
        if cid in seen_ids:
            continue
        existing["cases"].append({
            "id": cid,
            "kind": "captured_event",
            "category": cat,
            "action": act,
            "expected_status": ev.get("status", "ok"),
            "details": sanitize_value(ev.get("details") or {}),
        })
        seen_ids.add(cid)
        added += 1
        if added >= limit:
            break
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(existing, indent=2), encoding="utf-8", newline="\n")
    return added


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="DevHub sanitized logger utility")
    ap.add_argument("--export-regression", default="", help="Path to regression_cases.json to update")
    args = ap.parse_args()
    if args.export_regression:
        n = export_regression_cases(Path(args.export_regression))
        print(f"Exported {n} sanitized regression case(s) to {args.export_regression}")
