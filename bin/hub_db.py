"""Lightweight SQLite store for Dev & SysAdmin Hub Projects, Tasks & application state.

Database lives at %LOCALAPPDATA%\\DevHub\\hub.db (user-only ACL, zero external packages).
Confidential credentials (usernames, passwords, API keys) are NEVER stored here; they
remain exclusively in the per-user Windows DPAPI vault (hub_vault.py).
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import getpass
import json
import os
import re
import socket
import sqlite3
from pathlib import Path

import hub_vault as vault

STATUSES = (
    "Not Started",
    "Scheduled",
    "Started",
    "In Progress",
    "On Schedule",
    "Not On Schedule",
    "Completed",
    "Cancelled",
)

ACTION_STATUSES = (
    "Not Started",
    "Scheduled",
    "In Progress",
    "Completed",
    "Failed",
    "Cancelled",
)

VERIFICATION_STATUSES = (
    "Not Checked",
    "Passed",
    "Needs Checking",
    "Failed",
)

VERIFICATION_BRAG: dict[str, str] = {
    "Not Checked": "",
    "Passed": "Green",
    "Needs Checking": "Amber",
    "Failed": "Red",
}

ACTION_TYPES = (
    "command",
    "llm_prompt",
    "cline_tool",
    "verification",
    "manual",
)

BRAGS = ("", "Blue", "Green", "Amber", "Red")

AUDIT_COLUMNS = ("updated_by", "updated_from", "updated_at")

TERMINAL_COMPLETION_STATUSES = ("Completed", "Cancelled")

_CACHED_UPDATED_FROM: str | None = None


def get_audit_user() -> str:
    """Return current OS login ID for lightweight audit stamping."""
    try:
        u = getpass.getuser()
        if u and u.strip():
            return u.strip()
    except Exception:
        pass
    return (os.environ.get("USERNAME") or os.environ.get("USER") or "system").strip() or "system"


def get_audit_source() -> str:
    """Return cached 'HOSTNAME (local_ip)' workstation identifier for audit stamping."""
    global _CACHED_UPDATED_FROM
    if _CACHED_UPDATED_FROM:
        return _CACHED_UPDATED_FROM
    host = (socket.gethostname() or os.environ.get("COMPUTERNAME") or "localhost").strip() or "localhost"
    ip = ""
    try:
        cand = socket.gethostbyname(host)
        if cand and not cand.startswith("127."):
            ip = cand
    except Exception:
        ip = ""
    if not ip:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("192.0.2.1", 80))
                cand = s.getsockname()[0]
                if cand:
                    ip = cand
            finally:
                s.close()
        except Exception:
            ip = "127.0.0.1"
    _CACHED_UPDATED_FROM = f"{host} ({ip})" if ip else host
    return _CACHED_UPDATED_FROM


def get_audit_context(ts: str = "") -> tuple[str, str, str]:
    """Return (updated_by, updated_from, updated_at) audit stamp tuple."""
    now_iso = ts or _dt.datetime.now().isoformat(timespec="seconds")
    return (get_audit_user(), get_audit_source(), now_iso)

HISTORY_TRACKED_FIELDS = (
    "status", "brag", "target_date", "actual_date", "comments",
    "parent_project_id", "inherit_parent_config",
)
LOCKED_PROJECT_FIELDS = ("platform", "config_json")
LOCKED_TASK_FIELDS = (
    "platform", "inherit_parent_config", "config_override_json",
    "llm_provider", "llm_model", "llm_base_url",
)
TEST_LEVELS = ("unit", "integration", "regression", "release")
TEST_SCOPES = ("control", "form", "task", "project")
SAFETY_MODES = ("readonly", "sandbox", "mocked_stub")
RELEASE_GATES = ("minor", "major")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def default_db_path() -> Path:
    import hub_paths as _hp
    return _hp.get_default_db_path()


@contextlib.contextmanager
def _connect(db_path: Path | None = None):
    p = db_path or default_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    is_new = not p.is_file()
    con = sqlite3.connect(str(p), timeout=5.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON;")
    if is_new:
        vault.tighten_file_acl(p)
    try:
        with con:
            yield con
    finally:
        con.close()


DEFAULT_LOOKUP_VALUES: tuple[tuple[str, str, str, str, int, int, str], ...] = (
    ("project_status", "Not Started", "Not Started", "", 0, 10, "Project has not started"),
    ("project_status", "Scheduled", "Scheduled", "", 0, 20, "Project is scheduled"),
    ("project_status", "Started", "Started", "Green", 0, 30, "Project has started"),
    ("project_status", "In Progress", "In Progress", "Green", 0, 40, "Project work is underway"),
    ("project_status", "On Schedule", "On Schedule", "Green", 0, 50, "Project is on schedule"),
    ("project_status", "Not On Schedule", "Not On Schedule", "Amber", 0, 60, "Project is behind schedule"),
    ("project_status", "Completed", "Completed", "Blue", 1, 70, "All child tasks & sub-projects Completed/Cancelled"),
    ("project_status", "Cancelled", "Cancelled", "", 1, 80, "Project cancelled"),
    ("task_status", "Not Started", "Not Started", "", 0, 10, "Task has not started"),
    ("task_status", "Scheduled", "Scheduled", "", 0, 20, "Task is scheduled"),
    ("task_status", "Started", "Started", "Green", 0, 30, "Task has started"),
    ("task_status", "In Progress", "In Progress", "Green", 0, 40, "Task is in progress"),
    ("task_status", "On Schedule", "On Schedule", "Green", 0, 50, "Task is on schedule"),
    ("task_status", "Not On Schedule", "Not On Schedule", "Amber", 0, 60, "Task is behind schedule"),
    ("task_status", "Completed", "Completed", "Blue", 1, 70, "Task & all child actions Completed/Cancelled"),
    ("task_status", "Failed", "Failed", "Red", 0, 80, "Task failed"),
    ("task_status", "Cancelled", "Cancelled", "", 1, 90, "Task cancelled"),
    ("action_status", "Not Started", "Not Started", "", 0, 10, "Action not started"),
    ("action_status", "Scheduled", "Scheduled", "", 0, 20, "Action scheduled"),
    ("action_status", "In Progress", "In Progress", "Green", 0, 30, "Action running"),
    ("action_status", "Completed", "Completed", "Blue", 1, 40, "Action completed"),
    ("action_status", "Failed", "Failed", "Red", 0, 50, "Action failed"),
    ("action_status", "Cancelled", "Cancelled", "", 1, 60, "Action cancelled"),
    ("verification_status", "Not Checked", "Not Checked", "", 0, 10, "Not verified yet"),
    ("verification_status", "Passed", "Passed", "Green", 0, 20, "Automatic verification passed"),
    ("verification_status", "Needs Checking", "Needs Checking", "Amber", 0, 30, "Needs manual review"),
    ("verification_status", "Failed", "Failed", "Red", 0, 40, "Automatic verification failed"),
    ("brag", "", "(None)", "", 0, 10, "No BRAG set"),
    ("brag", "Blue", "Blue", "Blue", 0, 20, "Completed"),
    ("brag", "Green", "Green", "Green", 0, 30, "Passed / Healthy"),
    ("brag", "Amber", "Amber", "Amber", 0, 40, "Needs Checking / Warning"),
    ("brag", "Red", "Red", "Red", 0, 50, "Failed / Critical"),
    ("action_type", "command", "Command", "", 0, 10, "Shell or remote command"),
    ("action_type", "llm_prompt", "LLM Prompt", "", 0, 20, "Direct LLM prompt"),
    ("action_type", "cline_tool", "Cline Agent Tool", "", 0, 30, "Cline tool action"),
    ("action_type", "verification", "Verification Check", "", 0, 40, "Read-only verification"),
    ("action_type", "manual", "Manual Action", "", 0, 50, "Manual operator action"),
    ("platform", "SysAdmin", "SysAdmin", "", 0, 10, "Remote SysAdmin"),
    ("platform", "WordPress & Websites", "WordPress & Websites", "", 0, 20, "WordPress & web"),
    ("platform", "Python", "Python", "", 0, 30, "Python automation"),
    ("platform", "PHP", "PHP", "", 0, 35, "Modern PHP 8.x & Xdebug"),
    ("platform", "C / C++", "C / C++", "", 0, 38, "Modern C / C++ & CMake"),
    ("platform", "Excel VBA", "Excel VBA", "", 0, 40, "Excel VBA"),
    ("platform", "C# / VB.NET", "C# / VB.NET", "", 0, 50, ".NET projects"),
    ("service_app", "WordPress", "WordPress", "", 0, 10, "WordPress CMS"),
    ("service_app", "Apache", "Apache", "", 0, 20, "Apache HTTP Server"),
    ("service_app", "Nginx", "Nginx", "", 0, 30, "Nginx Web / Proxy"),
    ("service_app", "PHP / Xdebug", "PHP / Xdebug", "", 0, 40, "PHP runtime & Xdebug :9003"),
    ("service_app", "MySQL", "MySQL", "", 0, 50, "MySQL / MariaDB"),
    ("service_app", "PostgreSQL", "PostgreSQL", "", 0, 60, "PostgreSQL DB"),
    ("service_app", "SQLite", "SQLite", "", 0, 70, "SQLite DB"),
    ("service_app", "SSH", "SSH", "", 0, 80, "OpenSSH Server"),
    ("service_app", "WinRM", "WinRM", "", 0, 90, "Windows Remote Management"),
    ("service_app", "Docker", "Docker", "", 0, 100, "Docker Engine / Containers"),
    ("service_app", "REST API", "REST API", "", 0, 110, "HTTP/HTTPS API Service"),
    ("llm_tier", "Local", "Local", "", 0, 10, "Local workstation LLM"),
    ("llm_tier", "LAN", "LAN", "", 0, 20, "LAN LLM server"),
    ("llm_tier", "Cloud", "Cloud", "", 0, 30, "Cloud LLM API"),
    ("llm_provider", "openai", "OpenAI-Compatible", "", 0, 10, "OpenAI-compatible server"),
    ("llm_provider", "gemini", "Google Gemini", "", 0, 20, "Google Gemini API"),
    ("test_level", "unit", "Unit", "", 0, 10, "Unit test"),
    ("test_level", "integration", "Integration", "", 0, 20, "Integration test"),
    ("test_level", "regression", "Regression", "", 0, 30, "Regression pack"),
    ("test_level", "release", "Release", "", 0, 40, "Release gate"),
    ("test_scope", "control", "Control", "", 0, 10, "Control scope"),
    ("test_scope", "form", "Form", "", 0, 20, "Form scope"),
    ("test_scope", "task", "Task", "", 0, 30, "Task scope"),
    ("test_scope", "project", "Project", "", 0, 40, "Project scope"),
    ("safety_mode", "readonly", "Read-Only", "", 0, 10, "Read-only check"),
    ("safety_mode", "sandbox", "Sandbox", "", 0, 20, "Isolated temp sandbox"),
    ("safety_mode", "mocked_stub", "Mocked Stub", "", 0, 30, "Safe mocked stub"),
    ("release_gate", "minor", "Minor", "", 0, 10, "Minor release"),
    ("release_gate", "major", "Major", "", 0, 20, "Major release"),
    ("change_type", "edit", "Edit", "", 0, 10, "User or API edit"),
    ("change_type", "rollup_warning", "Roll-up Warning", "Amber", 0, 20, "Schedule slippage warning"),
    ("change_type", "auto_rollup", "Auto Roll-up", "Blue", 0, 30, "Automatic completion roll-up"),
    ("test_run_status", "RUNNING", "RUNNING", "Amber", 0, 10, "Running"),
    ("test_run_status", "PASS", "PASS", "Green", 1, 20, "Passed"),
    ("test_run_status", "FAIL", "FAIL", "Red", 1, 30, "Failed"),
    ("test_run_status", "SKIP", "SKIP", "", 1, 40, "Skipped"),
    ("target_type", "computer", "Computer", "", 0, 10, "Local or remote host computer"),
    ("target_type", "connection", "Connection", "", 0, 20, "SSH, WinRM, or network connection"),
    ("target_type", "url", "URL", "", 0, 30, "Web URL or API endpoint"),
    ("target_type", "folder", "Folder", "", 0, 40, "Local or remote directory path"),
    ("target_type", "database", "Database", "", 0, 50, "Database instance or file"),
    ("target_type", "service", "Service", "", 0, 60, "System or web service"),
    ("target_protocol", "local", "Local", "", 0, 10, "Local workstation shell"),
    ("target_protocol", "winrm", "WinRM", "", 0, 20, "Windows Remote Management"),
    ("target_protocol", "ssh-dpapi", "OpenSSH (DPAPI)", "", 0, 30, "Native OpenSSH with DPAPI"),
    ("target_protocol", "ssh-key", "OpenSSH (Key)", "", 0, 40, "Managed OpenSSH key"),
    ("target_protocol", "https", "HTTPS", "", 0, 50, "HTTPS web endpoint"),
    ("target_protocol", "http", "HTTP", "", 0, 60, "HTTP web endpoint"),
    ("target_protocol", "smb", "SMB", "", 0, 70, "Network share"),
    ("target_protocol", "mysql", "MySQL / MariaDB", "", 0, 80, "MySQL/MariaDB database"),
    ("target_protocol", "sqlite", "SQLite", "", 0, 90, "SQLite database"),
    ("target_protocol", "other", "Other", "", 0, 100, "Other protocol"),
    ("target_os", "Windows", "Windows", "", 0, 10, "Windows OS"),
    ("target_os", "Linux", "Linux", "", 0, 20, "Linux OS"),
    ("target_os", "macOS", "macOS", "", 0, 30, "macOS"),
    ("target_os", "Web", "Web", "", 0, 40, "Web / HTTP target"),
    ("target_os", "Other", "Other", "", 0, 50, "Other OS / platform"),
    ("target_role", "primary", "Primary", "", 0, 10, "Primary target"),
    ("target_role", "secondary", "Secondary", "", 0, 20, "Secondary target"),
    ("target_role", "staging", "Staging", "", 0, 30, "Staging environment"),
    ("target_role", "production", "Production", "", 0, 40, "Production environment"),
    ("target_role", "folder", "Folder", "", 0, 50, "Project / workspace folder"),
    ("target_role", "reference", "Reference", "", 0, 60, "Read-only reference target"),
    ("test_status", "Not Started", "Not Started", "", 0, 10, "Test not started"),
    ("test_status", "Scheduled", "Scheduled", "", 0, 20, "Test scheduled"),
    ("test_status", "In Progress", "In Progress", "Green", 0, 30, "Test executing"),
    ("test_status", "Passed", "Passed", "Green", 1, 40, "Test passed"),
    ("test_status", "Failed", "Failed", "Red", 0, 50, "Test failed"),
    ("test_status", "Blocked", "Blocked", "Amber", 0, 60, "Test blocked"),
    ("test_status", "Cancelled", "Cancelled", "", 1, 70, "Test cancelled"),
    ("test_action_type", "setup", "Setup", "", 0, 10, "Test fixture / precondition"),
    ("test_action_type", "command", "Command", "", 0, 20, "Command execution step"),
    ("test_action_type", "ui_action", "UI Action", "", 0, 30, "GUI interaction step"),
    ("test_action_type", "assertion", "Assertion", "", 0, 40, "Expected result assertion"),
    ("test_action_type", "verification", "Verification", "", 0, 50, "Read-only verification"),
    ("test_action_type", "mocked_stub", "Mocked Stub", "", 0, 60, "Safe non-destructive stub"),
    ("test_action_type", "teardown", "Teardown", "", 0, 70, "Cleanup step"),
    ("test_action_type", "manual", "Manual Check", "", 0, 80, "Manual operator check"),
)


def _ensure_columns(con: sqlite3.Connection, table: str, specs: list[tuple[str, str]]) -> None:
    existing = {str(r[1]).lower() for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()}
    for col, col_def in specs:
        if col.lower() not in existing:
            con.execute(f'ALTER TABLE "{table}" ADD COLUMN "{col}" {col_def}')


def get_lookup_values(category: str, active_only: bool = True, db_path: Path | None = None) -> list[dict]:
    """Return ordered lookup entries for a category from built-in Python constants."""
    cat = str(category or "").strip()
    out = [
        {
            "category": c, "code": code, "label": lbl, "brag_color": brag,
            "is_terminal": term, "sort_order": sorder, "active": 1, "description": desc,
        }
        for c, code, lbl, brag, term, sorder, desc in DEFAULT_LOOKUP_VALUES
        if c == cat
    ]
    out.sort(key=lambda x: (x["sort_order"], x["code"].lower()))
    return out


def list_lookup_categories(db_path: Path | None = None) -> list[str]:
    """Return distinct lookup categories from built-in Python constants."""
    return sorted({c for c, *_ in DEFAULT_LOOKUP_VALUES})


_TASK_DATE_PREFIX_RE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})(?:\s*[-–—:]\s*|\s+)(.+?)\s*$")


def split_task_date_prefix(raw_title: str) -> tuple[str, str]:
    """Strip a leading 'YYYY-MM-DD - ' date prefix from a Task Name, returning (extracted_date, clean_title)."""
    s = str(raw_title or "").strip()
    if not s:
        return "", ""
    m = _TASK_DATE_PREFIX_RE.match(s)
    if m and m.group(2).strip():
        return m.group(1).strip(), m.group(2).strip()
    return "", s


def _clean_task_titles_in_conn(con: sqlite3.Connection) -> int:
    """Idempotently remove baked-in leading YYYY-MM-DD date prefixes from tasks.title (preserving date in created_date)."""
    changed = 0
    try:
        rows = con.execute("SELECT id, title, created_date FROM tasks WHERE title LIKE '20__-__-__%'").fetchall()
        for r in rows:
            pdate, clean = split_task_date_prefix(str(r["title"] or ""))
            if not pdate or clean == str(r["title"] or "").strip():
                continue
            cur_cd = str(r["created_date"] or "").strip()[:10]
            new_cd = pdate if (not cur_cd or pdate < cur_cd) else cur_cd
            con.execute(
                "UPDATE tasks SET title = ?, created_date = ? WHERE id = ?",
                (clean, new_cd, int(r["id"])),
            )
            changed += 1
    except Exception:
        pass
    try:
        erows = con.execute("SELECT id, title, created_at FROM enhancements WHERE title LIKE '20__-__-__%'").fetchall()
        for r in erows:
            pdate, clean = split_task_date_prefix(str(r["title"] or ""))
            if not pdate or clean == str(r["title"] or "").strip():
                continue
            cur_ca = str(r["created_at"] or "").strip()
            new_ca = pdate if (not cur_ca) else cur_ca
            con.execute(
                "UPDATE enhancements SET title = ?, created_at = ? WHERE id = ?",
                (clean, new_ca, int(r["id"])),
            )
            changed += 1
    except Exception:
        pass
    return changed


def clean_task_titles_db(db_path: Path | None = None) -> int:
    """Clean leading YYYY-MM-DD date prefixes from stored Task / Enhancement titles in SQLite."""
    p = db_path or default_db_path()
    with _connect(p) as con:
        return _clean_task_titles_in_conn(con)


def init_db(db_path: Path | None = None) -> Path:
    """Create or migrate hub.db to the clean 6-table Core schema and return the database Path."""
    import hub_db_v3 as _v3

    p = db_path or default_db_path()
    migrated = False
    with _connect(p) as con:
        audit = get_audit_context()
        migrated = _v3.init_v3_db(con, audit)
        _clean_task_titles_in_conn(con)
    if migrated:
        try:
            con_v = sqlite3.connect(str(p), timeout=5.0)
            try:
                con_v.execute("VACUUM")
            finally:
                con_v.close()
        except Exception:
            pass
    return p


def _norm_path(p: str) -> str:
    return str(Path(p)) if (p or "").strip() else ""


def set_kv(key: str, value: str, db_path: Path | None = None) -> None:
    init_db(db_path)
    ub, uf, ua = get_audit_context()
    with _connect(db_path) as con:
        con.execute(
            "INSERT INTO settings(key, value, updated_by, updated_from, updated_at) VALUES(?, ?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by, "
            "updated_from = excluded.updated_from, updated_at = excluded.updated_at",
            (str(key), str(value), ub, uf, ua),
        )


def get_kv(key: str, default: str = "", db_path: Path | None = None) -> str:
    init_db(db_path)
    with _connect(db_path) as con:
        row = con.execute("SELECT value FROM settings WHERE key = ?", (str(key),)).fetchone()
        return str(row["value"]) if row else default


def get_project_by_id(project_id: int, db_path: Path | None = None) -> dict | None:
    init_db(db_path)
    with _connect(db_path) as con:
        row = con.execute("SELECT * FROM projects WHERE id = ?", (int(project_id),)).fetchone()
        return dict(row) if row else None


def get_task_by_id(task_id: int, db_path: Path | None = None) -> dict | None:
    init_db(db_path)
    with _connect(db_path) as con:
        row = con.execute(
            "SELECT t.*, p.folder_path AS project_folder, p.title AS project_title "
            "FROM tasks t JOIN projects p ON p.id = t.project_id WHERE t.id = ?",
            (int(task_id),),
        ).fetchone()
        return dict(row) if row else None


def upsert_project(
    folder_path: str,
    title: str,
    platform: str = "IT Services",
    description: str = "",
    created_date: str = "",
    target_date: str | None = None,
    actual_date: str | None = None,
    status: str | None = None,
    brag: str | None = None,
    comments: str | None = None,
    db_path: Path | None = None,
) -> dict:
    """Insert or sync a Project record while preserving user-edited management fields."""
    init_db(db_path)
    fp = _norm_path(folder_path)
    ub, uf, now_iso = get_audit_context()
    today = _dt.date.today().isoformat()
    with _connect(db_path) as con:
        cur = con.execute("SELECT * FROM projects WHERE lower(folder_path) = lower(?)", (fp,)).fetchone()
        if cur is None:
            con.execute(
                """
                INSERT INTO projects(
                    folder_path, title, platform, created_date, description,
                    target_date, actual_date, status, brag, comments,
                    updated_by, updated_from, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fp, (title or Path(fp).name or "Project").strip(),
                    platform or "SysAdmin", created_date or today,
                    vault.redact_secrets(description),
                    target_date or "", actual_date or "",
                    status or "In Progress",
                    brag if brag is not None else "Green",
                    vault.redact_secrets(comments or ""), ub, uf, now_iso,
                ),
            )
        else:
            con.execute(
                """
                UPDATE projects
                SET title = ?, platform = ?,
                    description = CASE WHEN ? != '' AND description = '' THEN ? ELSE description END,
                    target_date = COALESCE(?, target_date),
                    actual_date = COALESCE(?, actual_date),
                    status = COALESCE(?, status),
                    brag = COALESCE(?, brag),
                    comments = COALESCE(?, comments),
                    updated_by = ?, updated_from = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    (title or cur["title"]).strip(), platform or cur["platform"],
                    description, vault.redact_secrets(description),
                    target_date, actual_date, status, brag,
                    vault.redact_secrets(comments) if comments is not None else None,
                    ub, uf, now_iso, cur["id"],
                ),
            )
        row = con.execute("SELECT * FROM projects WHERE lower(folder_path) = lower(?)", (fp,)).fetchone()
        proj_dict = dict(row) if row else {}
        if proj_dict and not (proj_dict.get("project_uuid") or "").strip():
            import uuid as _uuid
            pu = str(_uuid.uuid4())
            con.execute("UPDATE projects SET project_uuid = ? WHERE id = ?", (pu, int(proj_dict["id"])))
            proj_dict["project_uuid"] = pu
        return proj_dict


def set_project_properties(
    folder_path: str,
    *,
    subcategories: list[str] | tuple[str, ...] | None = None,
    scope_description: str | None = None,
    is_standalone_app: bool | None = None,
    preferred_ide: str | None = None,
    db_path: Path | None = None,
) -> bool:
    """Persist refined Project properties (Sub-Categories, Scope, Standalone App flag, Preferred IDE)."""
    init_db(db_path)
    fp = _norm_path(folder_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        cur = con.execute("SELECT id FROM projects WHERE lower(folder_path) = lower(?)", (fp,)).fetchone()
        if cur is None:
            return False
        subs_j = json.dumps([str(x).strip() for x in subcategories if str(x).strip()], ensure_ascii=False) if subcategories is not None else None
        con.execute(
            """
            UPDATE projects
            SET subcategories_json = COALESCE(?, subcategories_json),
                scope_description = COALESCE(?, scope_description),
                is_standalone_app = COALESCE(?, is_standalone_app),
                preferred_ide = COALESCE(?, preferred_ide),
                updated_by = ?, updated_from = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                subs_j,
                (vault.redact_secrets(scope_description.strip()) if scope_description is not None else None),
                (1 if is_standalone_app else 0) if is_standalone_app is not None else None,
                (str(preferred_ide).strip() if preferred_ide is not None else None),
                ub, uf, now_iso, int(cur["id"]),
            ),
        )
        return True


def get_custom_project_types(db_path: Path | None = None) -> list[str]:
    """Return user-added custom high-level Project Types stored in Hub settings."""
    raw = get_kv("custom_project_types", "[]", db_path=db_path)
    try:
        arr = json.loads(raw)
        if isinstance(arr, list):
            return [str(x).strip() for x in arr if str(x).strip()]
    except Exception:
        pass
    return []


def add_custom_project_type(type_name: str, db_path: Path | None = None) -> list[str]:
    """Persist a user-defined high-level Project Type and return the updated custom list."""
    clean = str(type_name or "").strip()
    cur = get_custom_project_types(db_path=db_path)
    if clean and clean not in cur:
        cur.append(clean)
        set_kv("custom_project_types", json.dumps(cur, ensure_ascii=False), db_path=db_path)
    return cur


def delete_project(project_id: int, db_path: Path | None = None) -> bool:
    """Remove a Project (and cascaded task/test rows) from SQLite without deleting any files on disk."""
    init_db(db_path)
    with _connect(db_path) as con:
        cur = con.execute("DELETE FROM projects WHERE id = ?", (int(project_id),))
        return cur.rowcount > 0


def get_closed_projects(db_path: Path | None = None) -> set[str]:
    """Return normalized lowercase folder paths of Projects explicitly closed by the user."""
    import json as _json
    raw = get_kv("closed_projects", "[]", db_path=db_path)
    try:
        arr = _json.loads(raw)
        if isinstance(arr, list):
            return {str(Path(x)).lower().rstrip("\\/") for x in arr if str(x).strip()}
    except Exception:
        pass
    return set()


def mark_project_closed(folder_path: str, closed: bool, db_path: Path | None = None) -> set[str]:
    """Track whether a Project folder was explicitly closed (skipped by auto-sync until reopened)."""
    import json as _json
    norm = str(Path(folder_path)).lower().rstrip("\\/") if (folder_path or "").strip() else ""
    cur = get_closed_projects(db_path=db_path)
    if norm:
        if closed:
            cur.add(norm)
        else:
            cur.discard(norm)
    set_kv("closed_projects", _json.dumps(sorted(cur)), db_path=db_path)
    return cur


def _parse_iso_date(val: str) -> _dt.date | None:
    s = (val or "").strip()
    if not _ISO_DATE_RE.match(s):
        return None
    try:
        return _dt.date.fromisoformat(s)
    except ValueError:
        return None


_MEM_ENTITY_HISTORY: dict[str, list[dict]] = {}


def _db_key_for_con(con: sqlite3.Connection) -> str:
    try:
        rows = con.execute("PRAGMA database_list").fetchall()
        for r in rows:
            if str(r[1]) == "main":
                return str(Path(r[2]).resolve()).lower() if r[2] else ":memory:"
    except Exception:
        pass
    return ":default:"


def _log_history(
    con: sqlite3.Connection,
    entity_type: str,
    entity_id: int,
    field_name: str,
    old_val: object,
    new_val: object,
    change_type: str = "edit",
    note: str = "",
    ts: str = "",
) -> None:
    """Record sanitized change event in lightweight session memory (zero SQLite history tables in v3)."""
    ub, uf, now_iso = get_audit_context(ts)
    title = ""
    try:
        tbl = "projects" if entity_type == "project" else "tasks"
        r = con.execute(f"SELECT title FROM {tbl} WHERE id = ?", (int(entity_id),)).fetchone()
        if r:
            title = str(r["title"] or "")
    except Exception:
        pass
    ev = {
        "entity_type": str(entity_type),
        "entity_id": int(entity_id),
        "entity_title": title,
        "field_name": str(field_name),
        "old_value": vault.redact_secrets(str("" if old_val is None else old_val)),
        "new_value": vault.redact_secrets(str("" if new_val is None else new_val)),
        "change_type": str(change_type or "edit"),
        "note": vault.redact_secrets(str(note or "")),
        "changed_at": now_iso,
        "updated_by": ub,
        "updated_from": uf,
    }
    key = _db_key_for_con(con)
    bucket = _MEM_ENTITY_HISTORY.setdefault(key, [])
    bucket.append(ev)
    if len(bucket) > 500:
        del bucket[:-500]


def _rollup_target_date_to_ancestors(
    con: sqlite3.Connection,
    start_project_id: int | None,
    new_target_date: str,
    source_label: str,
    ts: str = "",
) -> list[dict]:
    """Walk ancestor Projects; if child target_date exceeds parent target_date, extend parent & attach warning."""
    nd = _parse_iso_date(new_target_date)
    if nd is None or not start_project_id:
        return []
    ub, uf, now_iso = get_audit_context(ts)
    warnings: list[dict] = []
    visited: set[int] = set()
    cur_pid: int | None = int(start_project_id)
    while cur_pid and cur_pid not in visited:
        visited.add(cur_pid)
        prow = con.execute("SELECT * FROM projects WHERE id = ?", (cur_pid,)).fetchone()
        if not prow:
            break
        old_td = str(prow["target_date"] or "").strip()
        od = _parse_iso_date(old_td)
        if od is not None and nd > od:
            warn_msg = (
                f"[{now_iso[:16]}] Schedule slippage: {source_label} target date ({new_target_date}) "
                f"exceeded parent '{prow['title']}' scheduled completion ({old_td}); parent updated to {new_target_date}."
            )
            try:
                cur_warns = json.loads(prow["warnings_json"] or "[]")
                if not isinstance(cur_warns, list):
                    cur_warns = []
            except Exception:
                cur_warns = []
            w_obj = {
                "ts": now_iso, "project_id": cur_pid, "project_title": str(prow["title"]),
                "old_target_date": old_td, "new_target_date": new_target_date,
                "source": source_label, "message": warn_msg,
            }
            cur_warns.append(w_obj)
            con.execute(
                "UPDATE projects SET target_date = ?, warnings_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (new_target_date, json.dumps(cur_warns[-50:]), ub, uf, now_iso, cur_pid),
            )
            _log_history(
                con, "project", cur_pid, "target_date", old_td, new_target_date,
                change_type="rollup_warning", note=warn_msg, ts=now_iso,
            )
            warnings.append(w_obj)
        nxt = prow["parent_project_id"]
        cur_pid = int(nxt) if nxt is not None else None
    return warnings


def update_project_fields(project_id: int, fields: dict, db_path: Path | None = None) -> dict:
    """Save updates on a Project with immutability enforcement, history audit, and ancestor schedule roll-up."""
    init_db(db_path)
    allowed = (
        "title", "description", "target_date", "actual_date", "status", "brag",
        "comments", "platform", "parent_project_id", "config_json", "is_test_locked",
        "github_repo_url", "github_local_dir",
    )
    ub, uf, now_iso = get_audit_context()
    rollup_warnings: list[dict] = []
    with _connect(db_path) as con:
        cur = con.execute("SELECT * FROM projects WHERE id = ?", (int(project_id),)).fetchone()
        if not cur:
            return {}
        if str(fields.get("status") or "").strip() == "Completed":
            if "brag" not in fields:
                fields = dict(fields, brag="Blue")
            if "actual_date" not in fields and not str(cur["actual_date"] or "").strip():
                fields = dict(fields, actual_date=now_iso[:10])
        locked = bool(cur["is_test_locked"])
        sets, vals = [], []
        changed_pairs: list[tuple[str, object, object]] = []
        for k in allowed:
            if k not in fields:
                continue
            if k == "parent_project_id":
                v = None if fields[k] in (None, "", 0, "0") else int(fields[k])
                if v == int(project_id):
                    raise ValueError("A Project cannot be its own parent.")
                if v is not None:
                    chk = v
                    seen = {int(project_id)}
                    while chk is not None:
                        if chk in seen:
                            raise ValueError("Circular parent Project hierarchy is not allowed.")
                        seen.add(chk)
                        pr = con.execute("SELECT parent_project_id FROM projects WHERE id = ?", (chk,)).fetchone()
                        chk = int(pr["parent_project_id"]) if (pr and pr["parent_project_id"] is not None) else None
            elif k == "is_test_locked":
                v = 1 if fields[k] else 0
            elif k == "config_json":
                v = json.dumps(fields[k]) if isinstance(fields[k], dict) else str(fields[k] or "{}")
            else:
                raw = str(fields[k] or "").strip()
                v = vault.redact_secrets(raw) if k in ("description", "comments") else raw
            old_v = cur[k]
            if locked and k in LOCKED_PROJECT_FIELDS and str(v or "") != str(old_v or ""):
                raise ValueError(
                    f"Cannot modify '{k}' on Project '{cur['title']}' because it is linked to Testing (data integrity lock). "
                    "Governance fields (Status, BRAG, Dates, Comments) remain editable."
                )
            sets.append(f"{k} = ?")
            vals.append(v)
            if k in HISTORY_TRACKED_FIELDS:
                changed_pairs.append((k, old_v, v))
        if not sets:
            return dict(cur)
        sets.extend(["updated_by = ?", "updated_from = ?", "updated_at = ?"])
        vals.extend([ub, uf, now_iso, int(project_id)])
        con.execute(f"UPDATE projects SET {', '.join(sets)} WHERE id = ?", vals)
        for fk, ov, nv in changed_pairs:
            _log_history(con, "project", int(project_id), fk, ov, nv, change_type="edit", ts=now_iso)
        row = con.execute("SELECT * FROM projects WHERE id = ?", (int(project_id),)).fetchone()
        if row and "target_date" in fields and row["parent_project_id"] is not None:
            rollup_warnings = _rollup_target_date_to_ancestors(
                con, int(row["parent_project_id"]), str(row["target_date"] or ""),
                f"Sub-Project '{row['title']}'", ts=now_iso,
            )
        out = dict(row) if row else {}
        if rollup_warnings:
            out["rollup_warnings"] = rollup_warnings
        return out


def upsert_task(
    project_folder: str,
    task_dir: str,
    title: str,
    platform: str = "",
    created_date: str = "",
    description: str = "",
    target_date: str | None = None,
    actual_date: str | None = None,
    status: str | None = None,
    brag: str | None = None,
    comments: str | None = None,
    agent: str | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    llm_base_url: str | None = None,
    workspace_id: int | None = None,
    parent_task_id: int | None = None,
    item_type: str | None = None,
    priority: str | None = None,
    schedule_type: str | None = None,
    schedule_cadence: str | None = None,
    schedule_time: str | None = None,
    app_area: str | None = None,
    ui_element: str | None = None,
    cline_session_id: str | None = None,
    db_path: Path | None = None,
) -> dict:
    """Insert or sync a Task, Error Report, or Enhancement Request under its Workspace, Project, and/or Parent Task."""
    init_db(db_path)
    fp = _norm_path(project_folder)
    with _connect(db_path) as con:
        existing_p = con.execute("SELECT * FROM projects WHERE lower(folder_path) = lower(?)", (fp,)).fetchone()
    proj_rec = dict(existing_p) if existing_p else upsert_project(fp, Path(fp).name or "Project", platform=platform or "IT Services", db_path=db_path)
    pid = int(proj_rec["id"])
    td = _norm_path(task_dir)
    ub, uf, now_iso = get_audit_context()
    today = _dt.date.today().isoformat()
    eff_parent_tid = int(parent_task_id) if parent_task_id not in (None, "", 0, "0") else None
    norm_type = str(item_type or "").strip()
    if norm_type not in ("Task", "Issue", "Error Report", "Enhancement Request"):
        norm_type = ""
    norm_prio = str(priority or "").strip()
    if norm_prio not in ("High", "Medium", "Low"):
        norm_prio = ""
    norm_sched_t = str(schedule_type or "").strip().lower()
    if norm_sched_t in ("scheduled", "recurring"):
        norm_sched_t = "scheduled"
    elif norm_sched_t in ("one_off", "one-off", "single", "single execution"):
        norm_sched_t = "one_off"
    else:
        norm_sched_t = ""
    with _connect(db_path) as con:
        eff_ws = int(workspace_id) if workspace_id is not None else None
        if eff_ws is None:
            wrow = con.execute(
                "SELECT id FROM workspaces WHERE project_id = ? AND target_type = 'computer' ORDER BY is_default DESC, id ASC LIMIT 1",
                (pid,),
            ).fetchone()
            if not wrow:
                wrow = con.execute(
                    "SELECT id FROM workspaces WHERE target_type = 'computer' ORDER BY is_default DESC, id ASC LIMIT 1"
                ).fetchone()
            if wrow:
                eff_ws = int(wrow[0])
        cur = con.execute("SELECT * FROM tasks WHERE lower(task_dir) = lower(?)", (td,)).fetchone()
        if cur is None:
            st_val = status or ("Scheduled" if norm_sched_t == "scheduled" else "Open")
            act_val = actual_date if actual_date is not None else (today if st_val in ("Closed", "Completed") else "")
            con.execute(
                """
                INSERT INTO tasks(
                    project_id, workspace_id, parent_task_id, task_dir,
                    item_type, priority, schedule_type, schedule_cadence, schedule_time,
                    app_area, ui_element,
                    title, platform, created_date, description,
                    target_date, actual_date, status, brag, comments,
                    agent, cline_session_id, llm_provider, llm_model, llm_base_url,
                    updated_by, updated_from, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid, eff_ws, eff_parent_tid, td,
                    norm_type or "Task",
                    norm_prio or "Medium",
                    norm_sched_t or "one_off",
                    str(schedule_cadence or "").strip(),
                    str(schedule_time or "").strip(),
                    str(app_area or "").strip(),
                    str(ui_element or "").strip(),
                    (split_task_date_prefix(title or Path(td).name or "Task")[1] or "Task").strip(),
                    platform or proj_rec.get("platform", ""),
                    created_date or split_task_date_prefix(title or Path(td).name)[0] or today,
                    vault.redact_secrets(description),
                    target_date or "", act_val,
                    st_val,
                    brag if brag is not None else "",
                    vault.redact_secrets(comments or ""),
                    agent or "", str(cline_session_id or "").strip(),
                    llm_provider or "", llm_model or "", llm_base_url or "",
                    ub, uf, now_iso,
                ),
            )
        else:
            eff_act = actual_date
            if eff_act is None and status is not None:
                if status in ("Closed", "Completed"):
                    eff_act = str(cur["actual_date"] or "").strip() or today
                elif status in ("Open", "Scheduled", "In Progress", "Not Started", "Failed", "Blocked"):
                    eff_act = ""
            con.execute(
                """
                UPDATE tasks
                SET project_id = ?,
                    workspace_id = COALESCE(?, workspace_id),
                    parent_task_id = COALESCE(?, parent_task_id),
                    item_type = CASE WHEN ? != '' THEN ? ELSE item_type END,
                    priority = CASE WHEN ? != '' THEN ? ELSE priority END,
                    schedule_type = CASE WHEN ? != '' THEN ? ELSE schedule_type END,
                    schedule_cadence = COALESCE(?, schedule_cadence),
                    schedule_time = COALESCE(?, schedule_time),
                    app_area = COALESCE(?, app_area),
                    ui_element = COALESCE(?, ui_element),
                    title = ?, platform = CASE WHEN ? != '' THEN ? ELSE platform END,
                    description = CASE WHEN ? != '' THEN ? ELSE description END,
                    target_date = COALESCE(?, target_date),
                    actual_date = COALESCE(?, actual_date),
                    status = COALESCE(?, status),
                    brag = COALESCE(?, brag),
                    comments = COALESCE(?, comments),
                    agent = CASE WHEN ? != '' THEN ? ELSE agent END,
                    cline_session_id = COALESCE(?, cline_session_id),
                    llm_provider = CASE WHEN ? != '' THEN ? ELSE llm_provider END,
                    llm_model = CASE WHEN ? != '' THEN ? ELSE llm_model END,
                    llm_base_url = CASE WHEN ? != '' THEN ? ELSE llm_base_url END,
                    updated_by = ?, updated_from = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    pid, eff_ws, eff_parent_tid,
                    norm_type, norm_type,
                    norm_prio, norm_prio,
                    norm_sched_t, norm_sched_t,
                    (str(schedule_cadence).strip() if schedule_cadence is not None else None),
                    (str(schedule_time).strip() if schedule_time is not None else None),
                    (str(app_area).strip() if app_area is not None else None),
                    (str(ui_element).strip() if ui_element is not None else None),
                    (split_task_date_prefix(title or cur["title"])[1] or cur["title"]).strip(), platform, platform,
                    description, vault.redact_secrets(description),
                    target_date, eff_act, status, brag,
                    vault.redact_secrets(comments) if comments is not None else None,
                    agent or "", agent or "",
                    (str(cline_session_id).strip() if cline_session_id is not None else None),
                    llm_provider or "", llm_provider or "",
                    llm_model or "", llm_model or "",
                    llm_base_url or "", llm_base_url or "",
                    ub, uf, now_iso, cur["id"],
                ),
            )
        row = con.execute("SELECT * FROM tasks WHERE lower(task_dir) = lower(?)", (td,)).fetchone()
        return dict(row) if row else {}


def set_task_cline_session_id(
    *,
    task_id: int | None = None,
    task_dir: str = "",
    session_id: str = "",
    db_path: Path | None = None,
) -> bool:
    """Persist a Task's bound Cline session ID in SQLite."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    sid = str(session_id or "").strip()
    with _connect(db_path) as con:
        if task_id is not None:
            cur = con.execute(
                "UPDATE tasks SET cline_session_id=?, updated_by=?, updated_from=?, updated_at=? WHERE id=?",
                (sid, ub, uf, now_iso, int(task_id)),
            )
            return cur.rowcount > 0
        if task_dir:
            td = _norm_path(task_dir)
            cur = con.execute(
                "UPDATE tasks SET cline_session_id=?, updated_by=?, updated_from=?, updated_at=? WHERE lower(task_dir)=lower(?)",
                (sid, ub, uf, now_iso, td),
            )
            return cur.rowcount > 0
    return False


def update_task_fields(task_id: int, fields: dict, db_path: Path | None = None) -> dict:
    """Save updates on a Task with immutability enforcement, history audit, and ancestor schedule/completion roll-up."""
    init_db(db_path)
    allowed = (
        "workspace_id", "parent_task_id", "item_type", "priority",
        "schedule_type", "schedule_cadence", "schedule_time",
        "app_area", "ui_element",
        "title", "description", "target_date", "actual_date", "status", "brag",
        "comments", "platform", "agent", "cline_session_id", "llm_provider", "llm_model", "llm_base_url",
        "inherit_parent_config", "config_override_json", "is_test_locked",
        "verification_status", "verification_notes", "verified_at", "llm_slot",
    )
    ub, uf, now_iso = get_audit_context()
    rollup_warnings: list[dict] = []
    with _connect(db_path) as con:
        cur = con.execute("SELECT * FROM tasks WHERE id = ?", (int(task_id),)).fetchone()
        if not cur:
            return {}
        if str(fields.get("status") or "").strip() == "Completed":
            if "brag" not in fields:
                fields = dict(fields, brag="Blue")
            if "actual_date" not in fields and not str(cur["actual_date"] or "").strip():
                fields = dict(fields, actual_date=now_iso[:10])
        locked = bool(cur["is_test_locked"])
        sets, vals = [], []
        changed_pairs: list[tuple[str, object, object]] = []
        for k in allowed:
            if k not in fields:
                continue
            if k in ("inherit_parent_config", "is_test_locked"):
                v = 1 if fields[k] else 0
            elif k in ("workspace_id", "llm_slot"):
                v = None if fields[k] in (None, "") else int(fields[k])
            elif k == "config_override_json":
                v = json.dumps(fields[k]) if isinstance(fields[k], (dict, list)) else str(fields[k] or "{}")
            else:
                raw = str(fields[k] or "").strip()
                if k == "title":
                    raw = split_task_date_prefix(raw)[1] or raw
                v = vault.redact_secrets(raw) if k in (
                    "description", "comments", "action_description",
                    "command_issued", "response_text", "verification_notes",
                ) else raw
            old_v = cur[k]
            if locked and k in LOCKED_TASK_FIELDS and str(v or "") != str(old_v or ""):
                raise ValueError(
                    f"Cannot modify '{k}' on Task '{cur['title']}' because it is linked to Testing (data integrity lock). "
                    "Governance fields (Status, BRAG, Dates, Comments) remain editable."
                )
            sets.append(f"{k} = ?")
            vals.append(v)
            if k in HISTORY_TRACKED_FIELDS:
                changed_pairs.append((k, old_v, v))
        if not sets:
            return get_task_by_id(task_id, db_path=db_path) or {}
        sets.extend(["updated_by = ?", "updated_from = ?", "updated_at = ?"])
        vals.extend([ub, uf, now_iso, int(task_id)])
        con.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", vals)
        for fk, ov, nv in changed_pairs:
            _log_history(con, "task", int(task_id), fk, ov, nv, change_type="edit", ts=now_iso)
        trow = con.execute("SELECT * FROM tasks WHERE id = ?", (int(task_id),)).fetchone()
        if trow and "target_date" in fields and str(trow["target_date"] or "").strip():
            rollup_warnings = _rollup_target_date_to_ancestors(
                con, int(trow["project_id"]), str(trow["target_date"] or ""),
                f"Task '{trow['title']}'", ts=now_iso,
            )
    out = get_task_by_id(task_id, db_path=db_path) or {}
    if rollup_warnings:
        out["rollup_warnings"] = rollup_warnings
    return out


def sync_project_from_disk(project_dir: str, db_path: Path | None = None) -> dict | None:
    """Sync a Project folder (Project.md + all Tasks\\ subfolders) into SQLite non-destructively."""
    import hub_projects as hp

    p = Path(project_dir)
    if not p.is_dir():
        return None
    info = hp.load_project(str(p))
    if not info.get("exists"):
        return None
    desc = (info.get("context_prompt") or "").splitlines()[0][:240] if info.get("context_prompt") else ""
    proj_rec = upsert_project(
        str(p),
        info.get("name") or p.name,
        platform=info.get("platform") or "SysAdmin",
        description=desc,
        db_path=db_path,
    )
    upsert_project_test(
        str(p),
        platform=info.get("platform") or "SysAdmin",
        testing_md_path=str(p / "Testing.md"),
        db_path=db_path,
    )
    for t in hp.list_tasks(str(p)):
        upd = str(t.get("updated_at") or "")
        cdate = upd[:10] if len(upd) >= 10 else _dt.date.today().isoformat()
        tdesc = ""
        if t.get("turns"):
            tdesc = str(t["turns"][0][1]).splitlines()[0][:240]
        upsert_task(
            str(p),
            t["task_dir"],
            t["name"],
            platform=t.get("platform") or info.get("platform") or "",
            created_date=cdate,
            description=tdesc,
            agent=t.get("agent") or "",
            llm_provider=t.get("llm_provider") or "",
            llm_model=t.get("llm_model") or "",
            llm_base_url=t.get("llm_base_url") or "",
            db_path=db_path,
        )
    return proj_rec


def query_projects_and_tasks(
    search: str = "",
    status: str = "",
    brag: str = "",
    platform: str = "",
    include_deleted: bool = False,
    db_path: Path | None = None,
) -> list[dict]:
    """Return Projects with nested matching Tasks filtered by search text, Status, BRAG, and Platform."""
    init_db(db_path)
    q = (search or "").strip().lower()
    st_f = "" if status in ("", "All") else status
    br_f = "" if brag in ("", "All") else brag
    pf_f = "" if platform in ("", "All") else platform

    def _matches(rec: dict, is_project: bool) -> bool:
        if st_f and (rec.get("status") or "") != st_f:
            return False
        if br_f:
            want = "" if br_f == "None" else br_f
            if (rec.get("brag") or "") != want:
                return False
        if pf_f and (rec.get("platform") or "") != pf_f:
            return False
        if q:
            hay = " ".join(
                str(rec.get(k) or "")
                for k in ("title", "description", "comments", "status", "brag", "platform", "agent", "llm_model")
            ).lower()
            if q not in hay:
                return False
        return True

    del_sql = "" if include_deleted else "WHERE COALESCE(is_deleted, 0) = 0 "
    with _connect(db_path) as con:
        projs = [dict(r) for r in con.execute(f"SELECT * FROM projects {del_sql}ORDER BY updated_at DESC, title ASC").fetchall()]
        tasks_rows = [dict(r) for r in con.execute(f"SELECT * FROM tasks {del_sql}ORDER BY updated_at DESC, title ASC").fetchall()]

    by_pid: dict[int, list[dict]] = {}
    for t in tasks_rows:
        by_pid.setdefault(int(t["project_id"]), []).append(t)

    out: list[dict] = []
    has_filter = bool(q or st_f or br_f or pf_f)
    for pr in projs:
        p_tasks = by_pid.get(int(pr["id"]), [])
        if not has_filter:
            pr["tasks"] = p_tasks
            out.append(pr)
            continue
        matched_tasks = [t for t in p_tasks if _matches(t, is_project=False)]
        if _matches(pr, is_project=True) or matched_tasks:
            pr["tasks"] = matched_tasks if (matched_tasks or st_f or br_f or q) else p_tasks
            out.append(pr)
    return out


DEFAULT_CLOUD_LLM_PROVIDERS: tuple[dict, ...] = (
    {
        "name": "Google Gemini", "provider": "gemini", "base_url": "",
        "default_model": "gemini-2.5-flash", "context_window": 1000000, "max_tokens": 16384,
        "api_key_url": "https://aistudio.google.com/apikey", "sort_order": 10,
    },
    {
        "name": "OpenAI (ChatGPT)", "provider": "openai", "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o", "context_window": 128000, "max_tokens": 16384,
        "api_key_url": "https://platform.openai.com/api-keys", "sort_order": 20,
    },
    {
        "name": "OpenRouter", "provider": "openai", "base_url": "https://openrouter.ai/api/v1",
        "default_model": "anthropic/claude-sonnet-4", "context_window": 200000, "max_tokens": 16384,
        "api_key_url": "https://openrouter.ai/keys", "sort_order": 30,
    },
    {
        "name": "Anthropic (Claude)", "provider": "openai", "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-20250514", "context_window": 200000, "max_tokens": 8192,
        "api_key_url": "https://console.anthropic.com/settings/keys", "sort_order": 40,
    },
    {
        "name": "DeepSeek", "provider": "openai", "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat", "context_window": 128000, "max_tokens": 8192,
        "api_key_url": "https://platform.deepseek.com/api_keys", "sort_order": 50,
    },
    {
        "name": "Groq", "provider": "openai", "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile", "context_window": 128000, "max_tokens": 8192,
        "api_key_url": "https://console.groq.com/keys", "sort_order": 60,
    },
    {
        "name": "Mistral AI", "provider": "openai", "base_url": "https://api.mistral.ai/v1",
        "default_model": "mistral-large-latest", "context_window": 128000, "max_tokens": 16384,
        "api_key_url": "https://console.mistral.ai/api-keys/", "sort_order": 70,
    },
    {
        "name": "xAI (Grok)", "provider": "openai", "base_url": "https://api.x.ai/v1",
        "default_model": "grok-3", "context_window": 131072, "max_tokens": 16384,
        "api_key_url": "https://console.x.ai/", "sort_order": 80,
    },
    {
        "name": "Perplexity AI", "provider": "openai", "base_url": "https://api.perplexity.ai",
        "default_model": "sonar-pro", "context_window": 128000, "max_tokens": 8192,
        "api_key_url": "https://www.perplexity.ai/settings/api", "sort_order": 90,
    },
    {
        "name": "Together AI", "provider": "openai", "base_url": "https://api.together.xyz/v1",
        "default_model": "meta-llama/Llama-3.3-70B-Instruct-Turbo", "context_window": 128000, "max_tokens": 8192,
        "api_key_url": "https://api.together.xyz/settings/api-keys", "sort_order": 100,
    },
    {
        "name": "Fireworks AI", "provider": "openai", "base_url": "https://api.fireworks.ai/inference/v1",
        "default_model": "accounts/fireworks/models/deepseek-v3", "context_window": 128000, "max_tokens": 8192,
        "api_key_url": "https://fireworks.ai/account/api-keys", "sort_order": 110,
    },
    {
        "name": "Cohere", "provider": "openai", "base_url": "https://api.cohere.ai/compatibility/v1",
        "default_model": "command-a-03-2025", "context_window": 256000, "max_tokens": 8192,
        "api_key_url": "https://dashboard.cohere.com/api-keys", "sort_order": 120,
    },
)


DEFAULT_LLM_SLOTS: tuple[dict, ...] = (
    {
        "slot": 1, "name": "Local Workstation (Jan)", "tier": "Local",
        "provider": "openai", "base_url": "http://127.0.0.1:1337/v1",
        "model": "", "context_window": 32768, "max_tokens": 8192, "enabled": 1,
    },
    {
        "slot": 2, "name": "LAN Server (Dell-XEON)", "tier": "LAN",
        "provider": "openai", "base_url": "http://192.168.0.16:11434/v1",
        "model": "", "context_window": 32768, "max_tokens": 16384, "enabled": 1,
    },
    {
        "slot": 3, "name": "Cloud (Google Gemini)", "tier": "Cloud",
        "provider": "gemini", "base_url": "",
        "model": "gemini-4-neon", "context_window": 1000000, "max_tokens": 16384, "enabled": 1,
    },
)


def list_cloud_llm_providers(db_path: Path | None = None, enabled_only: bool = True) -> list[dict]:
    """Return popular Cloud LLM providers (built-in catalog + any custom entries in settings)."""
    base = [dict(p, enabled=1, requires_api_key=1) for p in DEFAULT_CLOUD_LLM_PROVIDERS]
    by_name = {p["name"].lower(): p for p in base}
    custom = _safe_json_loads(get_kv("custom_cloud_providers_json", "[]", db_path=db_path), [])
    for c in custom:
        if isinstance(c, dict) and c.get("name"):
            by_name[str(c["name"]).lower()] = dict(c)
    out = [p for p in by_name.values() if (not enabled_only) or int(p.get("enabled", 1))]
    out.sort(key=lambda x: (int(x.get("sort_order", 100)), str(x.get("name", "")).lower()))
    return out


def upsert_cloud_llm_provider(
    name: str,
    provider: str = "openai",
    base_url: str = "",
    default_model: str = "",
    context_window: int = 128000,
    max_tokens: int = 16384,
    api_key_url: str = "",
    sort_order: int = 200,
    enabled: bool = True,
    db_path: Path | None = None,
) -> dict:
    clean_name = (name or "").strip()
    if not clean_name:
        return {}
    ub, uf, now_iso = get_audit_context()
    rec = {
        "name": clean_name, "provider": (provider or "openai").strip().lower(),
        "base_url": (base_url or "").strip(), "default_model": (default_model or "").strip(),
        "context_window": int(context_window or 128000), "max_tokens": int(max_tokens or 16384),
        "api_key_url": (api_key_url or "").strip(), "requires_api_key": 1,
        "sort_order": int(sort_order), "enabled": 1 if enabled else 0,
        "updated_by": ub, "updated_from": uf, "updated_at": now_iso,
    }
    custom = _safe_json_loads(get_kv("custom_cloud_providers_json", "[]", db_path=db_path), [])
    custom = [c for c in custom if isinstance(c, dict) and str(c.get("name", "")).lower() != clean_name.lower()]
    custom.append(rec)
    set_kv("custom_cloud_providers_json", json.dumps(custom), db_path=db_path)
    return rec


def upsert_llm_server(
    name: str,
    tier: str,
    provider: str,
    base_url: str,
    default_model: str = "",
    context_window: int = 32768,
    max_tokens: int = 16384,
    source: str = "user",
    active: bool = True,
    db_path: Path | None = None,
) -> dict:
    clean_name = (name or "").strip()
    if not clean_name:
        return {}
    ub, uf, now_iso = get_audit_context()
    rec = {
        "name": clean_name,
        "tier": tier if tier in ("Local", "LAN", "Cloud") else "LAN",
        "provider": (provider or "openai").strip().lower(),
        "base_url": (base_url or "").strip(),
        "default_model": (default_model or "").strip(),
        "context_window": int(context_window or 32768),
        "max_tokens": int(max_tokens or 16384),
        "source": (source or "user").strip(),
        "active": 1 if active else 0,
        "updated_by": ub, "updated_from": uf, "updated_at": now_iso,
    }
    srvs = _safe_json_loads(get_kv("custom_llm_servers_json", "[]", db_path=db_path), [])
    prev = next((s for s in srvs if isinstance(s, dict) and str(s.get("name", "")).lower() == clean_name.lower()), None)
    if prev and not rec["default_model"] and prev.get("default_model"):
        rec["default_model"] = prev["default_model"]
    srvs = [s for s in srvs if isinstance(s, dict) and str(s.get("name", "")).lower() != clean_name.lower()]
    srvs.append(rec)
    set_kv("custom_llm_servers_json", json.dumps(srvs), db_path=db_path)
    return rec


def list_llm_servers(db_path: Path | None = None, active_only: bool = False) -> list[dict]:
    """Return all remembered LLM servers (from llms slots + custom settings, sorted Local -> LAN -> Cloud)."""
    by_name: dict[str, dict] = {}
    for s in load_llm_slots(db_path=db_path, seed_defaults=True):
        nm = (s.get("name") or "").strip()
        if nm and (s.get("base_url") or s.get("provider") == "gemini"):
            by_name[nm.lower()] = {
                "name": nm, "tier": s.get("tier") or "Local", "provider": s.get("provider") or "openai",
                "base_url": s.get("base_url") or "", "default_model": s.get("model") or "",
                "context_window": int(s.get("context_window") or 32768), "max_tokens": int(s.get("max_tokens") or 16384),
                "source": "user", "active": 1 if s.get("enabled", 1) else 0,
            }
    for s in _safe_json_loads(get_kv("custom_llm_servers_json", "[]", db_path=db_path), []):
        if isinstance(s, dict) and s.get("name"):
            by_name[str(s["name"]).lower()] = dict(s)
    rank = {"Local": 1, "LAN": 2, "Cloud": 3}
    out = [s for s in by_name.values() if (not active_only) or int(s.get("active", 1))]
    out.sort(key=lambda x: (rank.get(str(x.get("tier", "LAN")), 3), str(x.get("name", "")).lower()))
    return out


def load_llm_slots(db_path: Path | None = None, seed_defaults: bool = True) -> list[dict]:
    """Load configured LLM slots from SQLite llms table (seeds defaults ONLY when the table is completely empty)."""
    init_db(db_path)
    with _connect(db_path) as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM llms ORDER BY slot ASC").fetchall()]
        if not rows and seed_defaults:
            ub, uf, now_iso = get_audit_context()
            for d in DEFAULT_LLM_SLOTS:
                con.execute(
                    """
                    INSERT OR IGNORE INTO llms(
                        slot, name, tier, provider, base_url, model,
                        context_window, max_tokens, enabled,
                        updated_by, updated_from, updated_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        d["slot"], d["name"], d["tier"], d["provider"], d["base_url"],
                        d["model"], d["context_window"], d["max_tokens"], d["enabled"], ub, uf, now_iso,
                    ),
                )
            rows = [dict(r) for r in con.execute("SELECT * FROM llms ORDER BY slot ASC").fetchall()]
    return rows


def delete_llm_slots_above(max_slot: int = 1, db_path: Path | None = None) -> int:
    """Remove any unconfigured/extra LLM slots numbered above max_slot (used by First-Run Setup to keep only LLM 1)."""
    init_db(db_path)
    with _connect(db_path) as con:
        cur = con.execute("DELETE FROM llms WHERE slot > ?", (int(max_slot),))
        return int(cur.rowcount or 0)


def delete_llm_slot(slot: int, db_path: Path | None = None) -> int:
    """Delete a specific LLM slot (1..3) from SQLite llms table."""
    init_db(db_path)
    with _connect(db_path) as con:
        cur = con.execute("DELETE FROM llms WHERE slot = ?", (int(slot),))
        return int(cur.rowcount or 0)


def save_llm_slot(
    slot: int,
    name: str,
    tier: str,
    provider: str,
    base_url: str,
    model: str,
    context_window: int = 32768,
    max_tokens: int = 16384,
    enabled: bool = True,
    db_path: Path | None = None,
) -> dict:
    """Upsert an LLM slot (1..3) into SQLite llms table."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    clean_name = (name or f"LLM {slot}").strip()
    clean_tier = tier if tier in ("Local", "LAN", "Cloud") else "Local"
    clean_prov = (provider or "openai").strip().lower()
    clean_url = (base_url or "").strip()
    clean_model = (model or "").strip()
    with _connect(db_path) as con:
        con.execute(
            """
            INSERT INTO llms(
                slot, name, tier, provider, base_url, model,
                context_window, max_tokens, enabled,
                updated_by, updated_from, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(slot) DO UPDATE SET
                name = excluded.name, tier = excluded.tier, provider = excluded.provider,
                base_url = excluded.base_url, model = excluded.model,
                context_window = excluded.context_window, max_tokens = excluded.max_tokens,
                enabled = excluded.enabled,
                updated_by = excluded.updated_by, updated_from = excluded.updated_from, updated_at = excluded.updated_at
            """,
            (
                int(slot), clean_name, clean_tier, clean_prov, clean_url, clean_model,
                int(context_window or 32768), int(max_tokens or 16384),
                1 if enabled else 0, ub, uf, now_iso,
            ),
        )
        row = con.execute("SELECT * FROM llms WHERE slot = ?", (int(slot),)).fetchone()
    if clean_name and (clean_url or clean_prov == "gemini"):
        upsert_llm_server(
            clean_name, clean_tier, clean_prov, clean_url,
            default_model=clean_model, context_window=context_window,
            max_tokens=max_tokens, active=enabled, db_path=db_path,
        )
    return dict(row) if row else {}


_PLATFORM_DEFAULT_TEST_CMDS: dict[str, tuple[str, str, str, str]] = {
    "SysAdmin": (
        "PowerShell syntax & connectivity check",
        "PowerShell ParseFile / bash -n",
        "Read-only target health probe",
        "Post-fix service & rollback check",
    ),
    "WordPress & Websites": (
        "php -l & WP-CLI checks",
        "php -l across modified PHP files",
        "wp core verify-checksums / plugin status",
        "Local stack render & deploy safety check",
    ),
    "Python": (
        "python -m unittest",
        "python -m py_compile",
        "python -m unittest discover -s tests/integration",
        "python -m unittest discover -s tests/system",
    ),
    "Excel VBA": (
        "excel-vba round-trip & VBA compile",
        "Verify Option Explicit & PtrSafe",
        "excel-vba import into backup copy",
        "VBAProject compile & macro execution",
    ),
    "C# / VB.NET": (
        "dotnet test",
        "dotnet build --no-restore && dotnet test --filter Category=Unit",
        "dotnet test --filter Category=Integration",
        "dotnet test --verbosity normal",
    ),
}


def upsert_project_test(
    project_folder: str,
    platform: str = "",
    testing_md_path: str = "",
    test_runner_cmd: str = "",
    tier_unit_cmd: str = "",
    tier_integration_cmd: str = "",
    tier_system_cmd: str = "",
    db_path: Path | None = None,
) -> dict:
    """Store project test runner metadata cleanly inside projects.config_json['project_test']."""
    init_db(db_path)
    fp = _norm_path(project_folder)
    with _connect(db_path) as con:
        existing_p = con.execute("SELECT * FROM projects WHERE lower(folder_path) = lower(?)", (fp,)).fetchone()
    proj_rec = dict(existing_p) if existing_p else upsert_project(fp, Path(fp).name or "Project", platform=platform or "IT Services", db_path=db_path)
    pid = int(proj_rec["id"])
    eff_platform = platform or proj_rec.get("platform") or "SysAdmin"
    d_run, d_unit, d_int, d_sys = _PLATFORM_DEFAULT_TEST_CMDS.get(eff_platform, _PLATFORM_DEFAULT_TEST_CMDS["Python"])
    tmd = testing_md_path or str(Path(fp) / "Testing.md")
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        prow = con.execute("SELECT config_json, title, platform, folder_path FROM projects WHERE id = ?", (pid,)).fetchone()
        cfg = _safe_json_loads(str(prow["config_json"] or "{}"), {}) if prow else {}
        cur = dict(cfg.get("project_test") or {})
        pt = {
            "id": pid, "project_id": pid,
            "testing_md_path": tmd or cur.get("testing_md_path", ""),
            "test_runner_cmd": test_runner_cmd or cur.get("test_runner_cmd") or d_run,
            "tier_unit_cmd": tier_unit_cmd or cur.get("tier_unit_cmd") or d_unit,
            "tier_integration_cmd": tier_integration_cmd or cur.get("tier_integration_cmd") or d_int,
            "tier_system_cmd": tier_system_cmd or cur.get("tier_system_cmd") or d_sys,
            "last_run_at": cur.get("last_run_at", ""),
            "last_tier": cur.get("last_tier", ""),
            "last_status": cur.get("last_status", "Not Started"),
            "passed_count": int(cur.get("passed_count") or 0),
            "failed_count": int(cur.get("failed_count") or 0),
            "summary": cur.get("summary", ""),
            "project_title": str(prow["title"]) if prow else "",
            "project_platform": str(prow["platform"]) if prow else eff_platform,
            "folder_path": str(prow["folder_path"]) if prow else fp,
            "updated_at": now_iso,
        }
        cfg["project_test"] = pt
        con.execute(
            "UPDATE projects SET config_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (json.dumps(cfg), ub, uf, now_iso, pid),
        )
        return pt


def get_project_test(project_folder: str, db_path: Path | None = None) -> dict | None:
    init_db(db_path)
    fp = _norm_path(project_folder)
    with _connect(db_path) as con:
        prow = con.execute("SELECT * FROM projects WHERE lower(folder_path) = lower(?)", (fp,)).fetchone()
        if not prow:
            return None
        cfg = _safe_json_loads(str(prow["config_json"] or "{}"), {})
        pt = dict(cfg.get("project_test") or {})
        if not pt:
            return upsert_project_test(fp, platform=str(prow["platform"] or ""), db_path=db_path)
        pt.setdefault("project_id", int(prow["id"]))
        pt.setdefault("project_title", str(prow["title"]))
        pt.setdefault("project_platform", str(prow["platform"]))
        pt.setdefault("folder_path", str(prow["folder_path"]))
        return pt


def record_project_test_run(
    project_folder: str,
    tier: str,
    status: str,
    passed: int = 0,
    failed: int = 0,
    summary: str = "",
    db_path: Path | None = None,
) -> dict:
    init_db(db_path)
    pt = upsert_project_test(project_folder, db_path=db_path)
    pid = int(pt["project_id"])
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        prow = con.execute("SELECT config_json FROM projects WHERE id = ?", (pid,)).fetchone()
        cfg = _safe_json_loads(str(prow["config_json"] or "{}"), {}) if prow else {}
        pt.update({
            "last_run_at": now_iso, "last_tier": (tier or "all").strip(),
            "last_status": (status or "PASS").strip(),
            "passed_count": int(passed), "failed_count": int(failed),
            "summary": vault.redact_secrets(summary)[:400], "updated_at": now_iso,
        })
        cfg["project_test"] = pt
        con.execute(
            "UPDATE projects SET config_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (json.dumps(cfg), ub, uf, now_iso, pid),
        )
    return pt


def get_project_brag(folder_path: str, db_path: Path | None = None) -> str:
    """Return a Project's BRAG value from SQLite (or '' if not yet populated)."""
    if not (folder_path or "").strip():
        return ""
    init_db(db_path)
    fp = _norm_path(folder_path)
    with _connect(db_path) as con:
        row = con.execute("SELECT brag FROM projects WHERE lower(folder_path) = lower(?)", (fp,)).fetchone()
        return str(row["brag"] or "") if row else ""


def get_task_brags_for_project(project_folder: str, db_path: Path | None = None) -> dict[str, str]:
    """Return {lowercase_task_dir: brag} map for all Tasks of a Project."""
    if not (project_folder or "").strip():
        return {}
    init_db(db_path)
    fp = _norm_path(project_folder)
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT t.task_dir, t.brag FROM tasks t JOIN projects p ON p.id = t.project_id "
            "WHERE lower(p.folder_path) = lower(?)",
            (fp,),
        ).fetchall()
        return {str(Path(r["task_dir"])).lower().rstrip("\\/"): str(r["brag"] or "") for r in rows}


def _safe_json_loads(raw: str, default):
    try:
        v = json.loads(raw or "")
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


def set_project_parent(project_id: int, parent_project_id: int | None, db_path: Path | None = None) -> dict:
    """Attach a Project as a child of an existing parent Project (or detach when None)."""
    return update_project_fields(project_id, {"parent_project_id": parent_project_id}, db_path=db_path)


def get_project_warnings(project_id: int, db_path: Path | None = None) -> list[dict]:
    """Return attached schedule slippage / governance warnings for a Project."""
    p = get_project_by_id(project_id, db_path=db_path)
    if not p:
        return []
    return _safe_json_loads(str(p.get("warnings_json") or "[]"), [])


def clear_project_warnings(project_id: int, db_path: Path | None = None) -> None:
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        con.execute(
            "UPDATE projects SET warnings_json = '[]', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (ub, uf, now_iso, int(project_id)),
        )


def get_project_config(project_id: int, db_path: Path | None = None) -> dict:
    """Return a Project's infrastructure config (platform, llm_models, target_computers, target_folders)."""
    p = get_project_by_id(project_id, db_path=db_path)
    if not p:
        return {}
    cfg = _safe_json_loads(str(p.get("config_json") or "{}"), {})
    return {
        "platform": cfg.get("platform") or cfg.get("topic") or p.get("platform") or "SysAdmin",
        "llm_models": list(cfg.get("llm_models") or []),
        "target_computers": list(cfg.get("target_computers") or []),
        "target_folders": list(cfg.get("target_folders") or ([p["folder_path"]] if p.get("folder_path") else [])),
    }


def set_project_config(project_id: int, config: dict, db_path: Path | None = None) -> dict:
    """Save a Project's infrastructure config (enforces is_test_locked immutability)."""
    clean = {
        "platform": str(config.get("platform") or config.get("topic") or "").strip(),
        "llm_models": list(config.get("llm_models") or []),
        "target_computers": list(config.get("target_computers") or []),
        "target_folders": list(config.get("target_folders") or []),
    }
    upd = {"config_json": clean}
    if clean["platform"]:
        upd["platform"] = clean["platform"]
    return update_project_fields(project_id, upd, db_path=db_path)


def get_effective_task_config(task_id: int, db_path: Path | None = None) -> dict:
    """Resolve effective Task properties: inherit parent Project config or apply Task overrides."""
    t = get_task_by_id(task_id, db_path=db_path)
    if not t:
        return {}
    parent_cfg = get_project_config(int(t["project_id"]), db_path=db_path)
    inherit = bool(t.get("inherit_parent_config", 1))
    if inherit:
        eff = dict(parent_cfg)
        eff["inherited"] = True
        eff["is_test_locked"] = bool(t.get("is_test_locked", 0))
        return eff
    ov = _safe_json_loads(str(t.get("config_override_json") or "{}"), {})
    return {
        "platform": ov.get("platform") or ov.get("topic") or t.get("platform") or parent_cfg.get("platform") or "SysAdmin",
        "llm_models": list(ov.get("llm_models")) if "llm_models" in ov else list(parent_cfg.get("llm_models") or []),
        "target_computers": list(ov.get("target_computers")) if "target_computers" in ov else list(parent_cfg.get("target_computers") or []),
        "target_folders": list(ov.get("target_folders")) if "target_folders" in ov else list(parent_cfg.get("target_folders") or []),
        "inherited": False,
        "is_test_locked": bool(t.get("is_test_locked", 0)),
    }


def set_task_config(task_id: int, inherit_parent: bool, overrides: dict | None = None, db_path: Path | None = None) -> dict:
    """Configure whether a Task inherits its parent Project properties or overrides them (enforces test lock)."""
    upd: dict = {"inherit_parent_config": 1 if inherit_parent else 0}
    if not inherit_parent and overrides is not None:
        clean = {
            "platform": str(overrides.get("platform") or overrides.get("topic") or "").strip(),
            "llm_models": list(overrides.get("llm_models") or []),
            "target_computers": list(overrides.get("target_computers") or []),
            "target_folders": list(overrides.get("target_folders") or []),
        }
        upd["config_override_json"] = clean
        if clean["platform"]:
            upd["platform"] = clean["platform"]
    return update_task_fields(task_id, upd, db_path=db_path)


def lock_entity_for_testing(
    project_id: int | None = None,
    task_id: int | None = None,
    db_path: Path | None = None,
) -> None:
    """Mark Project/Task infrastructure properties immutable once linked to testing."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        if project_id:
            con.execute(
                "UPDATE projects SET is_test_locked = 1, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (ub, uf, now_iso, int(project_id)),
            )
        if task_id:
            con.execute(
                "UPDATE tasks SET is_test_locked = 1, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (ub, uf, now_iso, int(task_id)),
            )


def get_entity_history(
    entity_type: str = "",
    entity_id: int | None = None,
    limit: int = 100,
    db_path: Path | None = None,
) -> list[dict]:
    """Return recent session history events (and persisted project rollup warnings) with zero SQLite history tables."""
    p = db_path or default_db_path()
    key = str(Path(p).resolve()).lower()
    events = list(reversed(_MEM_ENTITY_HISTORY.get(key, [])))
    if not events:
        try:
            init_db(db_path)
            with _connect(db_path) as con:
                for pr in con.execute("SELECT id, title, warnings_json, updated_by, updated_from FROM projects WHERE warnings_json != '[]'").fetchall():
                    for w in _safe_json_loads(str(pr["warnings_json"] or "[]"), []):
                        if isinstance(w, dict):
                            events.append({
                                "entity_type": "project",
                                "entity_id": int(pr["id"]),
                                "entity_title": str(pr["title"] or ""),
                                "field_name": "target_date",
                                "old_value": str(w.get("old_target_date") or ""),
                                "new_value": str(w.get("new_target_date") or ""),
                                "change_type": "rollup_warning",
                                "note": str(w.get("message") or ""),
                                "changed_at": str(w.get("ts") or ""),
                                "updated_by": str(pr["updated_by"] or ""),
                                "updated_from": str(pr["updated_from"] or ""),
                            })
        except Exception:
            pass
    out = []
    for ev in events:
        if entity_type and str(ev.get("entity_type") or "") != entity_type:
            continue
        if entity_id is not None and int(ev.get("entity_id") or 0) != int(entity_id):
            continue
        out.append(ev)
        if len(out) >= int(limit):
            break
    return out

ENHANCEMENT_TYPES = ("Error Report", "Enhancement Request")
ENHANCEMENT_PRIORITIES = ("High", "Medium", "Low")
ENHANCEMENT_STATUSES = ("Open", "In Progress", "Closed")

ENHANCEMENT_AREA_ELEMENTS: dict[str, tuple[str, ...]] = {
    "Console Toolbar": (
        "LLM Dropdown",
        "Web Search Switch",
        "Show Thinking Switch",
        "Plan / Act Switch",
        "Open Project Button",
        "Project Setup Button",
        "New Task Button",
        "Clear Cline Button",
        "Thinking Progress Indicator",
        "General / Other",
    ),
    "Active Workspace": (
        "Project Folder Row",
        "LocalLLM Toggle Switch (Offline / Active)",
        "LLM Slot Row / Change / Remove",
        "Collapse / Expand Button (Up / Down)",
        "Status RAG Header",
        "General / Other",
    ),
    "Embedded Cline Terminal": (
        "Cline TUI Display / Resizing",
        "Keyboard / Focus / Tab Switching",
        "MCP Tools / Skills Execution",
        "Session History / Reset",
        "General / Other",
    ),
    "Project Explorer": (
        "Project Hierarchy Tree",
        "AI Model Configuration Panel",
        "Project Details Panel",
        "Workspace / Services / Folders Panel",
        "Task Details Panel",
        "Errors and Enhancements Panel",
        "General / Other",
    ),
    "Open / Create Project Form": (
        "Folder Picker / Auto-Load",
        "Project Name / Type / Additional Types",
        "Workspace Host / Protocol / Port",
        "Auto-Provisioned Connectors Preview",
        "General / Other",
    ),
    "New Task Form": (
        "Task Template Dropdown",
        "Additional Project Types Checkboxes",
        "Supplemented Connectors Preview",
        "Brief Compiler / Launch",
        "General / Other",
    ),
    "LLM / Auto-Router / LocalLLM": (
        "Auto Select Routing / Failover",
        "LocalLLM Server Start / Stop / GGUF Load",
        "Ollama / llama.cpp Tool Schema Proxy",
        "Cloud Provider / Gemini Relay",
        "Show Thinking Stream Filter",
        "General / Other",
    ),
    "IT Services (Localhost / SSH / WinRM / RDP)": (
        "Localhost PowerShell / Logs / Services",
        "Remote SSH (Linux / macOS DPAPI)",
        "Remote WinRM (Windows PowerShell)",
        "Remote RDP (Windows :3389 / mstsc)",
        "WordPress / Web App Diagnostics & Repair",
        "Software & Configuration Deployment",
        "General / Other",
    ),
    "Errors and Enhancements": (
        "Items List and Filters",
        "Add / Edit Item Form",
        "Close / Reopen Status Tracking",
        "Export for Cline and Regression Packs",
        "General / Other",
    ),
    "Installer / Build / Startup / Exit": (
        "Application Startup / Flicker / Sizing",
        "Clean Exit / Temp Folder Cleanup",
        "Standalone EXE / Offline Setup Installer",
        "General / Other",
    ),
    "Other": ("General / Other",),
}

_AREA_SOURCE_HINTS: dict[str, list[str]] = {
    "Console Toolbar": ["bin/dev_hub.py", "bin/hub_backend.py", "bin/hub_embedded_cline.py"],
    "Active Workspace": ["bin/dev_hub.py", "bin/hub_portable_llm.py"],
    "Embedded Cline Terminal": ["bin/hub_embedded_cline.py", "bin/dev_hub.py"],
    "Project Explorer": ["bin/hub_console_setup_ui.py", "bin/hub_template_engine.py", "bin/hub_enhancements_ui.py"],
    "Project Setup": ["bin/hub_console_setup_ui.py", "bin/hub_template_engine.py"],
    "Open / Create Project Form": ["bin/hub_project_wizard_ui.py", "bin/hub_projects.py"],
    "New Task Form": ["bin/hub_playbook_ui.py", "bin/hub_playbooks.py", "bin/hub_skills.py"],
    "LLM / Auto-Router / LocalLLM": ["bin/hub_auto_router.py", "bin/hub_portable_llm.py", "bin/hub_mcp_schema_proxy.py", "bin/gemini_relay.py"],
    "IT Services (Localhost / SSH / WinRM / RDP)": ["SysAdmin/bin/sysadmin-run.ps1", "SysAdmin/Windows/connect_winrm.ps1", "SysAdmin/Windows/connect_rdp.ps1", "Skills/cross-os-target-admin/SKILL.md"],
    "Errors and Enhancements": ["bin/hub_enhancements_ui.py", "bin/hub_db.py"],
    "Errors & Enhancements": ["bin/hub_enhancements_ui.py", "bin/hub_db.py"],
    "Enhancements Tab": ["bin/hub_enhancements_ui.py", "bin/hub_db.py"],
    "Installer / Build / Startup / Exit": ["bin/hub_paths.py", "bin/dev_hub.py", "Scripts/build_exe.ps1", "Scripts/build_full_bundle.ps1"],
    "Other": ["bin/dev_hub.py", "bin/hub_backend.py"],
}


def list_enhancements(
    *,
    status: str | None = None,
    request_type: str | None = None,
    priority: str | None = None,
    app_area: str | None = None,
    project_id: int | None = None,
    workspace_id: int | None = None,
    task_id: int | None = None,
    outstanding_only: bool = False,
    include_deleted: bool = False,
    db_path: Path | None = None,
) -> list[dict]:
    """List recorded error reports and enhancement requests ordered by Priority then newest first."""
    init_db(db_path)
    where: list[str] = [] if include_deleted else ["COALESCE(is_deleted, 0) = 0"]
    params: list[Any] = []
    if outstanding_only:
        where.append("status != 'Closed'")
    elif status and status not in ("All", "Outstanding (Open/In Progress)"):
        where.append("status = ?")
        params.append(status)
    elif status == "Outstanding (Open/In Progress)":
        where.append("status != 'Closed'")
    if request_type and request_type != "All":
        where.append("request_type = ?")
        params.append(request_type)
    if priority and priority != "All":
        where.append("priority = ?")
        params.append(priority)
    if app_area and app_area != "All":
        where.append("app_area = ?")
        params.append(app_area)
    if project_id is not None:
        where.append("project_id = ?")
        params.append(int(project_id))
    if workspace_id is not None:
        where.append("workspace_id = ?")
        params.append(int(workspace_id))
    if task_id is not None:
        where.append("task_id = ?")
        params.append(int(task_id))
    w_sql = f"WHERE {' AND '.join(where)}" if where else ""
    order_sql = (
        "ORDER BY CASE status WHEN 'Open' THEN 0 WHEN 'In Progress' THEN 1 ELSE 2 END, "
        "CASE priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END, "
        "CASE request_type WHEN 'Error Report' THEN 0 ELSE 1 END, id DESC"
    )
    with _connect(db_path) as con:
        rows = con.execute(f"SELECT * FROM enhancements {w_sql} {order_sql}", params).fetchall()
        return [dict(r) for r in rows]


def soft_delete_entity(entity_type: str, entity_id: int, db_path: Path | None = None) -> dict:
    """Soft-delete (hide) a Project, Workspace, or Task branch/leaf cleanly so it can be recovered later."""
    init_db(db_path)
    kind = str(entity_type or "").strip().lower()
    eid = int(entity_id)
    ub, uf, now_iso = get_audit_context()
    affected = 0
    with _connect(db_path) as con:
        if kind == "project":
            affected += con.execute(
                "UPDATE projects SET is_deleted = 1, deleted_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (now_iso, ub, uf, now_iso, eid),
            ).rowcount
            affected += con.execute(
                "UPDATE workspaces SET is_deleted = 1, deleted_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ? AND COALESCE(is_deleted, 0) = 0",
                (now_iso, ub, uf, now_iso, eid),
            ).rowcount
            affected += con.execute(
                "UPDATE tasks SET is_deleted = 1, deleted_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ? AND COALESCE(is_deleted, 0) = 0",
                (now_iso, ub, uf, now_iso, eid),
            ).rowcount
        elif kind in ("workspace", "service", "folder"):
            affected += con.execute(
                "UPDATE workspaces SET is_deleted = 1, deleted_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? OR parent_workspace_id = ?",
                (now_iso, ub, uf, now_iso, eid, eid),
            ).rowcount
        elif kind == "task":
            affected += con.execute(
                "UPDATE tasks SET is_deleted = 1, deleted_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (now_iso, ub, uf, now_iso, eid),
            ).rowcount
        elif kind in ("enhancement", "error", "error_report", "enhancement_request"):
            affected += con.execute(
                "UPDATE enhancements SET is_deleted = 1, deleted_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (now_iso, ub, uf, now_iso, eid),
            ).rowcount
        else:
            raise ValueError(f"Unsupported entity_type for soft_delete_entity: {entity_type!r}")
    return {"ok": affected > 0, "entity_type": kind, "entity_id": eid, "affected": affected, "deleted_at": now_iso}


def restore_deleted_entity(entity_type: str, entity_id: int, db_path: Path | None = None) -> dict:
    """Recover a previously soft-deleted (hidden) Project, Workspace, Task, or Error/Enhancement."""
    init_db(db_path)
    kind = str(entity_type or "").strip().lower()
    eid = int(entity_id)
    ub, uf, now_iso = get_audit_context()
    affected = 0
    with _connect(db_path) as con:
        if kind == "project":
            affected += con.execute("UPDATE projects SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (ub, uf, now_iso, eid)).rowcount
            affected += con.execute("UPDATE workspaces SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ?", (ub, uf, now_iso, eid)).rowcount
            affected += con.execute("UPDATE tasks SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ?", (ub, uf, now_iso, eid)).rowcount
        elif kind in ("workspace", "service", "folder"):
            wrow = con.execute("SELECT project_id, parent_workspace_id FROM workspaces WHERE id = ?", (eid,)).fetchone()
            affected += con.execute("UPDATE workspaces SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? OR parent_workspace_id = ?", (ub, uf, now_iso, eid, eid)).rowcount
            if wrow and wrow["parent_workspace_id"] is not None:
                con.execute("UPDATE workspaces SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (ub, uf, now_iso, int(wrow["parent_workspace_id"])))
            if wrow and wrow["project_id"] is not None:
                con.execute("UPDATE projects SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (ub, uf, now_iso, int(wrow["project_id"])))
        elif kind == "task":
            trow = con.execute("SELECT project_id FROM tasks WHERE id = ?", (eid,)).fetchone()
            affected += con.execute("UPDATE tasks SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (ub, uf, now_iso, eid)).rowcount
            if trow and trow["project_id"] is not None:
                con.execute("UPDATE projects SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (ub, uf, now_iso, int(trow["project_id"])))
        elif kind in ("enhancement", "error", "error_report", "enhancement_request"):
            affected += con.execute("UPDATE enhancements SET is_deleted = 0, deleted_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (ub, uf, now_iso, eid)).rowcount
        else:
            raise ValueError(f"Unsupported entity_type for restore_deleted_entity: {entity_type!r}")
    return {"ok": affected > 0, "entity_type": kind, "entity_id": eid, "affected": affected}


def hard_delete_entity(entity_type: str, entity_id: int, db_path: Path | None = None) -> dict:
    """Permanently delete a previously removed/hidden Project, Workspace, Service/Folder, Task, or Error/Enhancement."""
    init_db(db_path)
    kind = str(entity_type or "").strip().lower()
    eid = int(entity_id)
    affected = 0
    with _connect(db_path) as con:
        con.execute("PRAGMA foreign_keys = ON;")
        if kind == "project":
            affected += con.execute("DELETE FROM projects WHERE id = ?", (eid,)).rowcount
        elif kind in ("workspace", "service", "folder"):
            affected += con.execute("DELETE FROM workspaces WHERE id = ? OR parent_workspace_id = ?", (eid, eid)).rowcount
        elif kind == "task":
            affected += con.execute("DELETE FROM tasks WHERE id = ? OR parent_task_id = ?", (eid, eid)).rowcount
        elif kind in ("enhancement", "error", "error_report", "enhancement_request"):
            affected += con.execute("DELETE FROM enhancements WHERE id = ?", (eid,)).rowcount
        else:
            raise ValueError(f"Unsupported entity_type for hard_delete_entity: {entity_type!r}")
    return {"ok": affected > 0, "entity_type": kind, "entity_id": eid, "affected": affected}


def list_deleted_entities(db_path: Path | None = None) -> list[dict]:
    """Return all currently soft-deleted (hidden) Projects, Workspaces, and Tasks for recovery."""
    init_db(db_path)
    out: list[dict] = []
    with _connect(db_path) as con:
        for r in con.execute("SELECT id, title, platform, folder_path, deleted_at FROM projects WHERE COALESCE(is_deleted, 0) = 1 ORDER BY deleted_at DESC, id DESC").fetchall():
            out.append({"entity_type": "project", "id": int(r["id"]), "label": f"Project: {r['title']} [{r['platform']}]", "detail": str(r["folder_path"] or ""), "deleted_at": str(r["deleted_at"] or "")})
        for r in con.execute("SELECT id, target_type, name, host, os_type, deleted_at FROM workspaces WHERE COALESCE(is_deleted, 0) = 1 ORDER BY deleted_at DESC, id DESC").fetchall():
            out.append({"entity_type": "workspace", "id": int(r["id"]), "label": f"{str(r['target_type'] or 'workspace').title()}: {r['name']}", "detail": f"{r['host'] or ''} ({r['os_type'] or ''})".strip(), "deleted_at": str(r["deleted_at"] or "")})
        for r in con.execute("SELECT id, title, platform, deleted_at FROM tasks WHERE COALESCE(is_deleted, 0) = 1 ORDER BY deleted_at DESC, id DESC").fetchall():
            out.append({"entity_type": "task", "id": int(r["id"]), "label": f"Task: {r['title']}", "detail": str(r["platform"] or ""), "deleted_at": str(r["deleted_at"] or "")})
    return out


def get_enhancement(item_id: int, db_path: Path | None = None) -> dict | None:
    init_db(db_path)
    with _connect(db_path) as con:
        row = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
        return dict(row) if row else None


def upsert_enhancement(
    *,
    item_id: int | None = None,
    request_type: str = "Enhancement Request",
    title: str = "",
    description: str = "",
    app_area: str = "Console Toolbar",
    ui_element: str = "General / Other",
    priority: str = "Medium",
    status: str = "Open",
    project_id: int | None = None,
    workspace_id: int | None = None,
    task_id: int | None = None,
    project_name: str = "",
    workspace_name: str = "",
    task_title: str = "",
    project_folder: str = "",
    notes: str = "",
    db_path: Path | None = None,
) -> dict:
    """Create or update an Error Report / Enhancement Request attached to Project, Workspace & optional Task."""
    init_db(db_path)
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Title is required.")
    rtype = request_type if request_type in ENHANCEMENT_TYPES else "Enhancement Request"
    prio = priority if priority in ENHANCEMENT_PRIORITIES else "Medium"
    st = status if status in ENHANCEMENT_STATUSES else "Open"
    area = (app_area or "Console Toolbar").strip() or "Console Toolbar"
    elem = (ui_element or "General / Other").strip() or "General / Other"
    desc = vault.redact_secrets((description or "").strip())
    nts = vault.redact_secrets((notes or "").strip())
    pdir = _norm_path(project_folder)
    eff_pid = int(project_id) if project_id not in (None, "", 0, "0") else None
    eff_wid = int(workspace_id) if workspace_id not in (None, "", 0, "0") else None
    eff_tid = int(task_id) if task_id not in (None, "", 0, "0") else None
    pname = (project_name or "").strip()
    wname = (workspace_name or "").strip()
    ttitle = (task_title or "").strip()
    ub, uf, now_iso = get_audit_context()

    with _connect(db_path) as con:
        if eff_pid is not None and not pname:
            pr = con.execute("SELECT title, folder_path FROM projects WHERE id = ?", (eff_pid,)).fetchone()
            if pr:
                pname = str(pr["title"] or "")
                if not pdir:
                    pdir = str(pr["folder_path"] or "")
        if eff_wid is not None and not wname:
            wr = con.execute("SELECT name, host FROM workspaces WHERE id = ?", (eff_wid,)).fetchone()
            if wr:
                wname = str(wr["name"] or wr["host"] or "")
        if eff_tid is not None and not ttitle:
            tr = con.execute("SELECT title, project_id, workspace_id FROM tasks WHERE id = ?", (eff_tid,)).fetchone()
            if tr:
                ttitle = str(tr["title"] or "")
                if eff_pid is None and tr["project_id"] is not None:
                    eff_pid = int(tr["project_id"])
                if eff_wid is None and tr["workspace_id"] is not None:
                    eff_wid = int(tr["workspace_id"])
        if item_id is None:
            closed_ts = now_iso if st == "Closed" else ""
            cur = con.execute(
                """
                INSERT INTO enhancements(
                    request_type, title, description, app_area, ui_element,
                    priority, status, created_at, closed_at,
                    project_id, workspace_id, task_id,
                    project_name, workspace_name, task_title,
                    project_folder, notes, updated_by, updated_from, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rtype, clean_title, desc, area, elem, prio, st, now_iso, closed_ts,
                    eff_pid, eff_wid, eff_tid, pname, wname, ttitle,
                    pdir, nts, ub, uf, now_iso,
                ),
            )
            new_id = int(cur.lastrowid)
        else:
            cur_row = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
            if not cur_row:
                raise ValueError(f"Enhancement item #{item_id} not found.")
            prev_closed = str(cur_row["closed_at"] or "").strip()
            closed_ts = (prev_closed or now_iso) if st == "Closed" else ""
            con.execute(
                """
                UPDATE enhancements
                SET request_type = ?, title = ?, description = ?, app_area = ?, ui_element = ?,
                    priority = ?, status = ?, closed_at = ?,
                    project_id = ?, workspace_id = ?, task_id = ?,
                    project_name = ?, workspace_name = ?, task_title = ?,
                    project_folder = ?, notes = ?,
                    updated_by = ?, updated_from = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    rtype, clean_title, desc, area, elem, prio, st, closed_ts,
                    eff_pid, eff_wid, eff_tid, pname, wname, ttitle,
                    pdir, nts, ub, uf, now_iso, int(item_id),
                ),
            )
            new_id = int(item_id)
        row = con.execute("SELECT * FROM enhancements WHERE id = ?", (new_id,)).fetchone()
        return dict(row) if row else {}


def close_enhancement(item_id: int, notes: str | None = None, db_path: Path | None = None) -> dict:
    """Mark an item Closed and automatically stamp closed_at."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        cur = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
        if not cur:
            return {}
        closed_ts = str(cur["closed_at"] or "").strip() or now_iso
        new_notes = vault.redact_secrets(notes.strip()) if notes is not None else str(cur["notes"] or "")
        con.execute(
            "UPDATE enhancements SET status = 'Closed', closed_at = ?, notes = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (closed_ts, new_notes, ub, uf, now_iso, int(item_id)),
        )
        row = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
        return dict(row) if row else {}


def reopen_enhancement(item_id: int, db_path: Path | None = None) -> dict:
    """Reopen a Closed item and clear closed_at."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        con.execute(
            "UPDATE enhancements SET status = 'Open', closed_at = '', updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (ub, uf, now_iso, int(item_id)),
        )
        row = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
        return dict(row) if row else {}


def delete_enhancement(item_id: int, db_path: Path | None = None) -> bool:
    init_db(db_path)
    with _connect(db_path) as con:
        cur = con.execute("DELETE FROM enhancements WHERE id = ?", (int(item_id),))
        return cur.rowcount > 0


def export_enhancements_for_cline(
    output_dir: str | Path,
    *,
    item_ids: list[int] | None = None,
    include_closed: bool = False,
    db_path: Path | None = None,
) -> dict:
    """Export outstanding Enhancements & Error Reports into Cline-ingestible Markdown + JSON queue files."""
    items = list_enhancements(outstanding_only=(not include_closed), db_path=db_path)
    if item_ids:
        wanted = {int(x) for x in item_ids}
        items = [it for it in items if int(it["id"]) in wanted]
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    md_path = out_root / "Cline_Enhancements_Queue.md"
    json_path = out_root / "Cline_Enhancements_Queue.json"
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")

    enriched: list[dict] = []
    for it in items:
        rec = dict(it)
        rec["suggested_files"] = list(_AREA_SOURCE_HINTS.get(str(it.get("app_area") or ""), ["bin/dev_hub.py"]))
        enriched.append(rec)

    payload = {
        "exported_at": now_iso,
        "item_count": len(enriched),
        "regression_packs": [
            "bin/test_dev_hub.py",
            "bin/hub_regression_runner.py",
            "bin/hub_regression_llm_matrix.py",
        ],
        "items": enriched,
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Cline Ingestion Queue — Outstanding Error Reports & Enhancement Requests",
        "",
        f"- **Exported At:** `{now_iso}`",
        f"- **Outstanding Items:** `{len(enriched)}`",
        f"- **Machine-Readable Queue:** `{json_path}`",
        "",
        "## Instructions for Cline",
        "1. Review every item below in priority order (**High -> Medium -> Low**, fixing **Error Reports** before **Enhancement Requests**).",
        "2. Implement each fix/enhancement cleanly using the listed **Application Area**, **UI Element**, and **Suggested Source Files**.",
        "3. **Mandatory Regression Pack Update:** For EVERY item resolved, add or update corresponding automated test assertions in:",
        "   - `bin/test_dev_hub.py` (core unit/integration/UI test suite)",
        "   - `bin/hub_regression_runner.py` (silent regression test pack)",
        "4. Run `Thonny\\python.exe -u bin\\test_dev_hub.py --offline-only` to **100% PASS (0 failed)**.",
        "5. Mark resolved items `Closed` in SQLite via `hub_db.close_enhancement(<id>)` (which automatically stamps `closed_at`), update living docs (`Specifications.md`, `Testing.md`, `Project.md`), and rebuild `AI_Primer_Agent.exe` via `Scripts/build_exe.ps1`.",
        "",
        "## Summary Table",
        "",
        "| ID | Priority | Type | Status | Project / Workspace / Task | Application Area | UI Element | Title | Created |",
        "| :---: | :---: | :--- | :---: | :--- | :--- | :--- | :--- | :--- |",
    ]
    if not enriched:
        lines.append("| — | — | — | — | — | — | — | No outstanding items to export. | — |")
    else:
        for it in enriched:
            ctx_parts = [x for x in (it.get("project_name"), it.get("workspace_name"), it.get("task_title")) if x]
            ctx_lbl = " / ".join(ctx_parts) if ctx_parts else "(App-Wide)"
            lines.append(
                f"| #{it['id']} | **{it['priority']}** | {it['request_type']} | {it['status']} | {ctx_lbl} | "
                f"{it['app_area']} | {it['ui_element']} | {it['title']} | {str(it.get('created_at') or '')[:16]} |"
            )
        lines.extend(["", "## Detailed Item Specifications", ""])
        for it in enriched:
            files_s = ", ".join(f"`{f}`" for f in it["suggested_files"])
            ctx_parts = [
                f"Project: `{it['project_name']}`" if it.get("project_name") else "",
                f"Workspace: `{it['workspace_name']}`" if it.get("workspace_name") else "",
                f"Task: `{it['task_title']}`" if it.get("task_title") else "",
            ]
            ctx_line = " | ".join(x for x in ctx_parts if x) or "`(App-Wide)`"
            lines.extend([
                f"### [#{it['id']}] ({it['priority']} | {it['request_type']}) {it['title']}",
                f"- **Status:** `{it['status']}` | **Created:** `{it.get('created_at', '')}`",
                f"- **Parent Context:** {ctx_line}",
                f"- **Application Area:** `{it['app_area']}` -> **UI Element:** `{it['ui_element']}`",
                f"- **Suggested Files:** {files_s}",
                "- **Details / Steps / Expected Result:**",
                f"  {it.get('description') or '(no additional details provided)'}",
                f"- **Required Regression Test Update:** Add/update test case verifying item `#{it['id']}` in `bin/test_dev_hub.py` and `bin/hub_regression_runner.py`.",
                "",
            ])

    md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    prompt = (
        f"Please read `{md_path}` (and `{json_path}`), fix/implement all {len(enriched)} outstanding item(s) in priority order, "
        "update the regression test packs (`bin/test_dev_hub.py` and `bin/hub_regression_runner.py`) to cover every item, "
        "run tests to 100% PASS, and mark resolved items Closed via `hub_db.close_enhancement(id)`."
    )
    return {
        "md_path": str(md_path),
        "json_path": str(json_path),
        "count": len(enriched),
        "prompt": prompt,
    }


def export_work_item_for_cline(
    output_dir: str | Path,
    item: dict[str, Any],
) -> dict[str, Any]:
    """Export a single Task, Error Report, or Enhancement Request to both Markdown (.md) and JSON (.json) for Cline Plan mode."""
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    item_type = str(item.get("item_type") or "Task").strip() or "Task"
    title = str(item.get("title") or "Untitled Item").strip()
    priority = str(item.get("priority") or "Medium").strip()
    status = str(item.get("status") or "Open").strip()
    sched_type = str(item.get("schedule_type") or "one_off").strip().lower()
    sched_cad = str(item.get("schedule_cadence") or "").strip()
    sched_time = str(item.get("schedule_time") or "").strip()
    sched_lbl = (
        f"Scheduled ({sched_cad or 'Recurring'}" + (f" @ {sched_time}" if sched_time else "") + ")"
        if sched_type == "scheduled"
        else "One-Off"
    )
    area = str(item.get("app_area") or "").strip()
    ui_el = str(item.get("ui_element") or "").strip()
    desc = vault.redact_secrets(str(item.get("description") or "").strip())
    check_test = vault.redact_secrets(str(item.get("check_test") or item.get("how_to_check_test") or item.get("comments") or item.get("notes") or "").strip())
    check_mode = "explicit" if check_test else "implicit"
    parent_label = str(item.get("parent_label") or item.get("parent_kind") or "Project").strip()
    project_name = str(item.get("project_name") or "").strip()
    project_folder = str(item.get("project_folder") or "").strip()
    project_type = str(item.get("project_type") or "").strip()
    workspace_name = str(item.get("workspace_name") or "").strip()
    folders = [str(f).strip() for f in (item.get("folders") or []) if str(f).strip()]
    fields = {str(k): vault.redact_secrets(str(v or "").strip()) for k, v in (item.get("fields") or {}).items() if str(v or "").strip()}
    suggested = list(_AREA_SOURCE_HINTS.get(area, [])) if area else []

    md_path = out_root / "cline_request.md"
    json_path = out_root / "cline_request.json"
    payload = {
        "exported_at": now_iso,
        "mode": "Plan",
        "item_type": item_type,
        "title": title,
        "priority": priority,
        "status": status,
        "schedule_type": sched_type,
        "schedule_cadence": sched_cad,
        "schedule_time": sched_time,
        "parent": parent_label,
        "project_name": project_name,
        "project_type": project_type,
        "project_folder": project_folder,
        "workspace_name": workspace_name,
        "app_area": area,
        "ui_element": ui_el,
        "created_date": str(item.get("created_date") or item.get("created_at") or ""),
        "closed_date": str(item.get("actual_date") or item.get("closed_at") or ""),
        "description": desc,
        "how_to_check_test": check_test,
        "check_test_mode": check_mode,
        "notes": check_test,
        "fields": fields,
        "folders": folders,
        "suggested_files": suggested,
        "task_dir": str(item.get("task_dir") or out_root),
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        f"# Cline Request ({item_type}) — {title}",
        "",
        f"- **Exported At:** `{now_iso}`",
        f"- **Execution Mode:** `Plan` (analyze, verify root cause/architecture, and present a structured plan before editing)",
        f"- **Item Type:** `{item_type}` | **Execution:** `{sched_lbl}` | **Priority:** `{priority}` | **Status:** `{status}`",
        f"- **Parent:** `{parent_label}`",
        f"- **Project:** `{project_name or '(Active Project)'}` (`{project_type or 'General'}`) — `{project_folder}`",
    ]
    if workspace_name:
        lines.append(f"- **Workspace:** `{workspace_name}`")
    if area or ui_el:
        lines.append(f"- **Application Area:** `{area or 'General'}` -> **UI Element:** `{ui_el or 'General'}`")
    if suggested:
        lines.append("- **Suggested Source Files:** " + ", ".join(f"`{f}`" for f in suggested))
    if folders:
        lines.append("- **Attached Folders:** " + ", ".join(f"`{f}`" for f in folders))
    lines.extend(["", "## Request Details", "", desc or "(see structured fields below)"])
    if fields:
        lines.extend(["", "## Structured Fields", ""])
        for k, v in fields.items():
            lines.append(f"- **{k.replace('_', ' ').title()}:** {v}")
    lines.extend([
        "",
        "## How to Check / Test",
        "",
        check_test or "(Implicit in task wording — derive and execute concrete Check / Test verification criteria directly from the Request Details above.)",
    ])
    is_self_repair = item_type in ("Issue", "Error Report")
    if is_self_repair:
        lines.extend([
            "",
            "## Instructions for Cline (Self-Diagnosis & Permission-Gated Self-Repair — Plan Mode)",
            "Follow the bundled `self-repair-ops` skill and `self-repair` MCP tools:",
            f"1. **Diagnose (Read-Only):** Call `self_repair_inspect_issue` on `{payload['task_dir']}` and `self_repair_diagnose_environment` to correlate logs, stack traces, and source/config state.",
            "2. **Propose Remedial Plan (DO NOT edit yet in Plan Mode):** Present exact root cause, remedial actions (including source code changes if editable, or runtime/config fixes + upstream patch brief if frozen), and a proposed declarative regression test case.",
            "3. **Wait for System Administrator Approval:** Do NOT modify files, test packs, or rebuild until the System Administrator approves switching to **Act** mode.",
            "4. **Auto-Update Internal Regression Test Pack (Act Mode):** After implementing the approved fix, call `self_repair_add_regression_case` (and add unit assertions in `bin/test_dev_hub.py` when Python source changed) so this fixed error is permanently guarded.",
            "5. **Verify & Close (Act Mode):** Run `self_repair_run_tests` to confirm 0 failures, close the Issue via `self_repair_resolve_issue`, and ask if the Admin wants `self_repair_rebuild_exe` (in source workspaces).",
            "",
        ])
        prompt = (
            f'Please follow the self-repair-ops skill in Plan mode for this {item_type} ("{title}"): '
            f'read "{md_path}" and "{json_path}", call self_repair_inspect_issue on "{payload["task_dir"]}" '
            "and self_repair_diagnose_environment, identify the root cause, propose remedial actions "
            "(including code changes and a new regression test case for the internal test pack), "
            "and wait for System Administrator approval before switching to Act mode."
        )
    else:
        lines.extend([
            "",
            "## Instructions for Cline (Plan Mode)",
            f"1. Inspect the relevant workspace files for this **{item_type}** (`{title}`).",
            "2. Do NOT modify files yet while in **Plan** mode — present a clear, actionable root-cause / implementation plan.",
            "3. Include verification & automated test updates (e.g. `bin/test_dev_hub.py` and `bin/hub_regression_runner.py` where applicable).",
            "4. Wait for user confirmation to switch to **Act** mode and execute.",
            "",
        ])
        prompt = (
            f'Please read "{md_path}" and "{json_path}" for this {item_type} ("{title}"), '
            "inspect the relevant project files, and present a clear implementation and verification plan in Plan mode."
        )
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {
        "md_path": str(md_path),
        "json_path": str(json_path),
        "prompt": prompt,
        "item_type": item_type,
        "title": title,
    }


from hub_db_targets import (  # noqa: E402
    SCHEDULE_FILTERS,
    TARGET_OS_TYPES,
    TARGET_PROTOCOLS,
    TARGET_ROLES,
    TARGET_TYPES,
    attach_target_to_project,
    attach_targets_to_entity,
    build_canonical_target_key,
    detach_target_from_project,
    get_available_targets_for_entity,
    get_target_by_id,
    list_chat_history_archives,
    list_entity_targets,
    list_project_targets,
    list_targets,
    query_unified_project_tree,
    record_chat_history_archive,
    set_project_target_enabled,
    sync_connected_computer_to_targets,
    upsert_target,
)
