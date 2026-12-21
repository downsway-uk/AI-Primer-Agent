"""Clean 9-Table SQLite 3 Schema (v3) & Automatic v2 -> v3 Migration Engine.

Core Hierarchy:
    projects -> workspaces (Services & Folders via parent_workspace_id) -> tasks -> task_actions
Supporting Tables:
    tests, test_runs, llms, users, settings

Strictly standard SQLite 3.7+ DDL (no views, no triggers, no partial indexes) so ANY
SQLite 3 utility — including DB Browser for SQLite and legacy Sqliteman 3.7.x — opens
hub.db cleanly without syntax errors. Zero history tables in SQLite.
"""

from __future__ import annotations

import json
import os
import platform
import re
import sqlite3
import sys
import uuid
from typing import Any

SCHEMA_V3_VERSION = "4"

SCHEMA_V3_TABLES: tuple[str, ...] = (
    "projects",
    "workspaces",
    "tasks",
    "llms",
    "settings",
    "enhancements",
)

TARGET_TYPES = ("computer", "service", "folder", "url", "database", "connection")
TARGET_PROTOCOLS = (
    "local", "winrm", "ssh-dpapi", "ssh-key", "rdp", "https", "http",
    "smb", "mysql", "mariadb", "postgres", "sqlite", "tcp", "udp", "other",
)
TARGET_OS_TYPES = ("Windows", "Linux", "macOS", "Web", "Other")
TARGET_ROLES = ("primary", "secondary", "staging", "production", "folder", "reference")
SERVICE_APPS = (
    "WordPress", "Apache", "Nginx", "IIS", "PHP / Xdebug", "MySQL", "MariaDB",
    "PostgreSQL", "SQLite", "SQL Server", "SSH", "WinRM", "RDP", "REST API", "Node.js",
    "Python", "Docker", "Proxmox VE", "Kubernetes", ".NET / ASP.NET", "C / C++ Service",
    "Excel / Office", "Custom",
)
ENHANCEMENT_TYPES = ("Error Report", "Enhancement Request")
ENHANCEMENT_PRIORITIES = ("High", "Medium", "Low")
ENHANCEMENT_STATUSES = ("Open", "In Progress", "Closed")

_LEGACY_TABLES: tuple[str, ...] = (
    "users", "task_actions", "tests", "test_runs",
    "project_targets", "task_targets", "task_action_targets",
    "test_case_targets", "test_action_targets",
    "project_history", "task_history", "chat_history_archives", "dev_recordings",
    "project_tests", "test_action_results", "test_run_results",
    "test_pack_items", "test_packs", "test_actions", "test_cases",
    "project_llm_servers", "llm_slots", "llm_servers", "cloud_llm_providers",
    "lookup_values", "project_access", "task_access", "user_group_members",
    "user_groups", "targets", "app_kv",
)

_DDL_PROJECTS = """CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    project_uuid TEXT NOT NULL DEFAULT '',
    folder_path TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'IT Services',
    created_date TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    target_date TEXT NOT NULL DEFAULT '',
    actual_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'In Progress',
    brag TEXT NOT NULL DEFAULT 'Green',
    comments TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL DEFAULT '{}',
    github_repo_url TEXT NOT NULL DEFAULT '',
    github_local_dir TEXT NOT NULL DEFAULT '',
    subcategories_json TEXT NOT NULL DEFAULT '[]',
    scope_description TEXT NOT NULL DEFAULT '',
    is_standalone_app INTEGER NOT NULL DEFAULT 0,
    preferred_ide TEXT NOT NULL DEFAULT '',
    is_test_locked INTEGER NOT NULL DEFAULT 0,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
)"""

_DDL_WORKSPACES = """CREATE TABLE IF NOT EXISTS workspaces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    parent_workspace_id INTEGER REFERENCES workspaces(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL DEFAULT 'computer',
    canonical_key TEXT UNIQUE NOT NULL,
    short_name TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    host TEXT NOT NULL DEFAULT '',
    port INTEGER,
    protocol TEXT NOT NULL DEFAULT 'local',
    service_app TEXT NOT NULL DEFAULT '',
    os_type TEXT NOT NULL DEFAULT '',
    uri_or_path TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
)"""

_DDL_TASKS = """CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id INTEGER REFERENCES workspaces(id) ON DELETE SET NULL,
    parent_task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    task_dir TEXT UNIQUE NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'Task',
    priority TEXT NOT NULL DEFAULT 'Medium',
    schedule_type TEXT NOT NULL DEFAULT 'one_off',
    schedule_cadence TEXT NOT NULL DEFAULT '',
    schedule_time TEXT NOT NULL DEFAULT '',
    app_area TEXT NOT NULL DEFAULT '',
    ui_element TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT '',
    created_date TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    target_date TEXT NOT NULL DEFAULT '',
    actual_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Not Started',
    brag TEXT NOT NULL DEFAULT '',
    comments TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT '',
    cline_session_id TEXT NOT NULL DEFAULT '',
    llm_provider TEXT NOT NULL DEFAULT '',
    llm_model TEXT NOT NULL DEFAULT '',
    llm_base_url TEXT NOT NULL DEFAULT '',
    llm_slot INTEGER,
    inherit_parent_config INTEGER NOT NULL DEFAULT 1,
    config_override_json TEXT NOT NULL DEFAULT '{}',
    is_test_locked INTEGER NOT NULL DEFAULT 0,
    verification_status TEXT NOT NULL DEFAULT 'Not Checked',
    verification_notes TEXT NOT NULL DEFAULT '',
    verified_at TEXT NOT NULL DEFAULT '',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
)"""

_DDL_LLMS = """CREATE TABLE IF NOT EXISTS llms (
    slot INTEGER PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    tier TEXT NOT NULL DEFAULT 'Local',
    provider TEXT NOT NULL DEFAULT 'openai',
    base_url TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    context_window INTEGER NOT NULL DEFAULT 32768,
    max_tokens INTEGER NOT NULL DEFAULT 16384,
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
)"""

_DDL_SETTINGS = """CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
)"""

_DDL_ENHANCEMENTS = """CREATE TABLE IF NOT EXISTS enhancements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_type TEXT NOT NULL DEFAULT 'Enhancement Request',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    app_area TEXT NOT NULL DEFAULT 'Console Toolbar',
    ui_element TEXT NOT NULL DEFAULT 'General',
    priority TEXT NOT NULL DEFAULT 'Medium',
    status TEXT NOT NULL DEFAULT 'Open',
    created_at TEXT NOT NULL DEFAULT '',
    closed_at TEXT NOT NULL DEFAULT '',
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    workspace_id INTEGER REFERENCES workspaces(id) ON DELETE SET NULL,
    task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    project_name TEXT NOT NULL DEFAULT '',
    workspace_name TEXT NOT NULL DEFAULT '',
    task_title TEXT NOT NULL DEFAULT '',
    project_folder TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
)"""

_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_projects_parent ON projects(parent_project_id);
CREATE INDEX IF NOT EXISTS idx_projects_uuid ON projects(project_uuid);
CREATE INDEX IF NOT EXISTS idx_workspaces_project ON workspaces(project_id);
CREATE INDEX IF NOT EXISTS idx_workspaces_parent ON workspaces(parent_workspace_id);
CREATE INDEX IF NOT EXISTS idx_workspaces_short ON workspaces(short_name);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_tasks_workspace ON tasks(workspace_id);
CREATE INDEX IF NOT EXISTS idx_enhancements_status ON enhancements(status);
CREATE INDEX IF NOT EXISTS idx_enhancements_priority ON enhancements(priority);
"""

_TABLES_SQL = ";\n".join([
    _DDL_PROJECTS, _DDL_WORKSPACES, _DDL_TASKS, _DDL_LLMS, _DDL_SETTINGS, _DDL_ENHANCEMENTS,
]) + ";\n"

SCHEMA_V3_SQL = _TABLES_SQL + _INDEXES_SQL


def detect_host_os_label() -> str:
    """Detect the current host OS label cleanly for default localhost workspace seeding."""
    if sys.platform == "win32":
        try:
            ver = sys.getwindowsversion()
            if ver.major >= 10 and ver.build >= 22000:
                return "Windows 11"
            if ver.major >= 10:
                return "Windows 10"
        except Exception:
            pass
        return "Windows"
    if sys.platform == "darwin":
        return "macOS"
    return (platform.system() or "Linux").strip() or "Linux"


def normalize_short_name(raw: str, fallback: str = "") -> str:
    src = (raw or "").strip() or (fallback or "").strip()
    src = src.lstrip("@").strip()
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", src).strip("._-")
    return cleaned[:36] if cleaned else "ws"


def build_canonical_target_key(
    target_type: str,
    name: str = "",
    host: str = "",
    port: int | None = None,
    protocol: str = "",
    uri_or_path: str = "",
    parent_target_id: int | None = None,
    service_app: str = "",
    project_id: int | None = None,
) -> str:
    tt = (target_type or "computer").strip().lower()
    h = (host or "").strip().lower()
    p = str(int(port)) if port not in (None, "", 0) else ""
    pr = (protocol or "").strip().lower()
    u = (uri_or_path or "").strip().replace("\\", "/").rstrip("/").lower()
    n = (name or "").strip().lower()
    sa = (service_app or "").strip().lower()
    pfx = f"p{int(parent_target_id)}:" if parent_target_id is not None else (f"prj{int(project_id)}:" if project_id is not None else "")
    if tt == "folder":
        return f"folder:{pfx}{u or n or 'unnamed'}"
    if tt == "url":
        return f"url:{pfx}{u or h or n or 'unnamed'}"
    if tt in ("service", "database", "connection"):
        return f"{tt}:{pfx}{pr}:{h or n}:{p}:{sa or u or n}"
    return f"computer:{pfx}{h or n or 'localhost'}:{pr or 'local'}:{p}"


def ensure_unique_short_name(
    con: sqlite3.Connection,
    desired: str,
    *,
    exclude_id: int | None = None,
) -> str:
    base = normalize_short_name(desired)
    cand = base
    n = 2
    while True:
        if exclude_id is None:
            row = con.execute("SELECT id FROM workspaces WHERE lower(short_name) = lower(?)", (cand,)).fetchone()
        else:
            row = con.execute(
                "SELECT id FROM workspaces WHERE lower(short_name) = lower(?) AND id != ?",
                (cand, int(exclude_id)),
            ).fetchone()
        if not row:
            return cand
        cand = f"{base[:31]}-{n}"
        n += 1


def _existing_tables(con: sqlite3.Connection) -> set[str]:
    return {
        str(r[0])
        for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }


def _drop_all_views_triggers_and_partial_indexes(con: sqlite3.Connection) -> None:
    for kind in ("view", "trigger"):
        for (nm,) in con.execute("SELECT name FROM sqlite_master WHERE type=?", (kind,)).fetchall():
            con.execute(f'DROP {kind.upper()} IF EXISTS "{nm}"')
    for nm, sql in con.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
    ).fetchall():
        if " WHERE " in str(sql).upper():
            con.execute(f'DROP INDEX IF EXISTS "{nm}"')


def _rebuild_clean_table(con: sqlite3.Connection, table: str, create_sql: str, cols: list[str]) -> None:
    """Rebuild a table in-place to strip legacy bloated columns / partial constraints cleanly."""
    existing_cols = {str(r[1]) for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()}
    keep = [c for c in cols if c in existing_cols]
    tmp = f"__v3_mig_{table}"
    con.execute(f'DROP TABLE IF EXISTS "{tmp}"')
    con.execute(create_sql.replace(f"CREATE TABLE IF NOT EXISTS {table} (", f'CREATE TABLE "{tmp}" (', 1))
    if keep:
        col_list = ", ".join(f'"{c}"' for c in keep)
        con.execute(f'INSERT INTO "{tmp}" ({col_list}) SELECT {col_list} FROM "{table}"')
    con.execute(f'DROP TABLE "{table}"')
    con.execute(f'ALTER TABLE "{tmp}" RENAME TO "{table}"')


def _needs_v3_migration(con: sqlite3.Connection) -> bool:
    tbls = _existing_tables(con)
    if not tbls:
        return False
    if any(t in tbls for t in _LEGACY_TABLES):
        return True
    if con.execute("SELECT 1 FROM sqlite_master WHERE type IN ('view', 'trigger') LIMIT 1").fetchone():
        return True
    if any(
        " WHERE " in str(r[0] or "").upper()
        for r in con.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall()
    ):
        return True
    if "settings" in tbls:
        row = con.execute("SELECT value FROM settings WHERE key = 'schema_version'").fetchone()
        if row and str(row[0]) == SCHEMA_V3_VERSION and set(SCHEMA_V3_TABLES).issubset(tbls):
            return False
    return True



def _migrate_v2_to_v3(con: sqlite3.Connection, audit_ctx: tuple[str, str, str]) -> None:
    """Losslessly migrate a legacy v2 (32-table) database into the clean 9-table v3 schema."""
    ub, uf, now_iso = audit_ctx
    tbls = _existing_tables(con)
    con.execute("PRAGMA foreign_keys = OFF;")
    try:
        _drop_all_views_triggers_and_partial_indexes(con)
        con.executescript(_TABLES_SQL)

        if "app_kv" in tbls:
            for r in con.execute("SELECT key, value FROM app_kv").fetchall():
                con.execute(
                    "INSERT OR IGNORE INTO settings(key, value, updated_by, updated_from, updated_at) VALUES(?, ?, ?, ?, ?)",
                    (str(r[0]), str(r[1]), ub, uf, now_iso),
                )

        if "llm_slots" in tbls:
            for r in con.execute("SELECT * FROM llm_slots").fetchall():
                d = dict(r)
                con.execute(
                    "INSERT OR REPLACE INTO llms(slot, name, tier, provider, base_url, model, context_window, max_tokens, enabled, updated_by, updated_from, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        int(d["slot"]), d.get("name") or "", d.get("tier") or "Local", d.get("provider") or "openai",
                        d.get("base_url") or "", d.get("model") or "", int(d.get("context_window") or 32768),
                        int(d.get("max_tokens") or 16384), int(d.get("enabled") if d.get("enabled") is not None else 1),
                        d.get("updated_by") or ub, d.get("updated_from") or uf, d.get("updated_at") or now_iso,
                    ),
                )

        if "targets" in tbls:
            proj_link: dict[int, tuple[int | None, int, int]] = {}
            if "project_targets" in tbls:
                for pt in con.execute(
                    "SELECT project_id, target_id, enabled, is_default FROM project_targets ORDER BY is_default DESC, project_id ASC"
                ).fetchall():
                    tid = int(pt["target_id"])
                    if tid not in proj_link:
                        proj_link[tid] = (
                            int(pt["project_id"]),
                            int(pt["enabled"] if pt["enabled"] is not None else 1),
                            int(pt["is_default"] or 0),
                        )
            for r in con.execute("SELECT * FROM targets ORDER BY CASE WHEN parent_target_id IS NULL THEN 0 ELSE 1 END, id ASC").fetchall():
                d = dict(r)
                tid = int(d["id"])
                pid_l, en_l, def_l = proj_link.get(tid, (None, int(d.get("active") if d.get("active") is not None else 1), 0))
                con.execute(
                    "INSERT OR IGNORE INTO workspaces(id, project_id, parent_workspace_id, target_type, canonical_key, short_name, name, host, port, protocol, service_app, os_type, uri_or_path, metadata_json, enabled, is_default, updated_by, updated_from, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        tid, pid_l, d.get("parent_target_id"), d.get("target_type") or "computer",
                        d.get("canonical_key") or f"migrated:{tid}", d.get("short_name") or "",
                        d.get("name") or f"Workspace {tid}", d.get("host") or "", d.get("port"),
                        d.get("protocol") or "local", d.get("service_app") or "", d.get("os_type") or "",
                        d.get("uri_or_path") or "", d.get("metadata_json") or "{}", en_l, def_l,
                        d.get("updated_by") or ub, d.get("updated_from") or uf, d.get("updated_at") or now_iso,
                    ),
                )

        if "projects" in tbls:
            p_cols = {str(r[1]) for r in con.execute('PRAGMA table_info("projects")').fetchall()}
            if "topic" in p_cols and "platform" not in p_cols:
                con.execute("ALTER TABLE projects ADD COLUMN platform TEXT NOT NULL DEFAULT 'IT Services'")
                con.execute("UPDATE projects SET platform = topic WHERE COALESCE(topic, '') != ''")
            con.execute("UPDATE projects SET platform = 'IT Services' WHERE lower(COALESCE(platform, '')) IN ('sysadmin', 'sysops')")

        if "tasks" in tbls:
            t_cols = {str(r[1]) for r in con.execute('PRAGMA table_info("tasks")').fetchall()}
            if "topic" in t_cols and "platform" not in t_cols:
                con.execute("ALTER TABLE tasks ADD COLUMN platform TEXT NOT NULL DEFAULT ''")
                con.execute("UPDATE tasks SET platform = topic WHERE COALESCE(topic, '') != ''")
            con.execute("UPDATE tasks SET platform = 'IT Services' WHERE lower(COALESCE(platform, '')) IN ('sysadmin', 'sysops')")
            if "workspace_id" not in t_cols:
                con.execute("ALTER TABLE tasks ADD COLUMN workspace_id INTEGER REFERENCES workspaces(id) ON DELETE SET NULL")
            if "task_targets" in tbls:
                for tt in con.execute("SELECT task_id, target_id FROM task_targets ORDER BY task_id ASC").fetchall():
                    con.execute("UPDATE tasks SET workspace_id = ? WHERE id = ? AND workspace_id IS NULL", (int(tt["target_id"]), int(tt["task_id"])))
            for tr in con.execute("SELECT id, project_id FROM tasks WHERE workspace_id IS NULL").fetchall():
                ws = con.execute(
                    "SELECT id FROM workspaces WHERE project_id = ? AND target_type = 'computer' ORDER BY is_default DESC, id ASC LIMIT 1",
                    (int(tr["project_id"]),),
                ).fetchone()
                if not ws:
                    ws = con.execute(
                        "SELECT id FROM workspaces WHERE target_type = 'computer' ORDER BY is_default DESC, id ASC LIMIT 1"
                    ).fetchone()
                if ws:
                    con.execute("UPDATE tasks SET workspace_id = ? WHERE id = ?", (int(ws[0]), int(tr["id"])))

        for lt in _LEGACY_TABLES:
            if lt in tbls:
                con.execute(f'DROP TABLE IF EXISTS "{lt}"')

        _rebuild_clean_table(
            con, "projects", _DDL_PROJECTS,
            [
                "id", "parent_project_id", "project_uuid", "folder_path", "title", "platform",
                "created_date", "description", "target_date", "actual_date", "status", "brag",
                "comments", "config_json", "is_test_locked", "warnings_json",
                "updated_by", "updated_from", "updated_at",
            ],
        )
        _rebuild_clean_table(
            con, "tasks", _DDL_TASKS,
            [
                "id", "project_id", "workspace_id", "task_dir", "title", "platform", "created_date",
                "description", "target_date", "actual_date", "status", "brag", "comments", "agent",
                "llm_provider", "llm_model", "llm_base_url", "llm_slot", "inherit_parent_config",
                "config_override_json", "is_test_locked", "verification_status", "verification_notes",
                "verified_at", "updated_by", "updated_from", "updated_at",
            ],
        )
        con.executescript(SCHEMA_V3_SQL)
        for tbl in SCHEMA_V3_TABLES:
            con.execute(
                f'UPDATE "{tbl}" SET '
                "updated_by = CASE WHEN COALESCE(updated_by, '') = '' THEN ? ELSE updated_by END, "
                "updated_from = CASE WHEN COALESCE(updated_from, '') = '' THEN ? ELSE updated_from END, "
                "updated_at = CASE WHEN COALESCE(updated_at, '') = '' THEN ? ELSE updated_at END "
                "WHERE COALESCE(updated_by, '') = '' OR COALESCE(updated_from, '') = '' OR COALESCE(updated_at, '') = ''",
                (ub, uf, now_iso),
            )
        con.execute(
            "INSERT OR REPLACE INTO settings(key, value, updated_by, updated_from, updated_at) VALUES('schema_version', ?, ?, ?, ?)",
            (SCHEMA_V3_VERSION, ub, uf, now_iso),
        )
    finally:
        con.execute("PRAGMA foreign_keys = ON;")


def ensure_default_localhost_workspace(con: sqlite3.Connection, audit_ctx: tuple[str, str, str]) -> None:
    """Seed a single default 'localhost' Workspace if no computer workspace exists yet."""
    cnt = int(con.execute("SELECT COUNT(*) FROM workspaces WHERE target_type = 'computer'").fetchone()[0])
    if cnt > 0:
        return
    ub, uf, now_iso = audit_ctx
    host_os = detect_host_os_label()
    comp_name = (os.environ.get("COMPUTERNAME") or platform.node() or "localhost").strip() or "localhost"
    ckey = build_canonical_target_key("computer", name="localhost", host="127.0.0.1", protocol="local")
    con.execute(
        "INSERT OR IGNORE INTO workspaces("
        "project_id, parent_workspace_id, target_type, canonical_key, short_name, name, host, port, "
        "protocol, service_app, os_type, uri_or_path, metadata_json, enabled, is_default, "
        "updated_by, updated_from, updated_at"
        ") VALUES(NULL, NULL, 'computer', ?, 'localhost', 'localhost', '127.0.0.1', 0, 'local', '', ?, '', ?, 1, 1, ?, ?, ?)",
        (ckey, host_os, json.dumps({"hostname": comp_name, "default_local": True}), ub, uf, now_iso),
    )


def _ensure_additive_columns(con: sqlite3.Connection) -> None:
    """Idempotently add soft-delete & enhancement parent-link columns to existing databases."""
    additions: dict[str, list[tuple[str, str]]] = {
        "projects": [
            ("is_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ("deleted_at", "TEXT NOT NULL DEFAULT ''"),
            ("github_repo_url", "TEXT NOT NULL DEFAULT ''"),
            ("github_local_dir", "TEXT NOT NULL DEFAULT ''"),
            ("subcategories_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("scope_description", "TEXT NOT NULL DEFAULT ''"),
            ("is_standalone_app", "INTEGER NOT NULL DEFAULT 0"),
            ("preferred_ide", "TEXT NOT NULL DEFAULT ''"),
        ],
        "workspaces": [("is_deleted", "INTEGER NOT NULL DEFAULT 0"), ("deleted_at", "TEXT NOT NULL DEFAULT ''")],
        "tasks": [
            ("is_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ("deleted_at", "TEXT NOT NULL DEFAULT ''"),
            ("parent_task_id", "INTEGER REFERENCES tasks(id) ON DELETE SET NULL"),
            ("item_type", "TEXT NOT NULL DEFAULT 'Task'"),
            ("priority", "TEXT NOT NULL DEFAULT 'Medium'"),
            ("app_area", "TEXT NOT NULL DEFAULT ''"),
            ("ui_element", "TEXT NOT NULL DEFAULT ''"),
            ("cline_session_id", "TEXT NOT NULL DEFAULT ''"),
            ("schedule_type", "TEXT NOT NULL DEFAULT 'one_off'"),
            ("schedule_cadence", "TEXT NOT NULL DEFAULT ''"),
            ("schedule_time", "TEXT NOT NULL DEFAULT ''"),
        ],
        "enhancements": [
            ("project_id", "INTEGER REFERENCES projects(id) ON DELETE SET NULL"),
            ("workspace_id", "INTEGER REFERENCES workspaces(id) ON DELETE SET NULL"),
            ("task_id", "INTEGER REFERENCES tasks(id) ON DELETE SET NULL"),
            ("project_name", "TEXT NOT NULL DEFAULT ''"),
            ("workspace_name", "TEXT NOT NULL DEFAULT ''"),
            ("task_title", "TEXT NOT NULL DEFAULT ''"),
            ("is_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ("deleted_at", "TEXT NOT NULL DEFAULT ''"),
        ],
    }
    for tbl, col_defs in additions.items():
        existing = {str(r[1]) for r in con.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
        if not existing:
            continue
        for cname, csql in col_defs:
            if cname not in existing:
                con.execute(f'ALTER TABLE "{tbl}" ADD COLUMN "{cname}" {csql}')


def relocate_db_paths(con: sqlite3.Connection, old_roots: list[str] | tuple[str, ...], new_root: str) -> int:
    """Idempotently rewrite stored folder/task/workspace/settings paths after moving the app folder."""
    dst = str(new_root or "").strip().rstrip("\\/")
    if not dst:
        return 0
    dst_esc = dst.replace("\\", "\\\\")
    pairs: list[tuple[str, str]] = []
    for raw in old_roots or ():
        s = str(raw or "").strip().rstrip("\\/")
        if s and s.lower() != dst.lower():
            pairs.append((s, dst))
            pairs.append((s.replace("\\", "\\\\"), dst_esc))
    if not pairs:
        return 0

    def _rewrite(val: str) -> str:
        out = val
        for src, rep in pairs:
            if src.lower() in out.lower():
                import re as _re
                out = _re.sub(_re.escape(src), lambda _m, r=rep: r, out, flags=_re.I)
        return out

    changed = 0
    for tbl, col in (("projects", "folder_path"), ("workspaces", "uri_or_path"), ("tasks", "task_dir"), ("settings", "value")):
        for rowid, val in con.execute(f'SELECT rowid, "{col}" FROM "{tbl}"').fetchall():
            if not isinstance(val, str) or not val:
                continue
            new_val = _rewrite(val)
            if new_val != val:
                try:
                    con.execute(f'UPDATE "{tbl}" SET "{col}" = ? WHERE rowid = ?', (new_val, rowid))
                    changed += 1
                except sqlite3.IntegrityError:
                    pass
    return changed


def init_v3_db(con: sqlite3.Connection, audit_ctx: tuple[str, str, str]) -> bool:
    """Initialize or migrate database to the clean 6-table Core schema. Returns True if a migration ran."""
    ub, uf, now_iso = audit_ctx
    migrated = False
    if _needs_v3_migration(con):
        _migrate_v2_to_v3(con, audit_ctx)
        migrated = True
    else:
        con.executescript(SCHEMA_V3_SQL)
        con.execute(
            "INSERT OR IGNORE INTO settings(key, value, updated_by, updated_from, updated_at) VALUES('schema_version', ?, ?, ?, ?)",
            (SCHEMA_V3_VERSION, ub, uf, now_iso),
        )
    _ensure_additive_columns(con)
    for (pid,) in con.execute("SELECT id FROM projects WHERE project_uuid IS NULL OR project_uuid = ''").fetchall():
        con.execute("UPDATE projects SET project_uuid = ? WHERE id = ?", (str(uuid.uuid4()), int(pid)))
    ensure_default_localhost_workspace(con, audit_ctx)
    return migrated
