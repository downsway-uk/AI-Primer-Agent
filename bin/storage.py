"""Clean, strictly typed 6-table SQLite repository for AI Primer Agent."""

from __future__ import annotations

import contextlib
import datetime as dt
import getpass
import inspect
import json
import logging
import os
import platform
import re
import socket
import sqlite3
import sys
import time
import uuid
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from models import (
    AuditStamp,
    EntityKind,
    ItemStatus,
    LlmSlotInput,
    LlmSlotRecord,
    ProjectInput,
    ProjectRecord,
    TaskInput,
    TaskRecord,
    WorkspaceInput,
    WorkspaceRecord,
)

log = logging.getLogger(__name__)

SCHEMA_VERSION = "5"
AUDIT_TAIL_COLS = ("updated_by", "updated_from", "updated_at")
_INTERNAL_AUDIT_FILES = frozenset({"storage.py", "hub_db.py", "hub_db_v3.py", "hub_db_targets.py"})
_NOT_DELETED_SQL = "LOWER(COALESCE(status, '')) != 'deleted'"
_ACTIVE_STATUS_SQL = "LOWER(COALESCE(status, '')) NOT IN ('deleted', 'removed')"
_RESTORE_DEFAULT_STATUS: dict[str, str] = {
    "projects": "In Progress",
    "workspaces": "Active",
    "tasks": "Not Started",
    "enhancements": "Open",
}
_STATUS_TABLES: frozenset[str] = frozenset({"projects", "workspaces", "tasks", "enhancements"})
_NULLABLE_AT_COLS: frozenset[str] = frozenset({"closed_at", "verified_at"})
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def now_ts() -> float:
    """Return current Unix epoch timestamp as float (sortable numerically in SQLite REAL columns)."""
    return round(time.time(), 6)


def to_epoch_ts(val: Any, *, allow_none: bool = False) -> float | None:
    """Convert float/int/ISO-8601 datetime string into Unix epoch float (or None when empty & allow_none)."""
    if val is None or val == "":
        return None if allow_none else 0.0
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fval = float(val)
        return None if (allow_none and fval <= 0.0) else fval
    raw = str(val).strip()
    if not raw:
        return None if allow_none else 0.0
    try:
        fval = float(raw)
        return None if (allow_none and fval <= 0.0) else fval
    except ValueError:
        pass
    try:
        return round(dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp(), 6)
    except ValueError:
        return None if allow_none else 0.0


def format_ts(val: Any, *, short: bool = False) -> str:
    """Format a float Unix timestamp (or legacy ISO string) into human-readable local datetime text."""
    ts = to_epoch_ts(val, allow_none=True)
    if ts is None or ts <= 0.0:
        return ""
    try:
        d = dt.datetime.fromtimestamp(ts)
        return d.strftime("%Y-%m-%d %H:%M") if short else d.strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return ""


def _resolve_status_at(old_status: Any, new_status: Any, old_status_at: Any, now_val: float) -> float:
    """Return now_val if status changed or old status_at is unset; otherwise preserve existing status_at."""
    old_ts = to_epoch_ts(old_status_at, allow_none=True)
    if str(old_status or "").strip() != str(new_status or "").strip() or not old_ts or old_ts <= 0.0:
        return now_val
    return old_ts


def _detect_host_tag() -> str:
    host = socket.gethostname() or platform.node() or "localhost"
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        ip = "127.0.0.1"
    return f"{host} ({ip})"


def _detect_program_and_caller() -> tuple[str, str]:
    prog = (
        Path(sys.executable).name
        if getattr(sys, "frozen", False)
        else (Path(sys.argv[0]).name if sys.argv and sys.argv[0] not in ("", "-c", "-") else Path(sys.executable).name)
    )
    frame = inspect.currentframe()
    try:
        cur = frame.f_back if frame else None
        while cur is not None:
            fname = Path(cur.f_code.co_filename).name
            func = cur.f_code.co_name
            if fname in _INTERNAL_AUDIT_FILES or func in ("<lambda>", "_detect_program_and_caller", "build_audit_stamp"):
                cur = cur.f_back
                continue
            return prog, f"{fname}:{func}"
    finally:
        del frame
    return prog, f"{prog}:<module>"


def build_audit_stamp(host_tag: str, *, timestamp: float | str | None = None) -> AuditStamp:
    """Create an immutable (updated_by, updated_from, updated_at) stamp with host | program | module:function."""
    prog, caller = _detect_program_and_caller()
    ts_val = to_epoch_ts(timestamp, allow_none=True) if timestamp not in (None, "") else None
    now_val = ts_val if (ts_val is not None and ts_val > 0.0) else now_ts()
    try:
        user = getpass.getuser() or "local"
    except OSError:
        user = "local"
    return AuditStamp(updated_by=user, updated_from=f"{host_tag} | {prog} | {caller}", updated_at=now_val)


def make_short_name(raw: str) -> str:
    slug = _SLUG_RE.sub("-", (raw or "workspace").strip().lower()).strip("-")
    return slug[:32] or "workspace"


def build_canonical_workspace_key(item: WorkspaceInput) -> str:
    base_host = (item.host or item.title or "localhost").strip().lower()
    if item.target_type.value == "folder":
        norm = item.uri_or_path.replace("\\", "/").strip().lower()
        return f"folder:{norm or base_host}"
    port_s = str(item.port) if item.port else ""
    return f"{item.target_type.value}:{base_host}:{item.protocol.lower()}:{port_s}"


def _row_to_project(row: sqlite3.Row) -> ProjectRecord:
    return ProjectRecord(
        id=int(row["id"]), title=str(row["title"]), folder_path=str(row["folder_path"]),
        platform=str(row["platform"]), status=str(row["status"]),
        status_at=float(to_epoch_ts(row["status_at"]) or 0.0),
        description=str(row["description"]),
        parent_project_id=row["parent_project_id"], project_uuid=str(row["project_uuid"]),
        updated_by=str(row["updated_by"]), updated_from=str(row["updated_from"]),
        updated_at=float(to_epoch_ts(row["updated_at"]) or 0.0),
    )


def _row_to_workspace(row: sqlite3.Row) -> WorkspaceRecord:
    return WorkspaceRecord(
        id=int(row["id"]), title=str(row["title"]), target_type=str(row["target_type"]),
        canonical_key=str(row["canonical_key"]), short_name=str(row["short_name"]),
        host=str(row["host"]), port=row["port"], protocol=str(row["protocol"]),
        service_app=str(row["service_app"]), os_type=str(row["os_type"]),
        uri_or_path=str(row["uri_or_path"]), project_id=row["project_id"],
        parent_workspace_id=row["parent_workspace_id"], enabled=bool(row["enabled"]),
        is_default=bool(row["is_default"]), status=str(row["status"]),
        status_at=float(to_epoch_ts(row["status_at"]) or 0.0),
        updated_by=str(row["updated_by"]), updated_from=str(row["updated_from"]),
        updated_at=float(to_epoch_ts(row["updated_at"]) or 0.0),
    )


def _row_to_task(row: sqlite3.Row) -> TaskRecord:
    return TaskRecord(
        id=int(row["id"]), project_id=int(row["project_id"]), title=str(row["title"]),
        task_dir=str(row["task_dir"]), item_type=str(row["item_type"]), priority=str(row["priority"]),
        status=str(row["status"]), status_at=float(to_epoch_ts(row["status_at"]) or 0.0),
        platform=str(row["platform"]), description=str(row["description"]),
        comments=str(row["comments"]), workspace_id=row["workspace_id"],
        parent_task_id=row["parent_task_id"], schedule_type=str(row["schedule_type"]),
        schedule_cadence=str(row["schedule_cadence"]), schedule_time=str(row["schedule_time"]),
        app_area=str(row["app_area"]), ui_element=str(row["ui_element"]),
        updated_by=str(row["updated_by"]), updated_from=str(row["updated_from"]),
        updated_at=float(to_epoch_ts(row["updated_at"]) or 0.0),
    )


def _row_to_llm(row: sqlite3.Row) -> LlmSlotRecord:
    return LlmSlotRecord(
        slot=int(row["slot"]), name=str(row["name"]), tier=str(row["tier"]),
        provider=str(row["provider"]), base_url=str(row["base_url"]), model=str(row["model"]),
        context_window=int(row["context_window"]), max_tokens=int(row["max_tokens"]),
        enabled=bool(row["enabled"]), updated_by=str(row["updated_by"]),
        updated_from=str(row["updated_from"]),
        updated_at=float(to_epoch_ts(row["updated_at"]) or 0.0),
    )


class HubRepository:
    """Explicitly injected SQLite repository (zero mutable module globals, WAL mode, strict FK & UNIQUE)."""

    def __init__(self, db_path: Path, *, production_db_path: Path | None = None) -> None:
        self.db_path = Path(db_path)
        self._prod_db_path = Path(production_db_path).resolve() if production_db_path else None
        self._host_tag = _detect_host_tag()
        self._initialized = False

    @contextlib.contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        if (
            os.environ.get("AI_PRIMER_TEST_ISOLATION") == "1"
            and self._prod_db_path is not None
            and self.db_path.resolve() == self._prod_db_path
        ):
            raise RuntimeError(f"Test isolation violation: attempted to open live DB {self.db_path}")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self.db_path), timeout=5.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode = WAL;")
        con.execute("PRAGMA foreign_keys = ON;")
        con.execute("PRAGMA busy_timeout = 5000;")
        try:
            with con:
                yield con
        finally:
            con.close()

    def init_schema(self) -> None:
        if self._initialized and self.db_path.is_file():
            return
        stamp = build_audit_stamp(self._host_tag)
        with self.connect() as con:
            init_v3_db(con, (stamp.updated_by, stamp.updated_from, stamp.updated_at))
        self._initialized = True

    def _disambiguate_deleted_title(
        self, con: sqlite3.Connection, table: str, title: str, *, project_id: int | None = None,
    ) -> None:
        where = "lower(title) = lower(?)" + (" AND project_id = ?" if project_id is not None else "")
        params: list[Any] = [title] + ([project_id] if project_id is not None else [])
        row = con.execute(f'SELECT id, status FROM "{table}" WHERE {where} LIMIT 1', params).fetchone()
        if row and str(row["status"]).lower() == "deleted":
            did = int(row["id"])
            con.execute(f'UPDATE "{table}" SET title = ? WHERE id = ?', (f"{title} [deleted #{did}]", did))

    def upsert_project(self, payload: ProjectInput) -> ProjectRecord:
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        today = dt.date.today().isoformat()
        with self.connect() as con:
            cur = con.execute("SELECT * FROM projects WHERE lower(folder_path) = lower(?)", (payload.folder_path,)).fetchone()
            if cur and str(cur["status"]).lower() == "deleted":
                con.execute("UPDATE projects SET folder_path = ? WHERE id = ?", (f"{payload.folder_path} [deleted #{cur['id']}]", cur["id"]))
                cur = None
            if cur is None:
                self._disambiguate_deleted_title(con, "projects", payload.title)
                con.execute(
                    "INSERT INTO projects(project_uuid, folder_path, title, platform, created_date, description, status, status_at, updated_by, updated_from, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (str(uuid.uuid4()), payload.folder_path, payload.title, payload.platform, today, payload.description, payload.status, stamp.updated_at, stamp.updated_by, stamp.updated_from, stamp.updated_at),
                )
            else:
                st_at = _resolve_status_at(cur["status"], payload.status, cur["status_at"], stamp.updated_at)
                con.execute(
                    "UPDATE projects SET title=?, platform=?, description=?, status=?, status_at=?, updated_by=?, updated_from=?, updated_at=? WHERE id=?",
                    (payload.title, payload.platform, payload.description, payload.status, st_at, stamp.updated_by, stamp.updated_from, stamp.updated_at, int(cur["id"])),
                )
            row = con.execute("SELECT * FROM projects WHERE lower(folder_path) = lower(?)", (payload.folder_path,)).fetchone()
            return _row_to_project(row)

    def list_projects(self, *, include_removed: bool = False) -> list[ProjectRecord]:
        self.init_schema()
        cond = _NOT_DELETED_SQL if include_removed else _ACTIVE_STATUS_SQL
        with self.connect() as con:
            rows = con.execute(f"SELECT * FROM projects WHERE {cond} ORDER BY updated_at DESC, title ASC").fetchall()
            return [_row_to_project(r) for r in rows]

    def upsert_workspace(self, payload: WorkspaceInput) -> WorkspaceRecord:
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        ckey = build_canonical_workspace_key(payload)
        with self.connect() as con:
            cur = con.execute("SELECT * FROM workspaces WHERE canonical_key = ?", (ckey,)).fetchone()
            if cur and str(cur["status"]).lower() == "deleted":
                con.execute("UPDATE workspaces SET canonical_key = ? WHERE id = ?", (f"{ckey}:deleted:{cur['id']}", cur["id"]))
                cur = None
            if cur is None:
                self._disambiguate_deleted_title(con, "workspaces", payload.title)
                con.execute(
                    "INSERT INTO workspaces(project_id, parent_workspace_id, target_type, canonical_key, short_name, title, host, port, protocol, service_app, os_type, uri_or_path, enabled, is_default, status, status_at, updated_by, updated_from, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (payload.project_id, payload.parent_workspace_id, payload.target_type.value, ckey, make_short_name(payload.title), payload.title, payload.host, payload.port, payload.protocol, payload.service_app, payload.os_type, payload.uri_or_path, int(payload.enabled), int(payload.is_default), payload.status, stamp.updated_at, stamp.updated_by, stamp.updated_from, stamp.updated_at),
                )
            else:
                st_at = _resolve_status_at(cur["status"], payload.status, cur["status_at"], stamp.updated_at)
                con.execute(
                    "UPDATE workspaces SET title=?, host=?, port=?, protocol=?, service_app=?, os_type=?, uri_or_path=?, enabled=?, status=?, status_at=?, updated_by=?, updated_from=?, updated_at=? WHERE id=?",
                    (payload.title, payload.host, payload.port, payload.protocol, payload.service_app, payload.os_type, payload.uri_or_path, int(payload.enabled), payload.status, st_at, stamp.updated_by, stamp.updated_from, stamp.updated_at, int(cur["id"])),
                )
            row = con.execute("SELECT * FROM workspaces WHERE canonical_key = ?", (ckey,)).fetchone()
            return _row_to_workspace(row)

    def list_workspaces(self, *, include_removed: bool = False) -> list[WorkspaceRecord]:
        self.init_schema()
        cond = _NOT_DELETED_SQL if include_removed else _ACTIVE_STATUS_SQL
        with self.connect() as con:
            rows = con.execute(f"SELECT * FROM workspaces WHERE {cond} ORDER BY target_type ASC, lower(title) ASC").fetchall()
            return [_row_to_workspace(r) for r in rows]

    def upsert_task(self, payload: TaskInput) -> TaskRecord:
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        today = dt.date.today().isoformat()
        with self.connect() as con:
            cur = con.execute("SELECT * FROM tasks WHERE lower(task_dir) = lower(?)", (payload.task_dir,)).fetchone()
            if cur and str(cur["status"]).lower() == "deleted":
                con.execute("UPDATE tasks SET task_dir = ? WHERE id = ?", (f"{payload.task_dir} [deleted #{cur['id']}]", cur["id"]))
                cur = None
            if cur is None:
                self._disambiguate_deleted_title(con, "tasks", payload.title, project_id=payload.project_id)
                con.execute(
                    "INSERT INTO tasks(project_id, workspace_id, parent_task_id, task_dir, item_type, priority, schedule_type, schedule_cadence, schedule_time, app_area, ui_element, title, platform, created_date, description, status, status_at, comments, updated_by, updated_from, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (payload.project_id, payload.workspace_id, payload.parent_task_id, payload.task_dir, payload.item_type.value, payload.priority.value, payload.schedule_type.value, payload.schedule_cadence, payload.schedule_time, payload.app_area, payload.ui_element, payload.title, payload.platform, today, payload.description, payload.status.value, stamp.updated_at, payload.comments, stamp.updated_by, stamp.updated_from, stamp.updated_at),
                )
            else:
                st_at = _resolve_status_at(cur["status"], payload.status.value, cur["status_at"], stamp.updated_at)
                con.execute(
                    "UPDATE tasks SET title=?, item_type=?, priority=?, status=?, status_at=?, description=?, comments=?, app_area=?, ui_element=?, schedule_type=?, schedule_cadence=?, schedule_time=?, updated_by=?, updated_from=?, updated_at=? WHERE id=?",
                    (payload.title, payload.item_type.value, payload.priority.value, payload.status.value, st_at, payload.description, payload.comments, payload.app_area, payload.ui_element, payload.schedule_type.value, payload.schedule_cadence, payload.schedule_time, stamp.updated_by, stamp.updated_from, stamp.updated_at, int(cur["id"])),
                )
            row = con.execute("SELECT * FROM tasks WHERE lower(task_dir) = lower(?)", (payload.task_dir,)).fetchone()
            return _row_to_task(row)

    def list_tasks(self, *, project_id: int | None = None, include_removed: bool = False) -> list[TaskRecord]:
        self.init_schema()
        clauses = [_NOT_DELETED_SQL if include_removed else _ACTIVE_STATUS_SQL]
        params: list[Any] = []
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        with self.connect() as con:
            rows = con.execute(f"SELECT * FROM tasks WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, title ASC", params).fetchall()
            return [_row_to_task(r) for r in rows]


    def save_llm_slot(self, payload: LlmSlotInput) -> LlmSlotRecord:
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        with self.connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO llms(slot, name, tier, provider, base_url, model, context_window, max_tokens, enabled, updated_by, updated_from, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (payload.slot, payload.name, payload.tier.value, payload.provider, payload.base_url, payload.model, payload.context_window, payload.max_tokens, int(payload.enabled), stamp.updated_by, stamp.updated_from, stamp.updated_at),
            )
            row = con.execute("SELECT * FROM llms WHERE slot = ?", (payload.slot,)).fetchone()
            return _row_to_llm(row)

    def list_llm_slots(self) -> list[LlmSlotRecord]:
        self.init_schema()
        with self.connect() as con:
            return [_row_to_llm(r) for r in con.execute("SELECT * FROM llms ORDER BY slot ASC").fetchall()]

    def get_setting(self, key: str, default: str = "") -> str:
        self.init_schema()
        with self.connect() as con:
            row = con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        with self.connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO settings(key, value, updated_by, updated_from, updated_at) VALUES(?, ?, ?, ?, ?)",
                (key, value, stamp.updated_by, stamp.updated_from, stamp.updated_at),
            )

    def _lifecycle_targets(self, kind: EntityKind, entity_id: int) -> list[tuple[str, str, tuple[Any, ...]]]:
        dispatch: dict[EntityKind, list[tuple[str, str, tuple[Any, ...]]]] = {
            "project": [
                ("projects", "id = ?", (entity_id,)),
                ("workspaces", "project_id = ?", (entity_id,)),
                ("tasks", "project_id = ?", (entity_id,)),
                ("enhancements", "project_id = ?", (entity_id,)),
            ],
            "workspace": [("workspaces", "id = ? OR parent_workspace_id = ?", (entity_id, entity_id))],
            "service": [("workspaces", "id = ? OR parent_workspace_id = ?", (entity_id, entity_id))],
            "folder": [("workspaces", "id = ? OR parent_workspace_id = ?", (entity_id, entity_id))],
            "task": [("tasks", "id = ? OR parent_task_id = ?", (entity_id, entity_id))],
            "enhancement": [("enhancements", "id = ?", (entity_id,))],
        }
        return dispatch[kind]

    def soft_remove(self, kind: EntityKind, entity_id: int) -> int:
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        affected = 0
        with self.connect() as con:
            for table, where_sql, params in self._lifecycle_targets(kind, entity_id):
                affected += con.execute(
                    f'UPDATE "{table}" SET status=?, status_at=?, updated_by=?, updated_from=?, updated_at=? WHERE ({where_sql}) AND {_NOT_DELETED_SQL}',
                    (ItemStatus.REMOVED.value, stamp.updated_at, stamp.updated_by, stamp.updated_from, stamp.updated_at, *params),
                ).rowcount
        return affected

    def restore_removed(self, kind: EntityKind, entity_id: int) -> int:
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        affected = 0
        with self.connect() as con:
            for table, where_sql, params in self._lifecycle_targets(kind, entity_id):
                def_st = _RESTORE_DEFAULT_STATUS.get(table, "Open")
                affected += con.execute(
                    f'UPDATE "{table}" SET status=?, status_at=?, updated_by=?, updated_from=?, updated_at=? WHERE ({where_sql}) AND LOWER(COALESCE(status, \'\')) = \'removed\'',
                    (def_st, stamp.updated_at, stamp.updated_by, stamp.updated_from, stamp.updated_at, *params),
                ).rowcount
        return affected

    def delete_forever(self, kind: EntityKind, entity_id: int) -> int:
        """Mark record(s) status='Deleted' (+ status_at) so they stay in DB for diagnostics but never appear in the UI."""
        self.init_schema()
        stamp = build_audit_stamp(self._host_tag)
        affected = 0
        with self.connect() as con:
            for table, where_sql, params in self._lifecycle_targets(kind, entity_id):
                affected += con.execute(
                    f'UPDATE "{table}" SET status=?, status_at=?, updated_by=?, updated_from=?, updated_at=? WHERE ({where_sql})',
                    (ItemStatus.DELETED.value, stamp.updated_at, stamp.updated_by, stamp.updated_from, stamp.updated_at, *params),
                ).rowcount
        log.info("Marked %s #%d status=Deleted (%d row(s))", kind, entity_id, affected)
        return affected


# ---------------------------------------------------------------------------
# 6-Table Core SQLite Schema (v4), Migration & Path Relocation
# ---------------------------------------------------------------------------

SCHEMA_V3_VERSION = SCHEMA_VERSION
SCHEMA_V3_TABLES: tuple[str, ...] = (
    "projects", "workspaces", "tasks", "llms", "settings", "enhancements",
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
    "users", "task_actions", "tests", "test_runs", "project_targets", "task_targets",
    "task_action_targets", "test_case_targets", "test_action_targets", "project_history",
    "task_history", "chat_history_archives", "dev_recordings", "project_tests",
    "test_action_results", "test_run_results", "test_pack_items", "test_packs",
    "test_actions", "test_cases", "project_llm_servers", "llm_slots", "llm_servers",
    "cloud_llm_providers", "lookup_values", "project_access", "task_access",
    "user_group_members", "user_groups", "targets", "app_kv",
)

_DDL_PROJECTS = """CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    project_uuid TEXT NOT NULL DEFAULT '',
    folder_path TEXT UNIQUE NOT NULL,
    title TEXT UNIQUE NOT NULL COLLATE NOCASE,
    platform TEXT NOT NULL DEFAULT 'IT Services',
    created_date TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    target_date TEXT NOT NULL DEFAULT '',
    actual_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'In Progress',
    status_at REAL NOT NULL DEFAULT 0.0,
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
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0.0
)"""

_DDL_WORKSPACES = """CREATE TABLE IF NOT EXISTS workspaces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    parent_workspace_id INTEGER REFERENCES workspaces(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL DEFAULT 'computer',
    canonical_key TEXT UNIQUE NOT NULL,
    short_name TEXT NOT NULL DEFAULT '',
    title TEXT UNIQUE NOT NULL COLLATE NOCASE,
    host TEXT NOT NULL DEFAULT '',
    port INTEGER,
    protocol TEXT NOT NULL DEFAULT 'local',
    service_app TEXT NOT NULL DEFAULT '',
    os_type TEXT NOT NULL DEFAULT '',
    uri_or_path TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Active',
    status_at REAL NOT NULL DEFAULT 0.0,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0.0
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
    status_at REAL NOT NULL DEFAULT 0.0,
    brag TEXT NOT NULL DEFAULT '',
    comments TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT '',
    cline_session_id TEXT NOT NULL DEFAULT '',
    cline_session_blob BLOB,
    llm_provider TEXT NOT NULL DEFAULT '',
    llm_model TEXT NOT NULL DEFAULT '',
    llm_base_url TEXT NOT NULL DEFAULT '',
    llm_slot INTEGER,
    inherit_parent_config INTEGER NOT NULL DEFAULT 1,
    config_override_json TEXT NOT NULL DEFAULT '{}',
    is_test_locked INTEGER NOT NULL DEFAULT 0,
    verification_status TEXT NOT NULL DEFAULT 'Not Checked',
    verification_notes TEXT NOT NULL DEFAULT '',
    verified_at REAL,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0.0,
    UNIQUE(project_id, title COLLATE NOCASE)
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
    updated_at REAL NOT NULL DEFAULT 0.0
)"""

_DDL_SETTINGS = """CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0.0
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
    status_at REAL NOT NULL DEFAULT 0.0,
    created_at REAL NOT NULL DEFAULT 0.0,
    closed_at REAL,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    workspace_id INTEGER REFERENCES workspaces(id) ON DELETE SET NULL,
    task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    project_name TEXT NOT NULL DEFAULT '',
    workspace_name TEXT NOT NULL DEFAULT '',
    task_title TEXT NOT NULL DEFAULT '',
    project_folder TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_from TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0.0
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

_TABLES_SQL = ";\n".join(
    (_DDL_PROJECTS, _DDL_WORKSPACES, _DDL_TASKS, _DDL_LLMS, _DDL_SETTINGS, _DDL_ENHANCEMENTS)
) + ";\n"
SCHEMA_V3_SQL = _TABLES_SQL + _INDEXES_SQL
_CANONICAL_TABLE_DDLS: tuple[tuple[str, str], ...] = (
    ("projects", _DDL_PROJECTS),
    ("workspaces", _DDL_WORKSPACES),
    ("tasks", _DDL_TASKS),
    ("llms", _DDL_LLMS),
    ("settings", _DDL_SETTINGS),
    ("enhancements", _DDL_ENHANCEMENTS),
)


def detect_host_os_label() -> str:
    """Detect the current host OS label for default localhost workspace seeding."""
    if sys.platform == "win32":
        with contextlib.suppress(AttributeError, OSError):
            ver = sys.getwindowsversion()
            if ver.major >= 10 and ver.build >= 22000:
                return "Windows 11"
            if ver.major >= 10:
                return "Windows 10"
        return "Windows"
    if sys.platform == "darwin":
        return "macOS"
    return (platform.system() or "Linux").strip() or "Linux"


def normalize_short_name(raw: str, fallback: str = "") -> str:
    src = ((raw or "").strip() or (fallback or "").strip()).lstrip("@").strip()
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
    pfx = (
        f"p{int(parent_target_id)}:" if parent_target_id is not None
        else (f"prj{int(project_id)}:" if project_id is not None else "")
    )
    if tt == "folder":
        return f"folder:{pfx}{u or n or 'unnamed'}"
    if tt == "url":
        return f"url:{pfx}{u or h or n or 'unnamed'}"
    if tt in ("service", "database", "connection"):
        return f"{tt}:{pfx}{pr}:{h or n}:{p}:{sa or u or n}"
    return f"computer:{pfx}{h or n or 'localhost'}:{pr or 'local'}:{p}"


def ensure_unique_short_name(
    con: sqlite3.Connection, desired: str, *, exclude_id: int | None = None
) -> str:
    base = normalize_short_name(desired)
    cand, n = base, 2
    while True:
        if exclude_id is None:
            row = con.execute("SELECT id FROM workspaces WHERE lower(short_name)=lower(?)", (cand,)).fetchone()
        else:
            row = con.execute(
                "SELECT id FROM workspaces WHERE lower(short_name)=lower(?) AND id!=?",
                (cand, int(exclude_id)),
            ).fetchone()
        if not row:
            return cand
        cand = f"{base[:31]}-{n}"
        n += 1



def _existing_tables(con: sqlite3.Connection) -> set[str]:
    rows = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    return {str(r[0]) for r in rows}


def _drop_views_triggers_and_partial_indexes(con: sqlite3.Connection) -> None:
    for kind in ("view", "trigger"):
        for (nm,) in con.execute("SELECT name FROM sqlite_master WHERE type=?", (kind,)).fetchall():
            con.execute(f'DROP {kind.upper()} IF EXISTS "{nm}"')
    for nm, sql in con.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
    ).fetchall():
        if " WHERE " in str(sql).upper():
            con.execute(f'DROP INDEX IF EXISTS "{nm}"')


def _rebuild_clean_table(con: sqlite3.Connection, table: str, create_sql: str, cols: list[str]) -> None:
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
        row = con.execute("SELECT value FROM settings WHERE key='schema_version'").fetchone()
        if row and str(row[0]) in ("4", "5", SCHEMA_V3_VERSION):
            return False
    return True


def _migrate_v2_tables(con: sqlite3.Connection, tbls: set[str], audit_ctx: tuple[str, str, str]) -> None:
    ub, uf, now_iso = audit_ctx
    if "app_kv" in tbls:
        for r in con.execute("SELECT key, value FROM app_kv").fetchall():
            con.execute(
                "INSERT OR IGNORE INTO settings(key, value, updated_by, updated_from, updated_at) VALUES(?,?,?,?,?)",
                (str(r[0]), str(r[1]), ub, uf, now_iso),
            )
    if "llm_slots" in tbls:
        for r in con.execute("SELECT * FROM llm_slots").fetchall():
            d = dict(r)
            con.execute(
                "INSERT OR REPLACE INTO llms(slot, name, tier, provider, base_url, model, context_window, max_tokens, enabled, updated_by, updated_from, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    int(d["slot"]), d.get("name") or "", d.get("tier") or "Local", d.get("provider") or "openai",
                    d.get("base_url") or "", d.get("model") or "", int(d.get("context_window") or 32768),
                    int(d.get("max_tokens") or 16384),
                    1 if d.get("enabled") is None else int(d["enabled"]),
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
            default_en = 1 if d.get("active") is None else int(d["active"])
            pid_l, en_l, def_l = proj_link.get(tid, (None, default_en, 0))
            con.execute(
                "INSERT OR IGNORE INTO workspaces(id, project_id, parent_workspace_id, target_type, canonical_key, short_name, title, host, port, protocol, service_app, os_type, uri_or_path, metadata_json, enabled, is_default, updated_by, updated_from, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    tid, pid_l, d.get("parent_target_id"), d.get("target_type") or "computer",
                    d.get("canonical_key") or f"migrated:{tid}", d.get("short_name") or "",
                    d.get("name") or f"Workspace {tid}", d.get("host") or "", d.get("port"),
                    d.get("protocol") or "local", d.get("service_app") or "", d.get("os_type") or "",
                    d.get("uri_or_path") or "", d.get("metadata_json") or "{}", en_l, def_l,
                    d.get("updated_by") or ub, d.get("updated_from") or uf, d.get("updated_at") or now_iso,
                ),
            )



def _migrate_v2_to_v3(con: sqlite3.Connection, audit_ctx: tuple[str, str, str]) -> None:
    ub, uf, now_iso = audit_ctx
    tbls = _existing_tables(con)
    con.execute("PRAGMA foreign_keys = OFF;")
    try:
        _drop_views_triggers_and_partial_indexes(con)
        con.executescript(_TABLES_SQL)
        _migrate_v2_tables(con, tbls, audit_ctx)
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
                ).fetchone() or con.execute(
                    "SELECT id FROM workspaces WHERE target_type = 'computer' ORDER BY is_default DESC, id ASC LIMIT 1"
                ).fetchone()
                if ws:
                    con.execute("UPDATE tasks SET workspace_id = ? WHERE id = ?", (int(ws[0]), int(tr["id"])))
        for lt in _LEGACY_TABLES:
            if lt in tbls:
                con.execute(f'DROP TABLE IF EXISTS "{lt}"')
        for tbl_del in ("projects", "workspaces", "tasks", "enhancements"):
            if tbl_del in tbls:
                cset = {str(r[1]) for r in con.execute(f'PRAGMA table_info("{tbl_del}")').fetchall()}
                if "is_deleted" in cset and "status" in cset:
                    con.execute(f'UPDATE "{tbl_del}" SET status = \'Deleted\' WHERE COALESCE(is_deleted, 0) = 1')
        _rebuild_clean_table(con, "projects", _DDL_PROJECTS, _ddl_column_names(_DDL_PROJECTS))
        _rebuild_clean_table(con, "tasks", _DDL_TASKS, _ddl_column_names(_DDL_TASKS))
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


def _default_local_shell_connection(host_os: str) -> tuple[str, str]:
    """Return (title, service_app) for the default local shell connection on host_os."""
    if "windows" in str(host_os or "").lower() or sys.platform == "win32":
        return "Local Shell (PowerShell)", "Local Shell (PowerShell)"
    return "Local Shell (Bash)", "Local Shell (Bash)"


def _migrate_legacy_metadata_connections(con: sqlite3.Connection, audit_ctx: tuple[str, str, Any]) -> None:
    """Promote any legacy metadata_json['connections'] arrays into real workspaces(target_type='connection') rows."""
    ub, uf, raw_ts = audit_ctx
    ts_val = float(to_epoch_ts(raw_ts) or now_ts())
    rows = con.execute(
        "SELECT id, project_id, host, os_type, metadata_json FROM workspaces "
        "WHERE target_type = 'computer' AND metadata_json LIKE '%\"connections\"%'"
    ).fetchall()
    for row in rows:
        cid, pid = int(row["id"]), row["project_id"]
        host, os_t = str(row["host"] or "127.0.0.1"), str(row["os_type"] or "")
        try:
            meta = json.loads(str(row["metadata_json"] or "{}"))
        except Exception:
            continue
        if not isinstance(meta, dict) or "connections" not in meta:
            continue
        raw_conns = meta.pop("connections", None)
        for c in (raw_conns if isinstance(raw_conns, list) else []):
            if not isinstance(c, dict):
                continue
            cname = str(c.get("name") or c.get("service_app") or "").strip()
            if not cname:
                continue
            proto = str(c.get("protocol") or "local").strip().lower() or "local"
            try:
                cport = max(0, min(65535, int(c.get("port") or 0)))
            except (TypeError, ValueError):
                cport = 0
            exists = con.execute(
                "SELECT id FROM workspaces WHERE parent_workspace_id = ? AND target_type = 'connection' "
                "AND LOWER(title) = LOWER(?) AND COALESCE(port, 0) = ?",
                (cid, cname, cport),
            ).fetchone()
            if exists is None:
                ckey = build_canonical_target_key(
                    "connection", name=cname, host=host, port=(cport or None), protocol=proto,
                    service_app=cname, parent_target_id=cid,
                )
                sn = ensure_unique_short_name(con, cname)
                con.execute(
                    "INSERT OR IGNORE INTO workspaces("
                    "project_id, parent_workspace_id, target_type, canonical_key, short_name, title, host, port, "
                    "protocol, service_app, os_type, uri_or_path, metadata_json, enabled, is_default, status, status_at, "
                    "updated_by, updated_from, updated_at"
                    ") VALUES(?, ?, 'connection', ?, ?, ?, ?, ?, ?, ?, ?, '', '{}', 1, 0, 'Active', ?, ?, ?, ?)",
                    (pid, cid, ckey, sn, cname, host, cport, proto, cname, os_t, ts_val, ub, uf, ts_val),
                )
        con.execute(
            "UPDATE workspaces SET metadata_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), ub, uf, ts_val, cid),
        )


def ensure_default_localhost_workspace(con: sqlite3.Connection, audit_ctx: tuple[str, str, Any]) -> None:
    """Seed a default 'localhost' computer Workspace and its starter local shell Connection row if missing."""
    ub, uf, raw_ts = audit_ctx
    ts_val = float(to_epoch_ts(raw_ts) or now_ts())
    host_os = detect_host_os_label()
    cnt = int(
        con.execute(
            "SELECT COUNT(*) FROM workspaces WHERE target_type = 'computer' AND LOWER(COALESCE(status, '')) != 'deleted'"
        ).fetchone()[0]
    )
    if cnt == 0:
        comp_name = (os.environ.get("COMPUTERNAME") or platform.node() or "localhost").strip() or "localhost"
        ckey = build_canonical_target_key("computer", name="localhost", host="127.0.0.1", protocol="local")
        con.execute(
            "INSERT OR IGNORE INTO workspaces("
            "project_id, parent_workspace_id, target_type, canonical_key, short_name, title, host, port, "
            "protocol, service_app, os_type, uri_or_path, metadata_json, enabled, is_default, status, status_at, "
            "updated_by, updated_from, updated_at"
            ") VALUES(NULL, NULL, 'computer', ?, 'localhost', 'localhost', '127.0.0.1', 0, 'local', '', ?, '', ?, 1, 1, 'Active', ?, ?, ?, ?)",
            (ckey, host_os, json.dumps({"hostname": comp_name, "default_local": True}), ts_val, ub, uf, ts_val),
        )
    _migrate_legacy_metadata_connections(con, audit_ctx)
    loc_row = con.execute(
        "SELECT id, os_type FROM workspaces WHERE target_type = 'computer' AND LOWER(short_name) = 'localhost' "
        "AND LOWER(COALESCE(status, '')) != 'deleted' ORDER BY id ASC LIMIT 1"
    ).fetchone()
    if loc_row is not None:
        loc_id = int(loc_row["id"])
        conn_cnt = int(
            con.execute(
                "SELECT COUNT(*) FROM workspaces WHERE parent_workspace_id = ? AND target_type = 'connection'",
                (loc_id,),
            ).fetchone()[0]
        )
        if conn_cnt == 0:
            loc_os = str(loc_row["os_type"] or host_os)
            c_title, c_app = _default_local_shell_connection(loc_os)
            c_key = build_canonical_target_key(
                "connection", name=c_title, host="127.0.0.1", protocol="local", service_app=c_app, parent_target_id=loc_id,
            )
            sn = ensure_unique_short_name(con, c_title)
            con.execute(
                "INSERT OR IGNORE INTO workspaces("
                "project_id, parent_workspace_id, target_type, canonical_key, short_name, title, host, port, "
                "protocol, service_app, os_type, uri_or_path, metadata_json, enabled, is_default, status, status_at, "
                "updated_by, updated_from, updated_at"
                ") VALUES(NULL, ?, 'connection', ?, ?, ?, '127.0.0.1', 0, 'local', ?, ?, '', '{}', 1, 1, 'Active', ?, ?, ?, ?)",
                (loc_id, c_key, sn, c_title, c_app, loc_os, ts_val, ub, uf, ts_val),
            )


def _ensure_additive_columns(con: sqlite3.Connection) -> None:
    additions: dict[str, list[tuple[str, str]]] = {
        "projects": [
            ("status_at", "REAL NOT NULL DEFAULT 0.0"),
            ("github_repo_url", "TEXT NOT NULL DEFAULT ''"),
            ("github_local_dir", "TEXT NOT NULL DEFAULT ''"),
            ("subcategories_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("scope_description", "TEXT NOT NULL DEFAULT ''"),
            ("is_standalone_app", "INTEGER NOT NULL DEFAULT 0"),
            ("preferred_ide", "TEXT NOT NULL DEFAULT ''"),
        ],
        "workspaces": [
            ("status", "TEXT NOT NULL DEFAULT 'Active'"),
            ("status_at", "REAL NOT NULL DEFAULT 0.0"),
        ],
        "tasks": [
            ("status_at", "REAL NOT NULL DEFAULT 0.0"),
            ("parent_task_id", "INTEGER REFERENCES tasks(id) ON DELETE SET NULL"),
            ("item_type", "TEXT NOT NULL DEFAULT 'Task'"),
            ("priority", "TEXT NOT NULL DEFAULT 'Medium'"),
            ("app_area", "TEXT NOT NULL DEFAULT ''"),
            ("ui_element", "TEXT NOT NULL DEFAULT ''"),
            ("cline_session_id", "TEXT NOT NULL DEFAULT ''"),
            ("cline_session_blob", "BLOB"),
            ("schedule_type", "TEXT NOT NULL DEFAULT 'one_off'"),
            ("schedule_cadence", "TEXT NOT NULL DEFAULT ''"),
            ("schedule_time", "TEXT NOT NULL DEFAULT ''"),
        ],
        "enhancements": [
            ("status_at", "REAL NOT NULL DEFAULT 0.0"),
            ("project_id", "INTEGER REFERENCES projects(id) ON DELETE SET NULL"),
            ("workspace_id", "INTEGER REFERENCES workspaces(id) ON DELETE SET NULL"),
            ("task_id", "INTEGER REFERENCES tasks(id) ON DELETE SET NULL"),
            ("project_name", "TEXT NOT NULL DEFAULT ''"),
            ("workspace_name", "TEXT NOT NULL DEFAULT ''"),
            ("task_title", "TEXT NOT NULL DEFAULT ''"),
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
                out = re.sub(re.escape(src), rep.replace("\\", r"\\"), out, flags=re.I)
        return out

    changed = 0
    for tbl, col in (("projects", "folder_path"), ("workspaces", "uri_or_path"), ("tasks", "task_dir"), ("settings", "value")):
        for rowid, val in con.execute(f'SELECT rowid, "{col}" FROM "{tbl}"').fetchall():
            if not isinstance(val, str) or not val:
                continue
            new_val = _rewrite(val)
            if new_val != val:
                with contextlib.suppress(sqlite3.IntegrityError):
                    con.execute(f'UPDATE "{tbl}" SET "{col}" = ? WHERE rowid = ?', (new_val, rowid))
                    changed += 1
    return changed



def _ddl_column_names(create_sql: str) -> list[str]:
    cols: list[str] = []
    for raw_ln in create_sql.splitlines()[1:-1]:
        ln = raw_ln.strip().rstrip(",")
        if not ln or ln.upper().startswith(("PRIMARY ", "UNIQUE ", "FOREIGN ", "CHECK ", "CONSTRAINT ")):
            continue
        cols.append(ln.split()[0].strip('"'))
    return cols


def _deduplicate_unique_titles(
    con: sqlite3.Connection, table: str, *, col: str = "title", scope_col: str = ""
) -> None:
    cols = {str(r[1]) for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()}
    if col not in cols or (scope_col and scope_col not in cols):
        return
    sel = (
        f'SELECT id, "{scope_col}", "{col}" FROM "{table}" ORDER BY id ASC'
        if scope_col else f'SELECT id, "{col}" FROM "{table}" ORDER BY id ASC'
    )
    seen: set[tuple[Any, str]] = set()
    for r in con.execute(sel).fetchall():
        rid = int(r[0])
        sc = r[1] if scope_col else None
        raw_t = str((r[2] if scope_col else r[1]) or f"{table[:-1].title()} {rid}").strip() or f"{table[:-1].title()} {rid}"
        key = (sc, raw_t.lower())
        if key not in seen:
            seen.add(key)
            continue
        n = 2
        cand = f"{raw_t} ({rid})"
        while (sc, cand.lower()) in seen:
            n += 1
            cand = f"{raw_t} ({rid}-{n})"
        seen.add((sc, cand.lower()))
        con.execute(f'UPDATE "{table}" SET "{col}" = ? WHERE id = ?', (cand, rid))


def _normalize_table_timestamps(con: sqlite3.Connection, table: str, now_val: float) -> None:
    """Convert legacy ISO/TEXT *_at values to REAL float (or NULL for nullable *_at) and backfill status_at."""
    cols = [str(r[1]) for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()]
    at_cols = [c for c in cols if c.endswith("_at")]
    if not at_cols:
        return
    col_sql = ", ".join(f'"{c}"' for c in ["rowid", *at_cols])
    for row in con.execute(f'SELECT {col_sql} FROM "{table}"').fetchall():
        rowid, updates, upd_ts = row[0], {}, None
        for idx, cname in enumerate(at_cols, start=1):
            raw = row[idx]
            conv = to_epoch_ts(raw, allow_none=(cname in _NULLABLE_AT_COLS))
            if cname == "updated_at":
                conv = float(conv) if (conv and conv > 0.0) else now_val
                upd_ts = conv
            if raw != conv or isinstance(raw, str):
                updates[cname] = conv
        for backfill_col in ("status_at", "created_at"):
            if backfill_col in at_cols:
                cur_v = updates.get(backfill_col, row[at_cols.index(backfill_col) + 1])
                if not ((to_epoch_ts(cur_v, allow_none=True) or 0.0) > 0.0):
                    updates[backfill_col] = upd_ts or now_val
        if updates:
            set_sql = ", ".join(f'"{k}" = ?' for k in updates)
            con.execute(f'UPDATE "{table}" SET {set_sql} WHERE rowid = ?', (*updates.values(), rowid))


def _ensure_schema_conformance(con: sqlite3.Connection, now_val: float | None = None) -> bool:
    eff_now = float(now_val) if now_val else now_ts()
    to_fix: list[tuple[str, str, dict[str, str]]] = []
    for tbl, ddl in _CANONICAL_TABLE_DDLS:
        tinfo = con.execute(f'PRAGMA table_info("{tbl}")').fetchall()
        cols = [str(r[1]) for r in tinfo]
        col_types = {str(r[1]): str(r[2] or "").upper() for r in tinfo}
        if not cols:
            continue
        sql_row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()
        cur_sql = str(sql_row[0] if sql_row else "").upper()
        needs = (
            tuple(cols[-3:]) != AUDIT_TAIL_COLS
            or "is_deleted" in cols
            or "deleted_at" in cols
            or any(c.endswith("_at") and t != "REAL" for c, t in col_types.items())
        )
        if tbl in _STATUS_TABLES and ("status_at" not in cols or "status" not in cols or cols.index("status_at") != cols.index("status") + 1):
            needs = True
        rename_map: dict[str, str] = {}
        if tbl == "workspaces":
            if "name" in cols and "title" not in cols:
                needs = True
                rename_map["title"] = "name"
            if "TITLE TEXT UNIQUE" not in cur_sql:
                needs = True
        elif (tbl == "projects" and "TITLE TEXT UNIQUE" not in cur_sql) or (
            tbl == "tasks" and ("UNIQUE(PROJECT_ID, TITLE" not in cur_sql or "cline_session_blob" not in cols)
        ):
            needs = True
        if needs:
            to_fix.append((tbl, ddl, rename_map))
    if not to_fix:
        for tbl, _ddl in _CANONICAL_TABLE_DDLS:
            _normalize_table_timestamps(con, tbl, eff_now)
        return False
    con.execute("PRAGMA foreign_keys = OFF;")
    try:
        for tbl, ddl, rename_map in to_fix:
            existing_cols = {str(r[1]) for r in con.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
            if "is_deleted" in existing_cols and "status" in existing_cols:
                has_da, has_sa = "deleted_at" in existing_cols, "status_at" in existing_cols
                sel_da = ", deleted_at" if has_da else ""
                for r in con.execute(f'SELECT rowid, status, updated_at{sel_da} FROM "{tbl}" WHERE COALESCE(is_deleted, 0) = 1').fetchall():
                    ts_del = (to_epoch_ts(r[3], allow_none=True) if has_da else None) or to_epoch_ts(r[2], allow_none=True) or eff_now
                    if has_sa:
                        con.execute(f'UPDATE "{tbl}" SET status = ?, status_at = ? WHERE rowid = ?', ("Deleted", float(ts_del), r[0]))
                    else:
                        con.execute(f'UPDATE "{tbl}" SET status = ? WHERE rowid = ?', ("Deleted", r[0]))
            if tbl == "projects":
                _deduplicate_unique_titles(con, "projects", col="title")
            elif tbl == "workspaces":
                _deduplicate_unique_titles(con, "workspaces", col=rename_map.get("title", "title"))
            elif tbl == "tasks":
                _deduplicate_unique_titles(con, "tasks", col="title", scope_col="project_id")
            pairs = [(dc, rename_map.get(dc, dc)) for dc in _ddl_column_names(ddl) if rename_map.get(dc, dc) in existing_cols]
            tmp = f"__v3_mig_{tbl}"
            con.execute(f'DROP TABLE IF EXISTS "{tmp}"')
            con.execute(ddl.replace(f"CREATE TABLE IF NOT EXISTS {tbl} (", f'CREATE TABLE "{tmp}" (', 1))
            if pairs:
                dst_s = ", ".join(f'"{dc}"' for dc, _ in pairs)
                src_s = ", ".join(f'"{sc}"' for _, sc in pairs)
                con.execute(f'INSERT INTO "{tmp}" ({dst_s}) SELECT {src_s} FROM "{tbl}"')
            con.execute(f'DROP TABLE "{tbl}"')
            con.execute(f'ALTER TABLE "{tmp}" RENAME TO "{tbl}"')
            _normalize_table_timestamps(con, tbl, eff_now)
        con.executescript(_INDEXES_SQL)
    finally:
        con.execute("PRAGMA foreign_keys = ON;")
    return True


def init_v3_db(con: sqlite3.Connection, audit_ctx: tuple[str, str, Any]) -> bool:
    """Initialize or migrate database to the clean 6-table Core schema (v5)."""
    ub, uf, raw_ts = audit_ctx
    ts_val = float(to_epoch_ts(raw_ts) or now_ts())
    norm_audit = (ub, uf, ts_val)
    migrated = False
    if _needs_v3_migration(con):
        _migrate_v2_to_v3(con, norm_audit)
        migrated = True
    else:
        con.executescript(SCHEMA_V3_SQL)
    _ensure_additive_columns(con)
    if _ensure_schema_conformance(con, now_val=ts_val):
        migrated = True
    con.execute(
        "INSERT OR REPLACE INTO settings(key, value, updated_by, updated_from, updated_at) VALUES('schema_version', ?, ?, ?, ?)",
        (SCHEMA_V3_VERSION, ub, uf, ts_val),
    )
    for (pid,) in con.execute("SELECT id FROM projects WHERE project_uuid IS NULL OR project_uuid = ''").fetchall():
        con.execute("UPDATE projects SET project_uuid = ? WHERE id = ?", (str(uuid.uuid4()), int(pid)))
    ensure_default_localhost_workspace(con, norm_audit)
    return migrated


# ===========================================================================
# Portable Paths & Environment Resolution (absorbed from hub_paths.py)
# ===========================================================================

from contextlib import contextmanager
import ctypes
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

_DLL_DIR_LOCK = threading.Lock()
_TEMP_PATHS_LOCK = threading.Lock()
_REGISTERED_TEMP_PATHS: set[Path] = set()
_MEI_MARKER_NAME = ".ai_primer_agent_mei"
_APP_TEMP_PREFIXES: tuple[str, ...] = (
    "devhub_ch_",
    "hub_llm_disc_",
    "hub_npm_tb_",
    "hub_unzip_",
    "aaa_smoke_",
    "ai_primer_tmp_",
)
_APP_TEMP_EXACT: tuple[str, ...] = ("DevHub_Installers",)
_LEGACY_MEI_LOCK_FILES: frozenset[str] = frozenset({"vcruntime140.dll", "vcruntime140_1.dll"})
STARTF_TITLEISLINKNAME = 0x00000800
_SHORTCUT_DIR_CACHE: list[Path | None] = []
_LNK_TARGET_CACHE: dict[tuple[str, int, int], Path | None] = {}


def resolve_shortcut_dir_from_startup(flags: int, title: str | None) -> Path | None:
    """Return the parent directory of a Windows .lnk shortcut from STARTUPINFOW flags/title, or None."""
    if not (int(flags or 0) & STARTF_TITLEISLINKNAME):
        return None
    raw = str(title or "").strip().strip('"')
    if not raw or not raw.lower().endswith(".lnk"):
        return None
    try:
        parent = Path(raw).expanduser().resolve().parent
        return parent if parent.is_dir() else None
    except OSError:
        return None


def _read_self_startup_link_win32() -> tuple[int, str]:
    from ctypes import wintypes

    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
        ]

    si = _STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    ctypes.windll.kernel32.GetStartupInfoW(ctypes.byref(si))
    return int(si.dwFlags or 0), str(si.lpTitle or "")


def _read_parent_bootloader_link_win32(expected_exe_name: str) -> tuple[int, str]:
    """Read STARTF_TITLEISLINKNAME + lpTitle from our PyInstaller --onefile parent bootloader's PEB."""
    from ctypes import wintypes

    ppid = int(os.getppid() or 0)
    if ppid <= 0:
        return 0, ""
    k32 = ctypes.windll.kernel32
    ntdll = ctypes.windll.ntdll
    h_proc = k32.OpenProcess(0x0400 | 0x0010, False, ppid)  # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
    if not h_proc:
        return 0, ""
    try:
        # Only inspect our own parent bootloader executable (never unrelated processes)
        img_buf = ctypes.create_unicode_buffer(1024)
        img_sz = wintypes.DWORD(len(img_buf))
        if not k32.QueryFullProcessImageNameW(h_proc, 0, img_buf, ctypes.byref(img_sz)):
            return 0, ""
        if Path(img_buf.value).name.lower() != expected_exe_name.lower():
            return 0, ""

        class _PBI(ctypes.Structure):
            _fields_ = [
                ("Reserved1", ctypes.c_void_p), ("PebBaseAddress", ctypes.c_void_p),
                ("Reserved2", ctypes.c_void_p * 2), ("UniqueProcessId", ctypes.c_void_p),
                ("InheritedFromUniqueProcessId", ctypes.c_void_p),
            ]

        class _USTR(ctypes.Structure):
            _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

        pbi = _PBI()
        ret_len = wintypes.ULONG(0)
        if ntdll.NtQueryInformationProcess(h_proc, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), ctypes.byref(ret_len)) != 0:
            return 0, ""
        if not pbi.PebBaseAddress:
            return 0, ""
        is_64 = (ctypes.sizeof(ctypes.c_void_p) == 8)
        pp_off, wf_off, wt_off = (0x20, 0xA4, 0xB0) if is_64 else (0x10, 0x68, 0x70)
        pp_ptr = ctypes.c_uint64(0) if is_64 else ctypes.c_uint32(0)
        nread = ctypes.c_size_t(0)
        if not k32.ReadProcessMemory(
            h_proc, ctypes.c_void_p(int(pbi.PebBaseAddress) + pp_off),
            ctypes.byref(pp_ptr), ctypes.sizeof(pp_ptr), ctypes.byref(nread),
        ) or not pp_ptr.value:
            return 0, ""
        wflags = wintypes.ULONG(0)
        k32.ReadProcessMemory(
            h_proc, ctypes.c_void_p(int(pp_ptr.value) + wf_off),
            ctypes.byref(wflags), ctypes.sizeof(wflags), ctypes.byref(nread),
        )
        us = _USTR()
        if not k32.ReadProcessMemory(
            h_proc, ctypes.c_void_p(int(pp_ptr.value) + wt_off),
            ctypes.byref(us), ctypes.sizeof(us), ctypes.byref(nread),
        ):
            return int(wflags.value), ""
        if not us.Length or not us.Buffer or us.Length > 4096:
            return int(wflags.value), ""
        tbuf = ctypes.create_string_buffer(int(us.Length))
        if not k32.ReadProcessMemory(h_proc, ctypes.c_void_p(int(us.Buffer)), tbuf, int(us.Length), ctypes.byref(nread)):
            return int(wflags.value), ""
        return int(wflags.value), tbuf.raw.decode("utf-16-le", errors="ignore")
    except Exception:
        return 0, ""
    finally:
        try:
            k32.CloseHandle(h_proc)
        except Exception:
            pass


def _cli_work_dir_arg() -> Path | None:
    """Parse optional --work-dir <path> from sys.argv early (before argparse runs)."""
    argv = list(sys.argv[1:])
    for i, tok in enumerate(argv):
        raw = ""
        if tok == "--work-dir" and i + 1 < len(argv):
            raw = argv[i + 1]
        elif tok.startswith("--work-dir="):
            raw = tok.split("=", 1)[1]
        raw = str(raw or "").strip().strip('"')
        if raw:
            try:
                p = Path(raw).expanduser().resolve()
                if p.is_dir():
                    return p
            except OSError:
                pass
    return None


def get_launch_shortcut_dir(*, refresh: bool = False) -> Path | None:
    """Return the folder storing the .lnk shortcut used to launch the app (or None for direct launch)."""
    env_ov = str(os.environ.get("AI_PRIMER_SHORTCUT_DIR") or "").strip().strip('"')
    if env_ov:
        try:
            p_ov = Path(env_ov).expanduser().resolve()
            if p_ov.is_dir():
                return p_ov
        except OSError:
            pass
    cli_wd = _cli_work_dir_arg()
    if cli_wd is not None:
        return cli_wd
    if _SHORTCUT_DIR_CACHE and not refresh:
        return _SHORTCUT_DIR_CACHE[0]
    found: Path | None = None
    if sys.platform == "win32":
        try:
            fl, ti = _read_self_startup_link_win32()
            found = resolve_shortcut_dir_from_startup(fl, ti)
            if found is None and is_frozen():
                pfl, pti = _read_parent_bootloader_link_win32(Path(sys.executable).name)
                found = resolve_shortcut_dir_from_startup(pfl, pti)
        except Exception:
            found = None
    if _SHORTCUT_DIR_CACHE:
        _SHORTCUT_DIR_CACHE[0] = found
    else:
        _SHORTCUT_DIR_CACHE.append(found)
    return found


def resolve_windows_lnk_target(lnk_path: str | Path) -> Path | None:
    """Resolve a Windows .lnk shortcut's TargetPath (cached by path/mtime/size; returns Path or None)."""
    if sys.platform != "win32":
        return None
    try:
        p = Path(lnk_path).expanduser().resolve()
        if not p.is_file() or p.suffix.lower() != ".lnk":
            return None
        st = p.stat()
        ck = (str(p).lower(), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None
    if ck in _LNK_TARGET_CACHE:
        return _LNK_TARGET_CACHE[ck]
    import subprocess
    ps_q = "'" + str(p).replace("'", "''") + "'"
    ps_cmd = f"$w = New-Object -ComObject WScript.Shell; $s = $w.CreateShortcut({ps_q}); Write-Output $s.TargetPath"
    res_p: Path | None = None
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw_t = (r.stdout or "").strip().strip('"')
        if r.returncode == 0 and raw_t:
            cand = Path(raw_t).expanduser()
            if cand.exists():
                res_p = cand.resolve()
    except Exception:
        res_p = None
    _LNK_TARGET_CACHE[ck] = res_p
    return res_p


def is_frozen() -> bool:
    """Return True when executing from a compiled PyInstaller/Nuitka executable."""
    return bool(getattr(sys, "frozen", False))


def ensure_app_launch_shortcut(
    app_root: str | Path,
    *,
    exe_name: str = "AI_Primer_Agent.exe",
    shortcut_name: str = "AI_Primer_Agent.lnk",
) -> Path | None:
    """Create or refresh a copyable Windows .lnk shortcut alongside AI_Primer_Agent.exe.

    Users can copy this shortcut into any project folder; launching it opens that folder as the
    working folder (process CWD + Active Project) while keeping Software/Data/LocalLLM at app_root.
    """
    if sys.platform != "win32":
        return None
    root = Path(app_root).expanduser().resolve()
    exe_path = root / exe_name
    if not exe_path.is_file():
        return None
    lnk_path = root / shortcut_name
    import subprocess

    def _ps_q(s: str) -> str:
        return "'" + str(s).replace("'", "''") + "'"

    ps_cmd = (
        "$w = New-Object -ComObject WScript.Shell; "
        f"$s = $w.CreateShortcut({_ps_q(str(lnk_path))}); "
        f"$s.TargetPath = {_ps_q(str(exe_path))}; "
        "$s.WorkingDirectory = ''; "
        f"$s.IconLocation = {_ps_q(str(exe_path) + ',0')}; "
        "$s.Description = 'Launch AI Primer Agent in the folder where this shortcut is stored (copy to any project folder).'; "
        "$s.Save()"
    )
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return lnk_path if (r.returncode == 0 and lnk_path.is_file()) else None
    except Exception:
        return None


def get_install_root() -> Path:
    """Return the executable/repo installation directory (where AI_Primer_Agent.exe & shared Software/LocalLLM live)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_app_root() -> Path:
    """Return the active working root: shortcut's folder when launched via .lnk/--work-dir, else install root."""
    sc_dir = get_launch_shortcut_dir()
    if sc_dir is not None and sc_dir.is_dir():
        return sc_dir
    return get_install_root()


def get_bundle_root() -> Path:
    """Return the read-only bundled assets root (sys._MEIPASS when frozen)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bin_dir() -> Path:
    """Return directory containing bin/ helper scripts (prefers APP_ROOT\\bin, then install root, then sys._MEIPASS)."""
    for base in (get_app_root(), get_install_root(), get_bundle_root()):
        cand = base / "bin"
        if cand.is_dir():
            return cand
    return get_bundle_root()


def get_tests_dir() -> Path:
    """Return directory containing tests/ modules & regression_cases.json (falls back to bin/ for legacy installs)."""
    for base in (get_app_root(), get_install_root(), get_bundle_root()):
        cand = base / "tests"
        if cand.is_dir():
            return cand
    return get_bin_dir()


def resolve_runtime_helper(filename: str) -> Path:
    """Resolve a helper script (e.g. gemini_relay_node.cjs) OUTSIDE sys._MEIPASS so child processes never lock _MEI*."""
    app_cand = get_app_root() / "bin" / filename
    if app_cand.is_file():
        return app_cand
    inst_cand = get_install_root() / "bin" / filename
    if inst_cand.is_file():
        return inst_cand
    bun_cand = get_bundle_root() / "bin" / filename
    if not bun_cand.is_file():
        return app_cand
    if not is_frozen():
        return bun_cand
    import os
    cache_dir = get_portable_data_dir() / "runtime" if is_portable_install() else (
        Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "DevHub" / "runtime"
    )
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        dst = cache_dir / filename
        if (not dst.is_file()) or (dst.stat().st_size != bun_cand.stat().st_size):
            shutil.copy2(bun_cand, dst)
        return dst
    except OSError:
        return bun_cand


def clean_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build a child-process environment free of PyInstaller sys._MEIPASS paths to prevent _MEI* cleanup locks."""
    import os
    env = os.environ.copy()
    meipass = str(getattr(sys, "_MEIPASS", "") or "").strip()
    if meipass:
        mei_norm = os.path.normcase(os.path.normpath(meipass))
        for k in ("_MEIPASS2", "PYI_APPLICATION_HOME_DIR", "TCL_LIBRARY", "TK_LIBRARY"):
            val = env.get(k, "")
            if k in ("_MEIPASS2", "PYI_APPLICATION_HOME_DIR") or (val and os.path.normcase(os.path.normpath(val)).startswith(mei_norm)):
                env.pop(k, None)
        for path_var in ("PATH", "Path", "PYTHONPATH"):
            if path_var in env and env[path_var]:
                parts = [
                    p for p in env[path_var].split(os.pathsep)
                    if p and not os.path.normcase(os.path.normpath(p)).startswith(mei_norm)
                ]
                env[path_var] = os.pathsep.join(parts)
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if extra:
        env.update(extra)
    return env


@contextmanager
def isolated_child_dll_dir():
    """Temporarily clear Windows SetDllDirectoryW(sys._MEIPASS) while spawning a child process.

    Prevents detached/long-lived children (e.g. llama-server.exe, node.exe, conhost.exe) from
    inheriting PyInstaller's _MEI* DLL search directory and locking VCRUNTIME140*.dll on exit.
    """
    if sys.platform != "win32" or not is_frozen():
        yield
        return
    with _DLL_DIR_LOCK:
        prev_dir = ""
        restored = False
        k32 = None
        try:
            k32 = ctypes.windll.kernel32
            buf = ctypes.create_unicode_buffer(1024)
            n = int(k32.GetDllDirectoryW(len(buf), buf) or 0)
            if 0 < n < len(buf):
                prev_dir = buf.value
            k32.SetDllDirectoryW(None)
            restored = True
        except Exception:
            k32 = None
        try:
            yield
        finally:
            if restored and k32 is not None:
                try:
                    k32.SetDllDirectoryW(prev_dir or None)
                except Exception:
                    pass


def _is_pid_alive(pid: int) -> bool:
    if int(pid or 0) <= 0:
        return False
    if sys.platform == "win32":
        try:
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return int(code.value) == 259  # STILL_ACTIVE
                return True
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def mark_current_meipass() -> Path | None:
    """Stamp the active PyInstaller sys._MEIPASS directory with our PID marker for safe orphan cleanup."""
    if not is_frozen():
        return None
    meipass = str(getattr(sys, "_MEIPASS", "") or "").strip()
    if not meipass:
        return None
    marker = Path(meipass) / _MEI_MARKER_NAME
    try:
        marker.write_text(str(os.getpid()), encoding="utf-8")
        return marker
    except OSError:
        return None


def register_temp_path(path: str | Path) -> Path:
    """Register a session-created temporary file or folder for automatic removal on app exit."""
    p = Path(path)
    with _TEMP_PATHS_LOCK:
        _REGISTERED_TEMP_PATHS.add(p)
    return p


def _remove_path_best_effort(p: Path) -> bool:
    try:
        if p.is_symlink() or p.is_file():
            p.unlink(missing_ok=True)
            return not p.exists()
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
            return not p.exists()
    except OSError:
        return False
    return False


def cleanup_temp_artifacts(
    *,
    temp_dir: str | Path | None = None,
    include_stale_mei: bool = True,
    min_age_sec: float = 60.0,
) -> dict[str, int]:
    """Remove session-registered temp files/folders plus stale unlocked AI Primer Agent temp & _MEI* orphans."""
    removed_session = 0
    removed_app = 0
    removed_mei = 0
    now = time.time()

    with _TEMP_PATHS_LOCK:
        reg = list(_REGISTERED_TEMP_PATHS)
        _REGISTERED_TEMP_PATHS.clear()
    for p in reg:
        if _remove_path_best_effort(p):
            removed_session += 1

    tbase = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    if not tbase.is_dir():
        return {"session": removed_session, "app": removed_app, "mei": removed_mei}

    cur_mei = ""
    if is_frozen():
        mp = str(getattr(sys, "_MEIPASS", "") or "").strip()
        if mp:
            cur_mei = os.path.normcase(os.path.normpath(mp))

    try:
        entries = list(tbase.iterdir())
    except OSError:
        entries = []

    for ent in entries:
        name = ent.name
        low = name.lower()
        try:
            age = max(0.0, now - ent.stat().st_mtime)
        except OSError:
            continue

        if any(low.startswith(pref) for pref in _APP_TEMP_PREFIXES) or name in _APP_TEMP_EXACT:
            if age >= min_age_sec and _remove_path_best_effort(ent):
                removed_app += 1
            continue

        if include_stale_mei and name.startswith("_MEI") and ent.is_dir():
            if cur_mei and os.path.normcase(os.path.normpath(str(ent))) == cur_mei:
                continue
            marker = ent / _MEI_MARKER_NAME
            should_prune = False
            if marker.is_file():
                try:
                    owner_pid = int(marker.read_text(encoding="utf-8").strip() or "0")
                except Exception:
                    owner_pid = 0
                if owner_pid != os.getpid() and not _is_pid_alive(owner_pid):
                    should_prune = True
            elif age >= min_age_sec:
                # Legacy orphan signature from prior builds: empty _MEI* or only VCRUNTIME140*.dll left behind
                try:
                    children = [c.name.lower() for c in ent.iterdir()]
                except OSError:
                    children = None
                if children is not None and (len(children) == 0 or set(children).issubset(_LEGACY_MEI_LOCK_FILES)):
                    should_prune = True
            if should_prune and _remove_path_best_effort(ent):
                removed_mei += 1

    return {"session": removed_session, "app": removed_app, "mei": removed_mei}


def get_sysadmin_bin_dir() -> Path:
    """Return directory containing SysAdmin helper scripts (sysadmin-run.ps1, ssh-dpapi.ps1, etc.)."""
    for base in (get_app_root(), get_install_root()):
        cand = base / "SysAdmin" / "bin"
        if (cand / "sysadmin-run.ps1").is_file():
            return cand
    bun_cand = get_bundle_root() / "SysAdmin" / "bin"
    if bun_cand.is_dir():
        return bun_cand
    return get_app_root() / "SysAdmin" / "bin"


def get_templates_root() -> Path:
    """Return Templates root (<APP_ROOT>\\Templates), falling back to install root then bundled templates."""
    for base in (get_app_root(), get_install_root(), get_bundle_root()):
        tpl = base / "Templates"
        if (tpl / "_Common").is_dir():
            return tpl
    bun_tpl = get_bundle_root() / "Templates"
    if bun_tpl.is_dir():
        return bun_tpl
    for base in (get_app_root(), get_install_root(), get_bundle_root()):
        leg = base / "Projects" / "Templates"
        if (leg / "_Common").is_dir() or leg.is_dir():
            return leg
    return get_app_root() / "Templates"


SOFTWARE_DIRNAME = "Software"
THIRD_PARTY_TOOL_DIRS: tuple[str, ...] = (
    "Cline",
    "DebugTools",
    "ExcelCLI",
    "Git",
    "NodeJS",
    "OpenSSH",
    "Python",
    "Thonny",
    "WP-CLI",
    "XAMPP",
)


def get_software_dir(portable_root: Path | None = None) -> Path:
    """Return <APP_ROOT>\\Software containing bundled 3rd-party software (LocalLLM stays at root)."""
    root = Path(portable_root) if portable_root else get_app_root()
    return root / SOFTWARE_DIRNAME


def is_shortcut_work_root(root: Path | None = None) -> bool:
    """Return True strictly when launched via a .lnk/--work-dir shortcut into a folder other than install root."""
    sc = get_launch_shortcut_dir()
    if sc is None:
        return False
    inst = get_install_root().resolve()
    eff = Path(root).resolve() if root is not None else get_app_root().resolve()
    return eff == sc.resolve() and eff != inst


def _search_roots(portable_root: Path | None = None) -> list[Path]:
    """Return [active_root] plus [install_root] strictly when active_root is a shortcut work root."""
    root = Path(portable_root).resolve() if portable_root else get_app_root().resolve()
    if is_shortcut_work_root(root):
        return [root, get_install_root().resolve()]
    return [root]


def resolve_software_path(rel_path: str | Path, portable_root: Path | None = None) -> Path:
    """Resolve a 3rd-party tool path under <APP_ROOT>\\Software\\<rel>, falling back to <EXE_ROOT>\\Software\\<rel>."""
    roots = _search_roots(portable_root)
    rel = Path(rel_path)
    for r in roots:
        sw_cand = r / SOFTWARE_DIRNAME / rel
        if sw_cand.exists():
            return sw_cand
        leg_cand = r / rel
        if leg_cand.exists():
            return leg_cand
    return roots[0] / SOFTWARE_DIRNAME / rel


def find_portable_python(portable_root: Path | None = None, require_venv: bool = False) -> str:
    """Locate a real python.exe (never a frozen GUI .exe) checking APP_ROOT\\Software\\ then install root."""
    roots = _search_roots(portable_root)
    candidates: list[Path] = []
    for r in roots:
        candidates.extend([
            r / SOFTWARE_DIRNAME / "Thonny" / "python.exe",
            r / "Thonny" / "python.exe",
        ])
    if not require_venv:
        for r in roots:
            candidates.extend([
                r / SOFTWARE_DIRNAME / "Python" / "python.exe",
                r / "Python" / "python.exe",
            ])
    if not is_frozen():
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            candidates.append(exe.with_name("python.exe"))
        else:
            candidates.append(exe)
    for c in candidates:
        if c.is_file():
            return str(c)
    for name in ("python", "python3"):
        w = shutil.which(name)
        if w:
            return w
    if require_venv:
        for r in roots:
            for cand in (r / SOFTWARE_DIRNAME / "Python" / "python.exe", r / "Python" / "python.exe"):
                if cand.is_file():
                    return str(cand)
    return ""


def find_portable_node(portable_root: Path | None = None) -> str:
    """Locate portable Software\\NodeJS\\node.exe across active root & install root, falling back to PATH node."""
    for r in _search_roots(portable_root):
        for cand in (r / SOFTWARE_DIRNAME / "NodeJS" / "node.exe", r / "NodeJS" / "node.exe"):
            if cand.is_file():
                return str(cand)
    return shutil.which("node") or ""


def get_portable_cline_home(portable_root: Path | None = None) -> Path:
    """Return the portable Cline CLI home (checks <APP_ROOT>\\Software\\Cline then <EXE_ROOT>\\Software\\Cline)."""
    return resolve_software_path("Cline", portable_root)


def get_portable_cline_data_dir(portable_root: Path | None = None) -> Path:
    """Return project-isolated Cline data dir (prefers <root>\\Software\\Cline\\data, else <root>\\Data\\cline_data when shortcut-launched)."""
    root = Path(portable_root).resolve() if portable_root else get_app_root().resolve()
    sw_d = root / SOFTWARE_DIRNAME / "Cline" / "data"
    if sw_d.is_dir():
        return sw_d
    leg_d = root / "Cline" / "data"
    if leg_d.is_dir():
        return leg_d
    if root != get_install_root().resolve():
        return root / "Data" / "cline_data"
    return sw_d


def is_portable_install(app_root: Path | None = None) -> bool:
    """Return True when running as a frozen setup or self-contained portable install."""
    root = Path(app_root) if app_root else get_app_root()
    if is_frozen():
        return True
    if (root / ".portable_install").is_file():
        return True
    if (root / "Data" / "hub.db").is_file():
        return True
    return False


def get_portable_data_dir(app_root: Path | None = None) -> Path:
    """Return <APP_ROOT>\\Data for self-contained portable installations."""
    root = Path(app_root) if app_root else get_app_root()
    return root / "Data"


def get_default_db_path(app_root: Path | None = None) -> Path:
    """Return SQLite DB path: <APP_ROOT>\\Data\\hub.db for self-contained installs, else %LOCALAPPDATA%\\DevHub\\hub.db."""
    import os
    root = Path(app_root) if app_root else get_app_root()
    if is_portable_install(root):
        return get_portable_data_dir(root) / "hub.db"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DevHub" / "hub.db"


def get_default_vault_path(app_root: Path | None = None) -> Path:
    """Return DPAPI vault path: <APP_ROOT>\\Data\\dpapi for self-contained installs, else %LOCALAPPDATA%\\DevHub\\dpapi."""
    import os
    root = Path(app_root) if app_root else get_app_root()
    if is_portable_install(root):
        return get_portable_data_dir(root) / "dpapi"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DevHub" / "dpapi"


def ensure_portable_cline_home(portable_root: Path | None = None) -> Path:
    """Ensure isolated Cline data/settings & skills exist and mirror bundled Skills non-destructively."""
    root = Path(portable_root) if portable_root else get_app_root()
    data_d = get_portable_cline_data_dir(root)
    home = data_d.parent
    (data_d / "settings").mkdir(parents=True, exist_ok=True)
    sk_dst = home / "skills"
    sk_dst.mkdir(parents=True, exist_ok=True)
    sk_src = next((r / "Skills" for r in _search_roots(root) if (r / "Skills").is_dir()), root / "Skills")
    if sk_src.is_dir():
        for ent in sk_src.iterdir():
            if ent.is_dir() and (ent / "SKILL.md").is_file():
                dst = sk_dst / ent.name
                if not dst.exists():
                    try:
                        shutil.copytree(ent, dst)
                    except OSError:
                        pass
    return home


# ===========================================================================
# Per-User Windows DPAPI Credential Vault (absorbed from hub_vault.py)
# ===========================================================================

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
    return get_default_vault_path()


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
    """Securely store a target computer username in the per-user DPAPI """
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
    """Retrieve a target computer username from the per-user DPAPI """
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
    """Securely store an LLM API key in the per-user DPAPI """
    p = (provider or "").strip().lower()
    k = (api_key or "").strip()
    if not p or not k or k == "local-key":
        return
    doc = _read_vault(vault_path)
    doc["api_keys"][p] = k
    _write_vault(doc, vault_path)


def get_api_key(provider: str, vault_path: Path | None = None) -> str:
    """Retrieve an LLM API key from the per-user DPAPI """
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


# ===========================================================================
# Sanitized Diagnostic Logger (absorbed from hub_logger.py)
# ===========================================================================

import argparse
import datetime as _dt
import getpass
import json
import os
import re
import threading
import traceback
from pathlib import Path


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
    if is_portable_install():
        return get_app_root() / "Logs"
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
    out = redact_secrets(str(text or ""))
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
            tighten_file_acl(path)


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


# ===========================================================================
# 6-Table SQLite CRUD, Enhancements & Cline Queue (absorbed from hub_db.py)
# ===========================================================================

import contextlib
import datetime as _dt
import getpass
import json
import os
import re
import socket
import sqlite3
from pathlib import Path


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


_DB_INTERNAL_FILES = frozenset({"storage.py", "hub_db.py", "hub_db_v3.py", "hub_db_targets.py"})


def _resolve_audit_program_and_caller() -> tuple[str, str]:
    """Identify the running program and the triggering module:function that called the DB update (for diagnostics/profiling)."""
    import inspect as _ins
    import sys as _sys

    if getattr(_sys, "frozen", False):
        prog = Path(_sys.executable).name or "AI_Primer_Agent.exe"
    else:
        argv0 = str((_sys.argv[0] if _sys.argv else "") or "").strip()
        prog = Path(argv0).name if argv0 and argv0 not in ("-c", "-") else (Path(_sys.executable).name or "python")

    caller_mod, caller_fn = "", ""
    fallback_mod, fallback_fn = "", ""
    fr = _ins.currentframe()
    try:
        f = fr.f_back if fr is not None else None
        while f is not None:
            fn_name = str(f.f_code.co_name or "").strip()
            file_name = Path(str(f.f_code.co_filename or "")).name
            if not file_name or fn_name in ("get_audit_source", "get_audit_context", "_resolve_audit_program_and_caller", "<lambda>"):
                f = f.f_back
                continue
            if file_name in _DB_INTERNAL_FILES:
                if not fallback_fn and fn_name not in ("_connect", "init_db", "init_v3_db"):
                    fallback_mod, fallback_fn = file_name, fn_name
                f = f.f_back
                continue
            if file_name == "hub_backend.py" and len(f.f_code.co_code) < 90 and f.f_back is not None:
                nf_name = Path(str(f.f_back.f_code.co_filename or "")).name
                if nf_name and nf_name.endswith(".py") and nf_name not in ("contextlib.py", "threading.py"):
                    if not fallback_fn:
                        fallback_mod, fallback_fn = file_name, fn_name
                    f = f.f_back
                    continue
            caller_mod, caller_fn = file_name, fn_name
            break
    finally:
        del fr
    mod = caller_mod or fallback_mod or prog
    fn = caller_fn or fallback_fn or "<module>"
    return prog, f"{mod}:{fn}"


def get_audit_context(ts: float | str | None = None) -> tuple[str, str, float]:
    """Return (updated_by, updated_from, updated_at) audit stamp tuple with float Unix epoch timestamp."""
    ts_val = to_epoch_ts(ts, allow_none=True) if ts not in (None, "") else None
    now_val = ts_val if (ts_val is not None and ts_val > 0.0) else now_ts()
    host_tag = get_audit_source()
    prog, caller = _resolve_audit_program_and_caller()
    updated_from = f"{host_tag} | {prog} | {caller}"
    return (get_audit_user(), updated_from, now_val)


def ensure_unique_title_in_con(
    con: sqlite3.Connection,
    table: str,
    desired_title: str,
    *,
    exclude_id: int | None = None,
    project_id: int | None = None,
) -> str:
    """Resolve title uniqueness cleanly: disambiguate archived status='Deleted' collisions first, else suffix (2), (3)..."""
    base = (desired_title or table[:-1].title()).strip() or table[:-1].title()

    def _find(cand: str):
        where = ["lower(title) = lower(?)"]
        params: list[Any] = [cand]
        if project_id is not None:
            where.append("project_id = ?")
            params.append(int(project_id))
        if exclude_id is not None:
            where.append("id != ?")
            params.append(int(exclude_id))
        return con.execute(f'SELECT id, status FROM "{table}" WHERE ' + " AND ".join(where) + " LIMIT 1", params).fetchone()

    hit = _find(base)
    if hit is None:
        return base
    if str(hit["status"] or "").strip().lower() == "deleted":
        did = int(hit["id"])
        arch = f"{base} [deleted #{did}]"
        n_a = 2
        while _find(arch) is not None:
            arch = f"{base} [deleted #{did}-{n_a}]"
            n_a += 1
        con.execute(f'UPDATE "{table}" SET title = ? WHERE id = ?', (arch, did))
        return base
    n = 2
    cand = f"{base} ({n})"
    while _find(cand) is not None:
        n += 1
        cand = f"{base} ({n})"
    return cand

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
    return get_default_db_path()


@contextlib.contextmanager
def _connect(db_path: Path | None = None):
    p = db_path or default_db_path()
    if os.environ.get("AI_PRIMER_TEST_ISOLATION") == "1":
        try:
            prod_db = (get_install_root() / "Data" / "hub.db").resolve()
            if p.resolve() == prod_db:
                raise RuntimeError(f"Test isolation violation: attempted to open live production DB {p}")
        except OSError:
            pass
    p.parent.mkdir(parents=True, exist_ok=True)
    is_new = not p.is_file()
    con = sqlite3.connect(str(p), timeout=5.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON;")
    if is_new:
        tighten_file_acl(p)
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

    p = db_path or default_db_path()
    migrated = False
    with _connect(p) as con:
        audit = get_audit_context()
        migrated = init_v3_db(con, audit)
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
        return _public_task_dict(row) if row else None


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
        if cur is not None and str(cur["status"] or "").strip().lower() == "deleted":
            did = int(cur["id"])
            con.execute("UPDATE projects SET folder_path = ? WHERE id = ?", (f"{fp} [deleted #{did}]", did))
            cur = None
        if cur is None:
            eff_title = ensure_unique_title_in_con(con, "projects", (title or Path(fp).name or "Project").strip())
            con.execute(
                """
                INSERT INTO projects(
                    folder_path, title, platform, created_date, description,
                    target_date, actual_date, status, status_at, brag, comments,
                    updated_by, updated_from, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fp, eff_title,
                    platform or "IT Services", created_date or today,
                    redact_secrets(description),
                    target_date or "", actual_date or "",
                    status or "In Progress", now_iso,
                    brag if brag is not None else "Green",
                    redact_secrets(comments or ""), ub, uf, now_iso,
                ),
            )
        else:
            eff_title = ensure_unique_title_in_con(
                con, "projects", (title or cur["title"]).strip(), exclude_id=int(cur["id"]),
            )
            eff_st = status if status is not None else cur["status"]
            st_at = _resolve_status_at(cur["status"], eff_st, cur["status_at"], now_iso)
            con.execute(
                """
                UPDATE projects
                SET title = ?, platform = ?,
                    description = CASE WHEN ? != '' AND description = '' THEN ? ELSE description END,
                    target_date = COALESCE(?, target_date),
                    actual_date = COALESCE(?, actual_date),
                    status = ?,
                    status_at = ?,
                    brag = COALESCE(?, brag),
                    comments = COALESCE(?, comments),
                    updated_by = ?, updated_from = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    eff_title, platform or cur["platform"],
                    description, redact_secrets(description),
                    target_date, actual_date, eff_st, st_at, brag,
                    redact_secrets(comments) if comments is not None else None,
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
                (redact_secrets(scope_description.strip()) if scope_description is not None else None),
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
        "old_value": redact_secrets(str("" if old_val is None else old_val)),
        "new_value": redact_secrets(str("" if new_val is None else new_val)),
        "change_type": str(change_type or "edit"),
        "note": redact_secrets(str(note or "")),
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
                f"[{format_ts(now_iso, short=True)}] Schedule slippage: {source_label} target date ({new_target_date}) "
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
                fields = dict(fields, actual_date=_dt.date.today().isoformat())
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
                v = redact_secrets(raw) if k in ("description", "comments") else raw
            old_v = cur[k]
            if locked and k in LOCKED_PROJECT_FIELDS and str(v or "") != str(old_v or ""):
                raise ValueError(
                    f"Cannot modify '{k}' on Project '{cur['title']}' because it is linked to Testing (data integrity lock). "
                    "Governance fields (Status, BRAG, Dates, Comments) remain editable."
                )
            sets.append(f"{k} = ?")
            vals.append(v)
            if k == "status":
                sets.append("status_at = ?")
                vals.append(_resolve_status_at(old_v, v, cur["status_at"], now_iso))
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
        if cur is not None and str(cur["status"] or "").strip().lower() == "deleted":
            did = int(cur["id"])
            con.execute("UPDATE tasks SET task_dir = ? WHERE id = ?", (f"{td} [deleted #{did}]", did))
            cur = None
        if cur is None:
            st_val = status or ("Scheduled" if norm_sched_t == "scheduled" else "Open")
            act_val = actual_date if actual_date is not None else (today if st_val in ("Closed", "Completed") else "")
            eff_title = ensure_unique_title_in_con(
                con, "tasks", (split_task_date_prefix(title or Path(td).name or "Task")[1] or "Task").strip(),
                project_id=pid,
            )
            con.execute(
                """
                INSERT INTO tasks(
                    project_id, workspace_id, parent_task_id, task_dir,
                    item_type, priority, schedule_type, schedule_cadence, schedule_time,
                    app_area, ui_element,
                    title, platform, created_date, description,
                    target_date, actual_date, status, status_at, brag, comments,
                    agent, cline_session_id, llm_provider, llm_model, llm_base_url,
                    updated_by, updated_from, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    eff_title,
                    platform or proj_rec.get("platform", ""),
                    created_date or split_task_date_prefix(title or Path(td).name)[0] or today,
                    redact_secrets(description),
                    target_date or "", act_val,
                    st_val, now_iso,
                    brag if brag is not None else "",
                    redact_secrets(comments or ""),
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
            eff_title = ensure_unique_title_in_con(
                con, "tasks", (split_task_date_prefix(title or cur["title"])[1] or cur["title"]).strip(),
                exclude_id=int(cur["id"]), project_id=pid,
            )
            eff_st = status if status is not None else cur["status"]
            st_at = _resolve_status_at(cur["status"], eff_st, cur["status_at"], now_iso)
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
                    status = ?,
                    status_at = ?,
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
                    eff_title, platform, platform,
                    description, redact_secrets(description),
                    target_date, eff_act, eff_st, st_at, brag,
                    redact_secrets(comments) if comments is not None else None,
                    agent or "", agent or "",
                    (str(cline_session_id).strip() if cline_session_id is not None else None),
                    llm_provider or "", llm_provider or "",
                    llm_model or "", llm_model or "",
                    llm_base_url or "", llm_base_url or "",
                    ub, uf, now_iso, cur["id"],
                ),
            )
        row = con.execute("SELECT * FROM tasks WHERE lower(task_dir) = lower(?)", (td,)).fetchone()
        return _public_task_dict(row)


def _public_task_dict(row: sqlite3.Row | dict[str, Any] | None) -> dict[str, Any]:
    """Convert a tasks row to a JSON-safe dict without dragging raw compressed session bytes into UI lists."""
    if not row:
        return {}
    out = dict(row)
    raw_blob = out.pop("cline_session_blob", None)
    out["has_cline_session_blob"] = bool(raw_blob)
    return out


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


def save_task_cline_session_blob(
    *,
    task_id: int | None = None,
    task_dir: str = "",
    session_id: str = "",
    payload: dict[str, Any],
    db_path: Path | None = None,
) -> bool:
    """Store a Task's full Cline session bundle (zlib-compressed JSON) inside tasks.cline_session_blob."""
    if not isinstance(payload, dict):
        return False
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    sid = str(session_id or payload.get("session_id") or "").strip()
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    blob = zlib.compress(raw_bytes, level=6)
    with _connect(db_path) as con:
        if task_id is not None:
            cur = con.execute(
                "UPDATE tasks SET cline_session_id=?, cline_session_blob=?, updated_by=?, updated_from=?, updated_at=? WHERE id=?",
                (sid, sqlite3.Binary(blob), ub, uf, now_iso, int(task_id)),
            )
            if cur.rowcount > 0:
                return True
        if task_dir:
            td = _norm_path(task_dir)
            cur = con.execute(
                "UPDATE tasks SET cline_session_id=?, cline_session_blob=?, updated_by=?, updated_from=?, updated_at=? WHERE lower(task_dir)=lower(?)",
                (sid, sqlite3.Binary(blob), ub, uf, now_iso, td),
            )
            return cur.rowcount > 0
    return False


def load_task_cline_session_blob(
    *,
    task_id: int | None = None,
    task_dir: str = "",
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    """Read and decompress a Task's stored Cline session bundle from tasks.cline_session_blob."""
    init_db(db_path)
    row = None
    with _connect(db_path) as con:
        if task_id is not None:
            row = con.execute(
                "SELECT cline_session_id, cline_session_blob FROM tasks WHERE id=?",
                (int(task_id),),
            ).fetchone()
        if row is None and task_dir:
            td = _norm_path(task_dir)
            row = con.execute(
                "SELECT cline_session_id, cline_session_blob FROM tasks WHERE lower(task_dir)=lower(?)",
                (td,),
            ).fetchone()
    if row is None or not row["cline_session_blob"]:
        return None
    raw = bytes(row["cline_session_blob"])
    try:
        text = zlib.decompress(raw).decode("utf-8", errors="replace")
    except zlib.error:
        text = raw.decode("utf-8", errors="replace")
    try:
        doc = json.loads(text)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None
    if not doc.get("session_id") and row["cline_session_id"]:
        doc["session_id"] = str(row["cline_session_id"])
    return doc


def clear_task_cline_session_blob(
    *,
    task_id: int | None = None,
    task_dir: str = "",
    db_path: Path | None = None,
) -> bool:
    """Clear a Task's stored Cline session ID and compressed session blob in SQLite."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        if task_id is not None:
            cur = con.execute(
                "UPDATE tasks SET cline_session_id='', cline_session_blob=NULL, updated_by=?, updated_from=?, updated_at=? WHERE id=?",
                (ub, uf, now_iso, int(task_id)),
            )
            if cur.rowcount > 0:
                return True
        if task_dir:
            td = _norm_path(task_dir)
            cur = con.execute(
                "UPDATE tasks SET cline_session_id='', cline_session_blob=NULL, updated_by=?, updated_from=?, updated_at=? WHERE lower(task_dir)=lower(?)",
                (ub, uf, now_iso, td),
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
                fields = dict(fields, actual_date=_dt.date.today().isoformat())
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
            elif k == "verified_at":
                v = to_epoch_ts(fields[k], allow_none=True)
            elif k == "config_override_json":
                v = json.dumps(fields[k]) if isinstance(fields[k], (dict, list)) else str(fields[k] or "{}")
            else:
                raw = str(fields[k] or "").strip()
                if k == "title":
                    raw = split_task_date_prefix(raw)[1] or raw
                v = redact_secrets(raw) if k in (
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
            if k == "status":
                sets.append("status_at = ?")
                vals.append(_resolve_status_at(old_v, v, cur["status_at"], now_iso))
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
    import workspace as hp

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
    include_permanently_deleted: bool = False,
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

    if include_permanently_deleted:
        del_sql = "" if include_deleted else f"WHERE {_ACTIVE_STATUS_SQL} "
    else:
        del_sql = f"WHERE {_NOT_DELETED_SQL} " if include_deleted else f"WHERE {_ACTIVE_STATUS_SQL} "
    with _connect(db_path) as con:
        projs = [dict(r) for r in con.execute(f"SELECT * FROM projects {del_sql}ORDER BY updated_at DESC, title ASC").fetchall()]
        tasks_rows = [_public_task_dict(r) for r in con.execute(f"SELECT * FROM tasks {del_sql}ORDER BY updated_at DESC, title ASC").fetchall()]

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
            "summary": redact_secrets(summary)[:400], "updated_at": now_iso,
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
    "Console Toolbar": ["bin/app.py", "bin/workspace.py", "bin/cline.py"],
    "Active Workspace": ["bin/app.py", "bin/llm.py"],
    "Embedded Cline Terminal": ["bin/cline.py", "bin/app.py"],
    "Project Explorer": ["bin/ui_views.py", "bin/workspace.py"],
    "Project Setup": ["bin/ui_views.py", "bin/workspace.py"],
    "Open / Create Project Form": ["bin/ui_views.py", "bin/workspace.py"],
    "New Task Form": ["bin/ui_views.py", "bin/cline.py", "bin/cline.py"],
    "LLM / Auto-Router / LocalLLM": ["bin/llm.py", "bin/llm.py", "bin/mcp.py", "bin/llm.py"],
    "IT Services (Localhost / SSH / WinRM / RDP)": ["SysAdmin/bin/sysadmin-run.ps1", "SysAdmin/Windows/connect_winrm.ps1", "SysAdmin/Windows/connect_rdp.ps1", "Skills/cross-os-target-admin/SKILL.md"],
    "Errors and Enhancements": ["bin/ui_views.py", "bin/storage.py"],
    "Errors & Enhancements": ["bin/ui_views.py", "bin/storage.py"],
    "Enhancements Tab": ["bin/ui_views.py", "bin/storage.py"],
    "Installer / Build / Startup / Exit": ["bin/storage.py", "bin/app.py", "Scripts/build_exe.ps1", "Scripts/build_full_bundle.ps1"],
    "Other": ["bin/app.py", "bin/workspace.py"],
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
    include_permanently_deleted: bool = False,
    db_path: Path | None = None,
) -> list[dict]:
    """List recorded error reports and enhancement requests ordered by Priority then newest first."""
    init_db(db_path)
    where: list[str] = []
    if include_permanently_deleted:
        if not include_deleted:
            where.append(_ACTIVE_STATUS_SQL)
    else:
        where.append(_NOT_DELETED_SQL if include_deleted else _ACTIVE_STATUS_SQL)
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
    """Soft-remove (hide) a Project, Workspace, Task, or Enhancement by setting status='Removed' (+ status_at)."""
    init_db(db_path)
    kind = str(entity_type or "").strip().lower()
    eid = int(entity_id)
    ub, uf, now_val = get_audit_context()
    affected = 0
    nd = f"AND {_NOT_DELETED_SQL}"
    with _connect(db_path) as con:
        if kind == "project":
            affected += con.execute(
                f"UPDATE projects SET status = 'Removed', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {nd}",
                (now_val, ub, uf, now_val, eid),
            ).rowcount
            affected += con.execute(
                f"UPDATE workspaces SET status = 'Removed', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ? AND {_ACTIVE_STATUS_SQL}",
                (now_val, ub, uf, now_val, eid),
            ).rowcount
            affected += con.execute(
                f"UPDATE tasks SET status = 'Removed', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ? AND {_ACTIVE_STATUS_SQL}",
                (now_val, ub, uf, now_val, eid),
            ).rowcount
        elif kind in ("workspace", "connection", "service", "folder"):
            affected += con.execute(
                f"UPDATE workspaces SET status = 'Removed', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE (id = ? OR parent_workspace_id = ?) {nd}",
                (now_val, ub, uf, now_val, eid, eid),
            ).rowcount
        elif kind == "task":
            affected += con.execute(
                f"UPDATE tasks SET status = 'Removed', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {nd}",
                (now_val, ub, uf, now_val, eid),
            ).rowcount
        elif kind in ("enhancement", "error", "error_report", "enhancement_request"):
            affected += con.execute(
                f"UPDATE enhancements SET status = 'Removed', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {nd}",
                (now_val, ub, uf, now_val, eid),
            ).rowcount
        else:
            raise ValueError(f"Unsupported entity_type for soft_delete_entity: {entity_type!r}")
    return {"ok": affected > 0, "entity_type": kind, "entity_id": eid, "affected": affected, "status": "Removed", "status_at": now_val}


def restore_deleted_entity(entity_type: str, entity_id: int, db_path: Path | None = None) -> dict:
    """Recover a previously removed (status='Removed') entity — never restores status='Deleted'."""
    init_db(db_path)
    kind = str(entity_type or "").strip().lower()
    eid = int(entity_id)
    ub, uf, now_val = get_audit_context()
    affected = 0
    rem = "AND LOWER(COALESCE(status, '')) = 'removed'"
    with _connect(db_path) as con:
        if kind == "project":
            affected += con.execute(f"UPDATE projects SET status = 'In Progress', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {rem}", (now_val, ub, uf, now_val, eid)).rowcount
            affected += con.execute(f"UPDATE workspaces SET status = 'Active', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ? {rem}", (now_val, ub, uf, now_val, eid)).rowcount
            affected += con.execute(f"UPDATE tasks SET status = 'Not Started', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ? {rem}", (now_val, ub, uf, now_val, eid)).rowcount
        elif kind in ("workspace", "connection", "service", "folder"):
            wrow = con.execute("SELECT project_id, parent_workspace_id FROM workspaces WHERE id = ?", (eid,)).fetchone()
            affected += con.execute(f"UPDATE workspaces SET status = 'Active', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE (id = ? OR parent_workspace_id = ?) {rem}", (now_val, ub, uf, now_val, eid, eid)).rowcount
            if wrow and wrow["parent_workspace_id"] is not None:
                con.execute(f"UPDATE workspaces SET status = 'Active', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {rem}", (now_val, ub, uf, now_val, int(wrow["parent_workspace_id"])))
            if wrow and wrow["project_id"] is not None:
                con.execute(f"UPDATE projects SET status = 'In Progress', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {rem}", (now_val, ub, uf, now_val, int(wrow["project_id"])))
        elif kind == "task":
            trow = con.execute("SELECT project_id FROM tasks WHERE id = ?", (eid,)).fetchone()
            affected += con.execute(f"UPDATE tasks SET status = 'Not Started', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {rem}", (now_val, ub, uf, now_val, eid)).rowcount
            if trow and trow["project_id"] is not None:
                con.execute(f"UPDATE projects SET status = 'In Progress', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {rem}", (now_val, ub, uf, now_val, int(trow["project_id"])))
        elif kind in ("enhancement", "error", "error_report", "enhancement_request"):
            affected += con.execute(f"UPDATE enhancements SET status = 'Open', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? {rem}", (now_val, ub, uf, now_val, eid)).rowcount
        else:
            raise ValueError(f"Unsupported entity_type for restore_deleted_entity: {entity_type!r}")
    return {"ok": affected > 0, "entity_type": kind, "entity_id": eid, "affected": affected}


def hard_delete_entity(entity_type: str, entity_id: int, db_path: Path | None = None) -> dict:
    """Mark a Project, Workspace, Service/Folder, Task, or Error/Enhancement (and children) status='Deleted' (+ status_at)."""
    init_db(db_path)
    kind = str(entity_type or "").strip().lower()
    eid = int(entity_id)
    ub, uf, now_val = get_audit_context()
    affected = 0
    with _connect(db_path) as con:
        con.execute("PRAGMA foreign_keys = ON;")
        if kind == "project":
            affected += con.execute("UPDATE projects SET status = 'Deleted', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (now_val, ub, uf, now_val, eid)).rowcount
            affected += con.execute("UPDATE workspaces SET status = 'Deleted', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ?", (now_val, ub, uf, now_val, eid)).rowcount
            affected += con.execute("UPDATE tasks SET status = 'Deleted', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ?", (now_val, ub, uf, now_val, eid)).rowcount
            affected += con.execute("UPDATE enhancements SET status = 'Deleted', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE project_id = ?", (now_val, ub, uf, now_val, eid)).rowcount
        elif kind in ("workspace", "connection", "service", "folder"):
            affected += con.execute("UPDATE workspaces SET status = 'Deleted', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? OR parent_workspace_id = ?", (now_val, ub, uf, now_val, eid, eid)).rowcount
        elif kind == "task":
            affected += con.execute("UPDATE tasks SET status = 'Deleted', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ? OR parent_task_id = ?", (now_val, ub, uf, now_val, eid, eid)).rowcount
        elif kind in ("enhancement", "error", "error_report", "enhancement_request"):
            affected += con.execute("UPDATE enhancements SET status = 'Deleted', status_at = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?", (now_val, ub, uf, now_val, eid)).rowcount
        else:
            raise ValueError(f"Unsupported entity_type for hard_delete_entity: {entity_type!r}")
    return {"ok": affected > 0, "entity_type": kind, "entity_id": eid, "affected": affected, "status": "Deleted", "status_at": now_val}


def list_deleted_entities(db_path: Path | None = None) -> list[dict]:
    """Return all currently removed (recoverable status='Removed') entities — never status='Deleted' records."""
    init_db(db_path)
    out: list[dict] = []
    with _connect(db_path) as con:
        for r in con.execute("SELECT id, title, platform, folder_path, status_at FROM projects WHERE LOWER(COALESCE(status, '')) = 'removed' ORDER BY status_at DESC, id DESC").fetchall():
            out.append({"entity_type": "project", "id": int(r["id"]), "label": f"Project: {r['title']} [{r['platform']}]", "detail": str(r["folder_path"] or ""), "status_at": float(r["status_at"] or 0.0)})
        for r in con.execute("SELECT id, target_type, title, host, os_type, status_at FROM workspaces WHERE LOWER(COALESCE(status, '')) = 'removed' ORDER BY status_at DESC, id DESC").fetchall():
            out.append({"entity_type": "workspace", "id": int(r["id"]), "label": f"{str(r['target_type'] or 'workspace').title()}: {r['title']}", "detail": f"{r['host'] or ''} ({r['os_type'] or ''})".strip(), "status_at": float(r["status_at"] or 0.0)})
        for r in con.execute("SELECT id, title, platform, status_at FROM tasks WHERE LOWER(COALESCE(status, '')) = 'removed' ORDER BY status_at DESC, id DESC").fetchall():
            out.append({"entity_type": "task", "id": int(r["id"]), "label": f"Task: {r['title']}", "detail": str(r["platform"] or ""), "status_at": float(r["status_at"] or 0.0)})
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
    desc = redact_secrets((description or "").strip())
    nts = redact_secrets((notes or "").strip())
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
            wr = con.execute("SELECT title, host FROM workspaces WHERE id = ?", (eff_wid,)).fetchone()
            if wr:
                wname = str(wr["title"] or wr["host"] or "")
        if eff_tid is not None and not ttitle:
            tr = con.execute("SELECT title, project_id, workspace_id FROM tasks WHERE id = ?", (eff_tid,)).fetchone()
            if tr:
                ttitle = str(tr["title"] or "")
                if eff_pid is None and tr["project_id"] is not None:
                    eff_pid = int(tr["project_id"])
                if eff_wid is None and tr["workspace_id"] is not None:
                    eff_wid = int(tr["workspace_id"])
        if item_id is None:
            closed_ts = now_iso if st == "Closed" else None
            cur = con.execute(
                """
                INSERT INTO enhancements(
                    request_type, title, description, app_area, ui_element,
                    priority, status, status_at, created_at, closed_at,
                    project_id, workspace_id, task_id,
                    project_name, workspace_name, task_title,
                    project_folder, notes, updated_by, updated_from, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rtype, clean_title, desc, area, elem, prio, st, now_iso, now_iso, closed_ts,
                    eff_pid, eff_wid, eff_tid, pname, wname, ttitle,
                    pdir, nts, ub, uf, now_iso,
                ),
            )
            new_id = int(cur.lastrowid)
        else:
            cur_row = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
            if not cur_row:
                raise ValueError(f"Enhancement item #{item_id} not found.")
            prev_closed = to_epoch_ts(cur_row["closed_at"], allow_none=True)
            closed_ts = (prev_closed or now_iso) if st == "Closed" else None
            st_at = _resolve_status_at(cur_row["status"], st, cur_row["status_at"], now_iso)
            con.execute(
                """
                UPDATE enhancements
                SET request_type = ?, title = ?, description = ?, app_area = ?, ui_element = ?,
                    priority = ?, status = ?, status_at = ?, closed_at = ?,
                    project_id = ?, workspace_id = ?, task_id = ?,
                    project_name = ?, workspace_name = ?, task_title = ?,
                    project_folder = ?, notes = ?,
                    updated_by = ?, updated_from = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    rtype, clean_title, desc, area, elem, prio, st, st_at, closed_ts,
                    eff_pid, eff_wid, eff_tid, pname, wname, ttitle,
                    pdir, nts, ub, uf, now_iso, int(item_id),
                ),
            )
            new_id = int(item_id)
        row = con.execute("SELECT * FROM enhancements WHERE id = ?", (new_id,)).fetchone()
        return dict(row) if row else {}


def close_enhancement(item_id: int, notes: str | None = None, db_path: Path | None = None) -> dict:
    """Mark an item Closed and automatically stamp closed_at & status_at."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        cur = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
        if not cur:
            return {}
        closed_ts = to_epoch_ts(cur["closed_at"], allow_none=True) or now_iso
        st_at = _resolve_status_at(cur["status"], "Closed", cur["status_at"], now_iso)
        new_notes = redact_secrets(notes.strip()) if notes is not None else str(cur["notes"] or "")
        con.execute(
            "UPDATE enhancements SET status = 'Closed', status_at = ?, closed_at = ?, notes = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (st_at, closed_ts, new_notes, ub, uf, now_iso, int(item_id)),
        )
        row = con.execute("SELECT * FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
        return dict(row) if row else {}


def reopen_enhancement(item_id: int, db_path: Path | None = None) -> dict:
    """Reopen a Closed item, clear closed_at (NULL), and update status_at."""
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    with _connect(db_path) as con:
        cur = con.execute("SELECT status, status_at FROM enhancements WHERE id = ?", (int(item_id),)).fetchone()
        st_at = _resolve_status_at(cur["status"] if cur else "", "Open", cur["status_at"] if cur else None, now_iso)
        con.execute(
            "UPDATE enhancements SET status = 'Open', status_at = ?, closed_at = NULL, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (st_at, ub, uf, now_iso, int(item_id)),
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
        rec["suggested_files"] = list(_AREA_SOURCE_HINTS.get(str(it.get("app_area") or ""), ["bin/app.py"]))
        enriched.append(rec)

    payload = {
        "exported_at": now_iso,
        "item_count": len(enriched),
        "regression_packs": [
            "tests/test_dev_hub.py",
            "tests/hub_regression_runner.py",
            "tests/hub_regression_llm_matrix.py",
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
        "   - `tests/test_dev_hub.py` (core unit/integration/UI test suite)",
        "   - `tests/hub_regression_runner.py` (silent regression test pack)",
        "4. Run `Software\\Thonny\\python.exe -u tests\\test_dev_hub.py --offline-only` to **100% PASS (0 failed)**.",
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
                f"{it['app_area']} | {it['ui_element']} | {it['title']} | {format_ts(it.get('created_at'), short=True)} |"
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
                f"- **Status:** `{it['status']}` | **Created:** `{format_ts(it.get('created_at'))}`",
                f"- **Parent Context:** {ctx_line}",
                f"- **Application Area:** `{it['app_area']}` -> **UI Element:** `{it['ui_element']}`",
                f"- **Suggested Files:** {files_s}",
                "- **Details / Steps / Expected Result:**",
                f"  {it.get('description') or '(no additional details provided)'}",
                f"- **Required Regression Test Update:** Add/update test case verifying item `#{it['id']}` in `tests/test_dev_hub.py` and `tests/hub_regression_runner.py`.",
                "",
            ])

    md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    prompt = (
        f"Please read `{md_path}` (and `{json_path}`), fix/implement all {len(enriched)} outstanding item(s) in priority order, "
        "update the regression test packs (`tests/test_dev_hub.py` and `tests/hub_regression_runner.py`) to cover every item, "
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
    desc = redact_secrets(str(item.get("description") or "").strip())
    check_test = redact_secrets(str(item.get("check_test") or item.get("how_to_check_test") or item.get("comments") or item.get("notes") or "").strip())
    check_mode = "explicit" if check_test else "implicit"
    parent_label = str(item.get("parent_label") or item.get("parent_kind") or "Project").strip()
    project_name = str(item.get("project_name") or "").strip()
    project_folder = str(item.get("project_folder") or "").strip()
    project_type = str(item.get("project_type") or "").strip()
    workspace_name = str(item.get("workspace_name") or "").strip()
    folders = [str(f).strip() for f in (item.get("folders") or []) if str(f).strip()]
    fields = {str(k): redact_secrets(str(v or "").strip()) for k, v in (item.get("fields") or {}).items() if str(v or "").strip()}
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


# ===========================================================================
# Workspaces / Targets Registry (absorbed from hub_db_targets.py)
# ===========================================================================

import datetime as _dt
import json
import re as _re
import sqlite3
from pathlib import Path
from typing import Any


SCHEDULE_FILTERS = (
    "All",
    "Overdue",
    "Due Today",
    "Due This Week",
    "Due This Month",
    "Upcoming",
    "Not Started",
    "No Target Date",
    "Slippage Warnings",
)

_ENTITY_TYPES = frozenset({
    "project", "projects",
    "task", "tasks",
    "task_action", "task_actions",
    "test", "tests", "test_case", "test_cases",
    "test_action", "test_actions",
})


def _safe_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, type(default)):
        return raw
    if not raw or not isinstance(raw, str):
        return default
    try:
        v = json.loads(raw)
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


def _row_to_target(row: sqlite3.Row | dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    d = dict(row)
    title_val = str(d.get("title") or d.get("name") or "")
    d["title"] = title_val
    d["name"] = title_val
    d["target_id"] = int(d["id"])
    d["parent_target_id"] = d.get("parent_workspace_id")
    d["active"] = int(d.get("enabled") if d.get("enabled") is not None else 1)
    return d


def _normalize_entity_key(entity_type: str) -> str:
    k = (entity_type or "").strip().lower()
    if k not in _ENTITY_TYPES:
        raise ValueError(f"Unsupported entity_type: {entity_type!r}")
    if k in ("project", "projects"):
        return "project"
    if k in ("task", "tasks"):
        return "task"
    if k in ("task_action", "task_actions"):
        return "task_action"
    if k in ("test", "tests", "test_case", "test_cases"):
        return "test"
    return "test_action"


def _load_extra_entity_targets(con: sqlite3.Connection) -> dict[str, list[int]]:
    row = con.execute("SELECT value FROM settings WHERE key = 'entity_targets_extra_json'").fetchone()
    raw = _safe_json(row["value"] if row else "{}", {})
    out: dict[str, list[int]] = {}
    for k, v in raw.items():
        if isinstance(v, list):
            out[str(k)] = [int(x) for x in v if str(x).lstrip("-").isdigit()]
    return out


def _save_extra_entity_targets(
    con: sqlite3.Connection,
    mapping: dict[str, list[int]],
    audit: tuple[str, str, str],
) -> None:
    ub, uf, now_iso = audit
    clean = {k: v for k, v in mapping.items() if v}
    con.execute(
        "INSERT INTO settings(key, value, updated_by, updated_from, updated_at) VALUES('entity_targets_extra_json', ?, ?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by, "
        "updated_from = excluded.updated_from, updated_at = excluded.updated_at",
        (json.dumps(clean), ub, uf, now_iso),
    )


def upsert_target_on_con(
    con: sqlite3.Connection,
    *,
    target_type: str,
    name: str = "",
    title: str = "",
    short_name: str = "",
    host: str = "",
    port: int | None = None,
    protocol: str = "",
    service_app: str = "",
    os_type: str = "",
    uri_or_path: str = "",
    parent_target_id: int | None = None,
    project_id: int | None = None,
    metadata: dict | str | None = None,
    active: bool = True,
    canonical_key: str = "",
    audit: tuple[str, str, str],
) -> dict[str, Any]:
    """Create or update a canonical Workspace row inside an open SQLite connection (zero duplicates)."""

    ub, uf, now_iso = audit
    tt = (target_type or "computer").strip().lower()
    if tt not in TARGET_TYPES:
        tt = "computer"
    clean_name = (title or name or host or uri_or_path or "Workspace").strip()
    clean_host = (host or "").strip()
    clean_port = int(port) if port not in (None, "", 0) else None
    clean_proto = (protocol or ("local" if tt == "computer" else "")).strip().lower()
    clean_sa = (service_app or "").strip()
    clean_os = (os_type or "").strip()
    clean_uri = (uri_or_path or "").strip()
    par_id = int(parent_target_id) if parent_target_id not in (None, "") else None

    ckey = (canonical_key or "").strip() or build_canonical_target_key(
        tt,
        name=clean_name,
        host=clean_host,
        port=clean_port,
        protocol=clean_proto,
        uri_or_path=clean_uri,
        parent_target_id=par_id,
        service_app=clean_sa,
        project_id=project_id,
    )

    in_meta = _safe_json(metadata, {}) if isinstance(metadata, str) else (dict(metadata) if isinstance(metadata, dict) else {})
    in_meta = {k: redact_secrets(v) if isinstance(v, str) else v for k, v in in_meta.items()}

    existing = con.execute("SELECT * FROM workspaces WHERE canonical_key = ?", (ckey,)).fetchone()
    if existing is not None and str(existing["status"] or "").strip().lower() == "deleted":
        did = int(existing["id"])
        con.execute("UPDATE workspaces SET canonical_key = ? WHERE id = ?", (f"{ckey}:deleted:{did}", did))
        existing = None
    if existing is None:
        sn = ensure_unique_short_name(con, short_name or clean_name)
        eff_title = ensure_unique_title_in_con(con, "workspaces", clean_name)
        meta_s = redact_secrets(json.dumps(in_meta))
        cur = con.execute(
            """
            INSERT INTO workspaces(
                project_id, parent_workspace_id, target_type, canonical_key, short_name,
                title, host, port, protocol, service_app, os_type, uri_or_path,
                metadata_json, enabled, is_default, status, status_at, updated_by, updated_from, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'Active', ?, ?, ?, ?)
            """,
            (
                project_id, par_id, tt, ckey, sn, eff_title, clean_host, clean_port,
                clean_proto, clean_sa, clean_os, clean_uri, meta_s,
                1 if active else 0, now_iso, ub, uf, now_iso,
            ),
        )
        row = con.execute("SELECT * FROM workspaces WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _row_to_target(row)

    eid = int(existing["id"])
    old_meta = _safe_json(existing["metadata_json"], {})
    merged_meta = dict(old_meta)
    for k, v in in_meta.items():
        if k != "project_links":
            merged_meta[k] = v
    eff_sn = str(existing["short_name"] or "").strip()
    if (short_name or "").strip():
        desired = normalize_short_name(short_name)
        if desired.lower() != eff_sn.lower():
            eff_sn = ensure_unique_short_name(con, desired, exclude_id=eid)
    elif not eff_sn:
        eff_sn = ensure_unique_short_name(con, clean_name, exclude_id=eid)
    eff_title = ensure_unique_title_in_con(con, "workspaces", clean_name, exclude_id=eid)

    con.execute(
        """
        UPDATE workspaces SET
            project_id = COALESCE(?, project_id),
            parent_workspace_id = COALESCE(?, parent_workspace_id),
            target_type = ?,
            short_name = ?,
            title = ?,
            host = CASE WHEN ? != '' THEN ? ELSE host END,
            port = COALESCE(?, port),
            protocol = CASE WHEN ? != '' THEN ? ELSE protocol END,
            service_app = CASE WHEN ? != '' THEN ? ELSE service_app END,
            os_type = CASE WHEN ? != '' THEN ? ELSE os_type END,
            uri_or_path = CASE WHEN ? != '' THEN ? ELSE uri_or_path END,
            metadata_json = ?,
            enabled = ?,
            updated_by = ?, updated_from = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            project_id, par_id, tt, eff_sn, eff_title,
            clean_host, clean_host, clean_port,
            clean_proto, clean_proto, clean_sa, clean_sa,
            clean_os, clean_os, clean_uri, clean_uri,
            redact_secrets(json.dumps(merged_meta)),
            1 if active else 0, ub, uf, now_iso, eid,
        ),
    )
    row = con.execute("SELECT * FROM workspaces WHERE id = ?", (eid,)).fetchone()
    return _row_to_target(row)


def upsert_target(
    target_type: str,
    name: str = "",
    *,
    title: str = "",
    short_name: str = "",
    host: str = "",
    port: int | None = None,
    protocol: str = "",
    service_app: str = "",
    os_type: str = "",
    uri_or_path: str = "",
    parent_target_id: int | None = None,
    project_id: int | None = None,
    metadata: dict | str | None = None,
    active: bool = True,
    canonical_key: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create or update a canonical Workspace/Target (zero duplicates via deterministic canonical_key)."""

    init_db(db_path)
    with _connect(db_path) as con:
        return upsert_target_on_con(
            con,
            target_type=target_type,
            name=name,
            title=title,
            short_name=short_name,
            host=host,
            port=port,
            protocol=protocol,
            service_app=service_app,
            os_type=os_type,
            uri_or_path=uri_or_path,
            parent_target_id=parent_target_id,
            project_id=project_id,
            metadata=metadata,
            active=active,
            canonical_key=canonical_key,
            audit=get_audit_context(),
        )


def upsert_child_service(
    parent_target_id: int | None,
    name: str,
    *,
    short_name: str = "",
    target_type: str = "service",
    protocol: str = "https",
    port: int | None = None,
    service_app: str = "",
    uri_or_path: str = "",
    host: str = "",
    project_id: int | None = None,
    metadata: dict | str | None = None,
    active: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create or update a child Service/URL/Database/Connection attached to a parent Workspace Computer (or standalone)."""
    clean_tt = (target_type or "service").strip().lower()
    if clean_tt not in ("service", "url", "database", "connection"):
        clean_tt = "service"
    eff_host = (host or "").strip()
    eff_os = ""
    if parent_target_id is not None:
        par = get_target_by_id(int(parent_target_id), db_path=db_path)
        if not par:
            raise ValueError(f"Parent Target #{parent_target_id} does not exist.")
        eff_host = eff_host or str(par.get("host") or par.get("name") or "")
        eff_os = str(par.get("os_type") or "")
    return upsert_target(
        clean_tt,
        name,
        short_name=short_name,
        host=eff_host,
        port=port,
        protocol=protocol,
        service_app=service_app,
        os_type=eff_os,
        uri_or_path=uri_or_path,
        parent_target_id=parent_target_id,
        project_id=project_id,
        metadata=metadata,
        active=active,
        db_path=db_path,
    )


def upsert_child_folder(
    parent_target_id: int | None,
    uri_or_path: str,
    *,
    name: str = "",
    short_name: str = "",
    project_id: int | None = None,
    metadata: dict | str | None = None,
    active: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create or update a Folder attached to a parent Workspace Computer or directly to a Project/Task."""
    clean_path = (uri_or_path or "").strip()
    if not clean_path:
        raise ValueError("Folder path is required.")
    clean_name = (name or "").strip() or Path(clean_path).name or clean_path
    eff_host = ""
    eff_os = ""
    if parent_target_id is not None:
        par = get_target_by_id(int(parent_target_id), db_path=db_path)
        if not par:
            raise ValueError(f"Parent Target #{parent_target_id} does not exist.")
        eff_host = str(par.get("host") or par.get("name") or "")
        eff_os = str(par.get("os_type") or "")
    return upsert_target(
        "folder",
        clean_name,
        short_name=short_name,
        host=eff_host,
        protocol="local" if not eff_host else "",
        os_type=eff_os,
        uri_or_path=clean_path,
        parent_target_id=parent_target_id,
        project_id=project_id,
        metadata=metadata,
        active=active,
        db_path=db_path,
    )


def delete_target(target_id: int, *, force_detach: bool = False, db_path: Path | None = None) -> bool:
    """Delete a canonical Workspace (and child Services/Folders). Detaches links cleanly when force_detach=True."""

    init_db(db_path)
    tid = int(target_id)
    with _connect(db_path) as con:
        child_ids = [
            int(r["id"])
            for r in con.execute("SELECT id FROM workspaces WHERE parent_workspace_id = ?", (tid,)).fetchall()
        ]
        all_ids = set(child_ids + [tid])
        if force_detach:
            for xid in all_ids:
                con.execute("UPDATE tasks SET workspace_id = NULL WHERE workspace_id = ?", (xid,))
            extra = _load_extra_entity_targets(con)
            changed = False
            for k in list(extra.keys()):
                nv = [x for x in extra[k] if x not in all_ids]
                if len(nv) != len(extra[k]):
                    extra[k] = nv
                    changed = True
            if changed:
                _save_extra_entity_targets(con, extra, get_audit_context())
        cur = con.execute("DELETE FROM workspaces WHERE id = ?", (tid,))
        return cur.rowcount > 0


def list_target_hierarchy(*, active_only: bool = False, db_path: Path | None = None) -> dict[str, Any]:
    """Return normalized hierarchy: computers (with nested services & folders) + standalone services & folders."""
    rows = list_targets(active_only=active_only, db_path=db_path)
    by_id: dict[int, dict[str, Any]] = {int(r["id"]): dict(r) for r in rows}
    computers: list[dict[str, Any]] = []
    standalone_services: list[dict[str, Any]] = []
    standalone_folders: list[dict[str, Any]] = []

    for r in by_id.values():
        r["services"] = []
        r["folders"] = []

    for r in rows:
        item = by_id[int(r["id"])]
        pid = item.get("parent_workspace_id")
        tt = str(item.get("target_type") or "computer").lower()
        if pid is not None and int(pid) in by_id:
            parent = by_id[int(pid)]
            if tt == "folder":
                parent["folders"].append(item)
            else:
                parent["services"].append(item)
        elif tt == "computer":
            computers.append(item)
        elif tt == "folder":
            standalone_folders.append(item)
        else:
            standalone_services.append(item)

    key_fn = lambda x: (str(x.get("short_name") or x.get("name") or "").lower(), int(x["id"]))
    computers.sort(key=key_fn)
    for c in computers:
        c["services"].sort(key=key_fn)
        c["folders"].sort(key=key_fn)
    standalone_services.sort(key=key_fn)
    standalone_folders.sort(key=key_fn)
    return {
        "computers": computers,
        "standalone_services": standalone_services,
        "standalone_folders": standalone_folders,
        "all": list(rows),
    }


def format_target_short_summary(t: dict[str, Any]) -> str:
    """Return concise single-line summary for a Workspace/Service/Folder (zero secrets)."""
    tt = str(t.get("target_type") or "computer").title()
    name = str(t.get("name") or "").strip()
    parts = [f"{tt}: {name}"]
    if t.get("service_app"):
        parts.append(str(t["service_app"]))
    if t.get("protocol"):
        parts.append(str(t["protocol"]).upper())
    host = str(t.get("host") or "").strip()
    port = t.get("port")
    if host:
        parts.append(f"{host}:{port}" if port not in (None, "", 0) else host)
    elif port not in (None, "", 0):
        parts.append(f"port {port}")
    uri = str(t.get("uri_or_path") or "").strip()
    if uri and uri.lower() != host.lower():
        parts.append(uri)
    return " | ".join(parts)


def format_target_lookup_options(
    targets: list[dict[str, Any]],
    *,
    target_types: tuple[str, ...] | None = None,
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Return dropdown labels (`@short_name — Summary`) and {label: target_dict} for UI lookups."""
    labels: list[str] = []
    mapping: dict[str, dict[str, Any]] = {}
    rank_map = {"computer": 0, "service": 1, "url": 2, "database": 3, "connection": 4, "folder": 5}
    filtered = [
        t for t in (targets or [])
        if not target_types or str(t.get("target_type") or "").lower() in target_types
    ]
    filtered.sort(key=lambda t: (
        rank_map.get(str(t.get("target_type") or "").lower(), 9),
        str(t.get("short_name") or t.get("name") or "").lower(),
    ))
    for t in filtered:
        sn = str(t.get("short_name") or "").strip()
        prefix = f"@{sn} — " if sn else ""
        lbl = f"{prefix}{format_target_short_summary(t)}"
        if lbl in mapping:
            lbl = f"{lbl} (#{t.get('id', '')})"
        labels.append(lbl)
        mapping[lbl] = t
    return labels, mapping


def expand_shorthand_references(text: str, targets: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Find @short_name tokens in text and return resolved workspace records & summary block (zero secrets)."""
    src = str(text or "")
    by_sn: dict[str, dict[str, Any]] = {}
    for t in (targets or []):
        sn = str(t.get("short_name") or "").strip().lower()
        if sn:
            by_sn[sn] = t
    found_tokens = _re.findall(r"(?<![A-Za-z0-9._-])@([A-Za-z0-9][A-Za-z0-9._-]{0,31})", src)
    seen: set[str] = set()
    resolved: list[dict[str, Any]] = []
    for tok in found_tokens:
        low = tok.lower()
        if low in seen or low not in by_sn:
            continue
        seen.add(low)
        t = by_sn[low]
        resolved.append({
            "id": t.get("id") or t.get("target_id"),
            "short_name": str(t.get("short_name") or tok),
            "target_type": str(t.get("target_type") or ""),
            "name": str(t.get("name") or ""),
            "host": str(t.get("host") or ""),
            "port": t.get("port"),
            "protocol": str(t.get("protocol") or ""),
            "service_app": str(t.get("service_app") or ""),
            "uri_or_path": str(t.get("uri_or_path") or ""),
            "summary": format_target_short_summary(t),
        })
    block = ""
    if resolved:
        block = "Resolved @Shorthand Target References:\n" + "\n".join(
            f"- @{r['short_name']} => {r['summary']}" for r in resolved
        )
    return {"resolved": resolved, "context_block": block}


def get_target_by_id(target_id: int, db_path: Path | None = None) -> dict[str, Any] | None:

    init_db(db_path)
    with _connect(db_path) as con:
        row = con.execute("SELECT * FROM workspaces WHERE id = ?", (int(target_id),)).fetchone()
        return _row_to_target(row) if row else None


def list_targets(
    *,
    parent_target_id: int | None = None,
    roots_only: bool = False,
    target_type: str = "",
    active_only: bool = False,
    project_id: int | None = None,
    include_deleted: bool = False,
    include_permanently_deleted: bool = False,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:

    init_db(db_path)
    where, params = [], []
    if include_permanently_deleted:
        if not include_deleted:
            where.append(_ACTIVE_STATUS_SQL)
    else:
        where.append(_NOT_DELETED_SQL if include_deleted else _ACTIVE_STATUS_SQL)
    if roots_only:
        where.append("parent_workspace_id IS NULL")
    elif parent_target_id is not None:
        where.append("parent_workspace_id = ?")
        params.append(int(parent_target_id))
    if target_type and target_type != "All":
        where.append("target_type = ?")
        params.append(target_type.strip().lower())
    if active_only:
        where.append("enabled = 1")
    if project_id is not None:
        where.append("project_id = ?")
        params.append(int(project_id))
    w_sql = (" WHERE " + " AND ".join(where)) if where else ""
    with _connect(db_path) as con:
        rows = con.execute(
            f"SELECT * FROM workspaces{w_sql} ORDER BY target_type ASC, lower(title) ASC, id ASC",
            params,
        ).fetchall()
        return [_row_to_target(r) for r in rows]


def _project_ancestor_chain(con: sqlite3.Connection, project_id: int) -> list[tuple[int, int]]:
    chain: list[tuple[int, int]] = []
    seen: set[int] = set()
    cur_pid: int | None = int(project_id)
    depth = 0
    while cur_pid is not None and cur_pid not in seen:
        seen.add(cur_pid)
        chain.append((cur_pid, depth))
        row = con.execute("SELECT parent_project_id FROM projects WHERE id = ?", (cur_pid,)).fetchone()
        cur_pid = int(row["parent_project_id"]) if (row and row["parent_project_id"] is not None) else None
        depth += 1
    return chain


def _ws_project_link_info(ws_row: dict[str, Any], project_id: int) -> dict[str, Any] | None:
    meta = _safe_json(ws_row.get("metadata_json"), {})
    links = meta.get("project_links") if isinstance(meta.get("project_links"), dict) else {}
    pkey = str(int(project_id))
    if pkey in links and isinstance(links[pkey], dict):
        lk = links[pkey]
        return {
            "role": str(lk.get("role") or "primary"),
            "is_default": int(lk.get("is_default") or 0),
            "enabled": int(lk.get("enabled") if lk.get("enabled") is not None else ws_row.get("enabled", 1)),
            "notes": str(lk.get("notes") or ""),
        }
    if ws_row.get("project_id") is not None and int(ws_row["project_id"]) == int(project_id):
        return {
            "role": "primary",
            "is_default": int(ws_row.get("is_default") or 0),
            "enabled": int(ws_row.get("enabled") if ws_row.get("enabled") is not None else 1),
            "notes": "",
        }
    return None


def _compute_project_targets_on_con(
    con: sqlite3.Connection,
    project_id: int,
    *,
    include_ancestors: bool = True,
    include_children: bool = True,
    enabled_only: bool = False,
) -> list[dict[str, Any]]:
    pid = int(project_id)
    all_ws = [
        _row_to_target(r)
        for r in con.execute(
            "SELECT * FROM workspaces WHERE LOWER(COALESCE(status, '')) != 'deleted' ORDER BY target_type ASC, lower(title) ASC, id ASC"
        ).fetchall()
    ]
    by_id = {int(w["id"]): w for w in all_ws}
    children_by_parent: dict[int, list[int]] = {}
    for w in all_ws:
        par = w.get("parent_workspace_id")
        if par is not None:
            children_by_parent.setdefault(int(par), []).append(int(w["id"]))

    chain = _project_ancestor_chain(con, pid) if include_ancestors else [(pid, 0)]
    found: dict[int, dict[str, Any]] = {}

    for anc_pid, p_depth in chain:
        for w in all_ws:
            lk = _ws_project_link_info(w, anc_pid)
            if lk is None:
                continue
            wid = int(w["id"])
            entry = dict(w)
            entry.update({
                "project_id": pid,
                "source_project_id": anc_pid,
                "target_id": wid,
                "role": lk["role"],
                "is_default": lk["is_default"],
                "enabled": lk["enabled"],
                "notes": lk["notes"],
                "hierarchy_depth": p_depth,
            })
            if wid not in found or p_depth < int(found[wid]["hierarchy_depth"]):
                found[wid] = entry

    if include_children and found:
        queue = [(wid, int(rec["hierarchy_depth"]), rec) for wid, rec in list(found.items())]
        while queue:
            cur_wid, cur_depth, parent_rec = queue.pop(0)
            for cid in children_by_parent.get(cur_wid, []):
                if cid in found:
                    continue
                cw = by_id.get(cid)
                if not cw:
                    continue
                c_entry = dict(cw)
                c_en = int(cw.get("enabled") if cw.get("enabled") is not None else 1)
                c_entry.update({
                    "project_id": pid,
                    "source_project_id": parent_rec.get("source_project_id", pid),
                    "target_id": cid,
                    "role": "folder" if cw.get("target_type") == "folder" else "secondary",
                    "is_default": int(cw.get("is_default") or 0),
                    "enabled": 1 if (c_en and int(parent_rec.get("enabled", 1))) else 0,
                    "notes": "",
                    "hierarchy_depth": cur_depth + 1,
                })
                found[cid] = c_entry
                queue.append((cid, cur_depth + 1, c_entry))

    out = list(found.values())
    if enabled_only:
        out = [x for x in out if int(x.get("enabled", 1)) == 1]
    out.sort(key=lambda x: (
        int(x.get("hierarchy_depth") or 0),
        -int(x.get("is_default") or 0),
        str(x.get("target_type") or "").lower(),
        str(x.get("name") or "").lower(),
        int(x["id"]),
    ))
    return out


def _owning_project_id_for_entity(con: sqlite3.Connection, entity_key: str, entity_id: int) -> int | None:
    eid = int(entity_id)
    if entity_key == "project":
        return eid
    if entity_key == "task":
        r = con.execute("SELECT project_id FROM tasks WHERE id = ?", (eid,)).fetchone()
        return int(r["project_id"]) if r else None
    if entity_key == "task_action":
        r = con.execute(
            "SELECT t.project_id FROM task_actions ta JOIN tasks t ON t.id = ta.task_id WHERE ta.id = ?",
            (eid,),
        ).fetchone()
        return int(r["project_id"]) if r else None
    if entity_key == "test":
        r = con.execute(
            "SELECT COALESCE(tc.project_id, t.project_id) AS pid "
            "FROM tests tc LEFT JOIN tasks t ON t.id = tc.task_id WHERE tc.id = ?",
            (eid,),
        ).fetchone()
        return int(r["pid"]) if (r and r["pid"] is not None) else None
    if entity_key == "test_action":
        for row in con.execute("SELECT id, project_id, task_id, steps_json FROM tests").fetchall():
            steps = _safe_json(row["steps_json"], [])
            for st in steps:
                if isinstance(st, dict) and str(st.get("id")) == str(eid):
                    if row["project_id"] is not None:
                        return int(row["project_id"])
                    if row["task_id"] is not None:
                        tr = con.execute("SELECT project_id FROM tasks WHERE id = ?", (int(row["task_id"]),)).fetchone()
                        return int(tr["project_id"]) if tr else None
                    return None
    return None


def list_project_targets(
    project_id: int,
    *,
    include_ancestors: bool = True,
    include_children: bool = True,
    enabled_only: bool = False,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return canonical Workspaces attached to a Project (optionally including ancestor projects & child workspaces)."""

    init_db(db_path)
    with _connect(db_path) as con:
        return _compute_project_targets_on_con(
            con,
            int(project_id),
            include_ancestors=include_ancestors,
            include_children=include_children,
            enabled_only=enabled_only,
        )


def attach_target_to_project(
    project_id: int,
    target_id: int,
    *,
    role: str = "primary",
    is_default: bool = False,
    enabled: bool = True,
    notes: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Attach an existing canonical Workspace to a Project without duplicating the Workspace record."""

    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    pid, tid = int(project_id), int(target_id)
    clean_role = role if role in TARGET_ROLES else "primary"
    clean_notes = redact_secrets(notes)
    with _connect(db_path) as con:
        row = con.execute("SELECT * FROM workspaces WHERE id = ?", (tid,)).fetchone()
        if not row:
            return {}
        meta = _safe_json(row["metadata_json"], {})
        links = meta.get("project_links")
        if not isinstance(links, dict):
            links = {}
        if row["project_id"] is not None and str(int(row["project_id"])) not in links:
            links[str(int(row["project_id"]))] = {
                "role": "primary",
                "is_default": int(row["is_default"] or 0),
                "enabled": int(row["enabled"] if row["enabled"] is not None else 1),
                "notes": "",
            }
        prev = links.get(str(pid)) if isinstance(links.get(str(pid)), dict) else {}
        links[str(pid)] = {
            "role": clean_role,
            "is_default": 1 if is_default else 0,
            "enabled": 1 if enabled else 0,
            "notes": clean_notes if clean_notes else str(prev.get("notes") or ""),
        }
        meta["project_links"] = links
        is_shared_local = bool(meta.get("default_local") or meta.get("auto_seeded"))
        eff_pid = None if (is_shared_local or len(links) > 1) else pid
        con.execute(
            "UPDATE workspaces SET project_id = ?, metadata_json = ?, is_default = CASE WHEN ? = 1 THEN 1 ELSE is_default END, "
            "updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (eff_pid, redact_secrets(json.dumps(meta)), 1 if is_default else 0, ub, uf, now_iso, tid),
        )
        updated = con.execute("SELECT * FROM workspaces WHERE id = ?", (tid,)).fetchone()
        if not updated:
            return {}
        return {
            "project_id": pid,
            "target_id": tid,
            "role": clean_role,
            "is_default": 1 if is_default else 0,
            "enabled": 1 if enabled else 0,
            "notes": links[str(pid)]["notes"],
            "title": updated["title"],
            "name": updated["title"],
            "target_type": updated["target_type"],
            "canonical_key": updated["canonical_key"],
            "updated_by": ub,
            "updated_from": uf,
            "updated_at": now_iso,
        }


def set_project_target_enabled(
    project_id: int,
    target_id: int,
    enabled: bool,
    db_path: Path | None = None,
) -> bool:
    """Enable or disable a Project's attached Workspace without removing or deleting it."""

    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    pid, tid = int(project_id), int(target_id)
    en_val = 1 if enabled else 0
    with _connect(db_path) as con:
        row = con.execute("SELECT * FROM workspaces WHERE id = ?", (tid,)).fetchone()
        if not row:
            return False
        meta = _safe_json(row["metadata_json"], {})
        links = meta.get("project_links") if isinstance(meta.get("project_links"), dict) else {}
        pkey = str(pid)
        linked = (pkey in links) or (row["project_id"] is not None and int(row["project_id"]) == pid)
        if not linked:
            return False
        lk = dict(links.get(pkey) or {"role": "primary", "is_default": int(row["is_default"] or 0), "notes": ""})
        lk["enabled"] = en_val
        links[pkey] = lk
        meta["project_links"] = links
        upd_ws_en = en_val if len(links) <= 1 else int(row["enabled"] if row["enabled"] is not None else 1)
        con.execute(
            "UPDATE workspaces SET enabled = ?, metadata_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (upd_ws_en, redact_secrets(json.dumps(meta)), ub, uf, now_iso, tid),
        )
        return True


def detach_target_from_project(
    project_id: int,
    target_id: int,
    *,
    cascade_project_children: bool = True,
    db_path: Path | None = None,
) -> bool:
    """Detach a Workspace from a Project (keeps canonical `workspaces` record intact for reuse)."""

    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    pid, tid = int(project_id), int(target_id)
    with _connect(db_path) as con:
        row = con.execute("SELECT * FROM workspaces WHERE id = ?", (tid,)).fetchone()
        if not row:
            return False
        meta = _safe_json(row["metadata_json"], {})
        links = meta.get("project_links") if isinstance(meta.get("project_links"), dict) else {}
        pkey = str(pid)
        was_linked = (pkey in links) or (row["project_id"] is not None and int(row["project_id"]) == pid)
        if not was_linked:
            return False
        links.pop(pkey, None)
        meta["project_links"] = links
        is_shared_local = bool(meta.get("default_local") or meta.get("auto_seeded"))
        if len(links) == 1 and not is_shared_local:
            new_pid = int(next(iter(links.keys())))
        else:
            new_pid = None
        con.execute(
            "UPDATE workspaces SET project_id = ?, metadata_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (new_pid, redact_secrets(json.dumps(meta)), ub, uf, now_iso, tid),
        )
        if cascade_project_children:
            tids = [int(r["id"]) for r in con.execute("SELECT id FROM tasks WHERE project_id = ?", (pid,)).fetchall()]
            con.execute("UPDATE tasks SET workspace_id = NULL WHERE project_id = ? AND workspace_id = ?", (pid, tid))
            extra = _load_extra_entity_targets(con)
            changed = False
            for tid_item in tids:
                ek = f"task:{tid_item}"
                if ek in extra and tid in extra[ek]:
                    extra[ek] = [x for x in extra[ek] if x != tid]
                    changed = True
            if changed:
                _save_extra_entity_targets(con, extra, (ub, uf, now_iso))
        return True


def attach_targets_to_entity(
    entity_type: str,
    entity_id: int,
    target_ids: list[int],
    *,
    replace: bool = False,
    enforce_parent_project_scope: bool = True,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Attach 1+ Workspaces to a Project, Task, Task Action, Test, or Test Action (enforcing parent Project pool)."""

    ekey = _normalize_entity_key(entity_type)
    eid = int(entity_id)
    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    clean_ids: list[int] = []
    for x in target_ids:
        xi = int(x)
        if xi not in clean_ids:
            clean_ids.append(xi)

    if ekey == "project":
        if replace:
            existing = list_project_targets(eid, include_ancestors=False, include_children=False, db_path=db_path)
            for ex in existing:
                if int(ex["target_id"]) not in clean_ids:
                    detach_target_from_project(eid, int(ex["target_id"]), cascade_project_children=False, db_path=db_path)
        for tid in clean_ids:
            attach_target_to_project(eid, tid, db_path=db_path)
        return list_entity_targets(entity_type, eid, db_path=db_path)

    with _connect(db_path) as con:
        if enforce_parent_project_scope:
            owner_pid = _owning_project_id_for_entity(con, ekey, eid)
            if owner_pid is not None and clean_ids:
                allowed = {
                    int(r["target_id"])
                    for r in _compute_project_targets_on_con(con, owner_pid, include_ancestors=True, include_children=True)
                }
                bad = [tid for tid in clean_ids if tid not in allowed]
                if bad:
                    raise ValueError(
                        f"Target(s) {bad} cannot be attached to {entity_type} #{eid} because they are not "
                        f"attached to parent Project #{owner_pid}. Attach them to the parent Project first."
                    )

        extra = _load_extra_entity_targets(con)
        xkey = f"{ekey}:{eid}"
        if replace:
            merged = list(clean_ids)
        else:
            prev_ids: list[int] = []
            if ekey == "task":
                r = con.execute("SELECT workspace_id FROM tasks WHERE id = ?", (eid,)).fetchone()
                if r and r["workspace_id"] is not None:
                    prev_ids.append(int(r["workspace_id"]))
            elif ekey == "task_action":
                r = con.execute("SELECT workspace_id FROM task_actions WHERE id = ?", (eid,)).fetchone()
                if r and r["workspace_id"] is not None:
                    prev_ids.append(int(r["workspace_id"]))
            elif ekey == "test":
                r = con.execute("SELECT workspace_id FROM tests WHERE id = ?", (eid,)).fetchone()
                if r and r["workspace_id"] is not None:
                    prev_ids.append(int(r["workspace_id"]))
            for px in extra.get(xkey, []):
                if px not in prev_ids:
                    prev_ids.append(px)
            merged = list(prev_ids)
            for cx in clean_ids:
                if cx not in merged:
                    merged.append(cx)

        primary_ws = merged[0] if merged else None
        if ekey == "task":
            con.execute(
                "UPDATE tasks SET workspace_id = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (primary_ws, ub, uf, now_iso, eid),
            )
        elif ekey == "task_action":
            con.execute(
                "UPDATE task_actions SET workspace_id = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (primary_ws, ub, uf, now_iso, eid),
            )
        elif ekey == "test":
            con.execute(
                "UPDATE tests SET workspace_id = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                (primary_ws, ub, uf, now_iso, eid),
            )

        if ekey == "test_action" or len(merged) > 1:
            extra[xkey] = merged
        else:
            extra.pop(xkey, None)
        _save_extra_entity_targets(con, extra, (ub, uf, now_iso))

    return list_entity_targets(entity_type, eid, db_path=db_path)


def list_entity_targets(entity_type: str, entity_id: int, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return canonical Workspaces attached directly to a Project, Task, Task Action, Test, or Test Action."""

    ekey = _normalize_entity_key(entity_type)
    eid = int(entity_id)
    init_db(db_path)
    if ekey == "project":
        return list_project_targets(eid, include_ancestors=False, include_children=False, db_path=db_path)

    with _connect(db_path) as con:
        ids: list[int] = []
        if ekey == "task":
            r = con.execute("SELECT workspace_id FROM tasks WHERE id = ?", (eid,)).fetchone()
            if r and r["workspace_id"] is not None:
                ids.append(int(r["workspace_id"]))
        elif ekey == "task_action":
            r = con.execute("SELECT workspace_id FROM task_actions WHERE id = ?", (eid,)).fetchone()
            if r and r["workspace_id"] is not None:
                ids.append(int(r["workspace_id"]))
        elif ekey == "test":
            r = con.execute("SELECT workspace_id FROM tests WHERE id = ?", (eid,)).fetchone()
            if r and r["workspace_id"] is not None:
                ids.append(int(r["workspace_id"]))
        extra = _load_extra_entity_targets(con)
        for x in extra.get(f"{ekey}:{eid}", []):
            if x not in ids:
                ids.append(x)
        if not ids:
            return []
        ph = ",".join("?" for _ in ids)
        rows = con.execute(
            f"SELECT * FROM workspaces WHERE id IN ({ph}) AND LOWER(COALESCE(status, '')) != 'deleted' ORDER BY target_type ASC, lower(title) ASC, id ASC",
            ids,
        ).fetchall()
        return [_row_to_target(r) for r in rows]


def get_available_targets_for_entity(
    entity_type: str,
    entity_id: int | None = None,
    *,
    parent_project_id: int | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return selectable Workspaces for a form: all canonical Workspaces for Projects; parent-Project pool for children."""

    ekey = _normalize_entity_key(entity_type)
    if ekey == "project":
        return list_targets(active_only=True, db_path=db_path)
    init_db(db_path)
    pid = parent_project_id
    if pid is None and entity_id is not None:
        with _connect(db_path) as con:
            pid = _owning_project_id_for_entity(con, ekey, int(entity_id))
    if pid is None:
        return list_targets(active_only=True, db_path=db_path)
    return list_project_targets(int(pid), include_ancestors=True, include_children=True, enabled_only=False, db_path=db_path)


def sync_connected_computer_to_targets(
    entry: dict[str, Any],
    project_id: int | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Upsert a connected Computer (+ optional Connection & Folder child workspaces) without storing credentials."""
    alias = str(entry.get("alias") or "").strip()
    host = str(entry.get("hostname") or entry.get("host") or alias or "localhost").strip()
    proto = str(entry.get("protocol") or "local").strip().lower()
    os_name = str(entry.get("os") or "Windows").strip()
    port = int(entry.get("port") or 0)
    rpwd = str(entry.get("remote_pwd") or "").strip()

    comp = upsert_target(
        "computer",
        alias or host,
        host=host,
        port=(port if port > 0 else None),
        protocol=proto,
        os_type=os_name,
        metadata={"slot": int(entry.get("slot") or 0), "detected_os": str(entry.get("detected_os") or os_name)},
        db_path=db_path,
    )
    comp_id = int(comp["id"])
    if project_id is not None:
        attach_target_to_project(project_id, comp_id, role="primary", enabled=True, db_path=db_path)

    if proto != "local" and host:
        conn = upsert_target(
            "connection",
            f"{alias or host} ({proto}:{port})",
            host=host,
            port=(port if port > 0 else None),
            protocol=proto,
            os_type=os_name,
            parent_target_id=comp_id,
            db_path=db_path,
        )
        if project_id is not None and conn.get("id"):
            attach_target_to_project(project_id, int(conn["id"]), role="secondary", enabled=True, db_path=db_path)

    if rpwd:
        fld = upsert_target(
            "folder",
            Path(rpwd).name or rpwd,
            host=host,
            os_type=os_name,
            uri_or_path=rpwd,
            parent_target_id=comp_id,
            db_path=db_path,
        )
        if project_id is not None and fld.get("id"):
            attach_target_to_project(project_id, int(fld["id"]), role="folder", enabled=True, db_path=db_path)
    return comp




def upsert_test_action(
    test_case_id: int,
    *,
    action_id: int | None = None,
    seq_no: int | None = None,
    title: str = "",
    action_type: str = "assertion",
    safety_mode: str = "readonly",
    keyword: str = "",
    command_or_input: dict | list | str | None = None,
    expected: dict | list | str | None = None,
    mock_result: dict | list | str | None = None,
    status: str = "Not Started",
    brag: str = "",
    scheduled_at: str = "",
    notes: str = "",
    target_ids: list[int] | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create or update an embedded Test Action stored inside `tests.steps_json`."""

    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    tcid = int(test_case_id)
    atype = action_type if action_type in TEST_ACTION_TYPES else "assertion"
    sm = safety_mode if safety_mode in SAFETY_MODES else "readonly"
    in_s = redact_secrets(json.dumps(command_or_input) if isinstance(command_or_input, (dict, list)) else str(command_or_input or "{}"))
    exp_s = redact_secrets(json.dumps(expected) if isinstance(expected, (dict, list)) else str(expected or "{}"))
    mock_s = redact_secrets(json.dumps(mock_result) if isinstance(mock_result, (dict, list)) else str(mock_result or "{}"))

    with _connect(db_path) as con:
        trow = con.execute("SELECT id, steps_json FROM tests WHERE id = ?", (tcid,)).fetchone()
        if not trow:
            raise ValueError(f"Test #{tcid} does not exist.")
        steps = _safe_json(trow["steps_json"], [])
        if not isinstance(steps, list):
            steps = []

        target_idx: int | None = None
        if action_id is not None:
            for idx, st in enumerate(steps):
                if isinstance(st, dict) and st.get("id") is not None and int(st["id"]) == int(action_id):
                    target_idx = idx
                    break
        elif seq_no is not None:
            for idx, st in enumerate(steps):
                if isinstance(st, dict) and st.get("seq_no") is not None and int(st["seq_no"]) == int(seq_no):
                    target_idx = idx
                    break

        if target_idx is not None:
            prev = dict(steps[target_idx])
            aid = int(prev.get("id") or (action_id if action_id is not None else tcid * 1000 + int(prev.get("seq_no") or 1)))
            eff_seq = int(seq_no) if seq_no is not None else int(prev.get("seq_no") or (target_idx + 1))
            rec = {
                "id": aid,
                "test_case_id": tcid,
                "seq_no": eff_seq,
                "title": (title or keyword or prev.get("title") or f"Step {eff_seq}").strip(),
                "action_type": atype,
                "safety_mode": sm,
                "keyword": keyword.strip() if keyword else str(prev.get("keyword") or ""),
                "command_or_input_json": in_s,
                "expected_json": exp_s,
                "mock_result_json": mock_s,
                "status": status or "Not Started",
                "brag": brag or "",
                "scheduled_at": scheduled_at or "",
                "last_executed_at": str(prev.get("last_executed_at") or ""),
                "notes": redact_secrets(notes),
                "updated_by": ub,
                "updated_from": uf,
                "updated_at": now_iso,
            }
            steps[target_idx] = rec
        else:
            max_seq = max((int(st.get("seq_no") or 0) for st in steps if isinstance(st, dict)), default=0)
            eff_seq = int(seq_no) if seq_no is not None else (max_seq + 1)
            used_ids = {int(st["id"]) for st in steps if isinstance(st, dict) and st.get("id") is not None}
            aid = tcid * 1000 + eff_seq
            while aid in used_ids:
                aid += 1
            rec = {
                "id": aid,
                "test_case_id": tcid,
                "seq_no": eff_seq,
                "title": (title or keyword or f"Step {eff_seq}").strip(),
                "action_type": atype,
                "safety_mode": sm,
                "keyword": keyword.strip(),
                "command_or_input_json": in_s,
                "expected_json": exp_s,
                "mock_result_json": mock_s,
                "status": status or "Not Started",
                "brag": brag or "",
                "scheduled_at": scheduled_at or "",
                "last_executed_at": "",
                "notes": redact_secrets(notes),
                "updated_by": ub,
                "updated_from": uf,
                "updated_at": now_iso,
            }
            steps.append(rec)

        steps.sort(key=lambda x: (int(x.get("seq_no") or 999999) if isinstance(x, dict) else 999999))
        con.execute(
            "UPDATE tests SET steps_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
            (json.dumps(steps), ub, uf, now_iso, tcid),
        )

    if target_ids is not None:
        attach_targets_to_entity("test_action", int(rec["id"]), target_ids, replace=True, db_path=db_path)
    return rec










def _matches_schedule_filter(rec: dict[str, Any], schedule: str, today: _dt.date, warn_pids: set[int]) -> bool:
    sf = (schedule or "All").strip()
    if not sf or sf == "All":
        return True
    st = str(rec.get("status") or "").strip()
    td_raw = str(rec.get("target_date") or rec.get("scheduled_date") or rec.get("scheduled_at") or "").strip()[:10]
    td: _dt.date | None = None
    if len(td_raw) == 10:
        try:
            td = _dt.date.fromisoformat(td_raw)
        except ValueError:
            td = None
    is_closed = st in ("Completed", "Cancelled", "Passed")
    if sf == "Not Started":
        return st == "Not Started"
    if sf == "No Target Date":
        return td is None
    if sf == "Slippage Warnings":
        pid = rec.get("id") if "folder_path" in rec else rec.get("project_id")
        return (pid is not None and int(pid) in warn_pids)
    if sf == "Overdue":
        return (td is not None) and (not is_closed) and (td < today)
    if sf == "Due Today":
        return (td is not None) and (td == today)
    if sf == "Due This Week":
        return (td is not None) and (today <= td <= today + _dt.timedelta(days=7))
    if sf == "Due This Month":
        return (td is not None) and (td.year == today.year and td.month == today.month)
    if sf == "Upcoming":
        return (td is not None) and (not is_closed) and (td >= today)
    return True


def _load_tree_raw(con: sqlite3.Connection) -> dict[str, Any]:
    projs = [dict(r) for r in con.execute("SELECT * FROM projects WHERE LOWER(COALESCE(status, '')) != 'deleted' ORDER BY lower(title) ASC, id ASC").fetchall()]
    tasks = [_public_task_dict(r) for r in con.execute("SELECT * FROM tasks WHERE LOWER(COALESCE(status, '')) != 'deleted' ORDER BY id ASC").fetchall()]
    actions: list[dict[str, Any]] = []
    tests: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    extra = _load_extra_entity_targets(con)

    warn_pids: set[int] = set()
    pt_map: dict[int, list[dict[str, Any]]] = {}
    pt_ids: dict[int, set[int]] = {}
    for pr in projs:
        pid = int(pr["id"])
        warns = _safe_json(pr.get("warnings_json"), [])
        if warns:
            warn_pids.add(pid)
        pts = _compute_project_targets_on_con(con, pid, include_ancestors=True, include_children=True)
        pt_map[pid] = pts
        pt_ids[pid] = {int(x["target_id"]) for x in pts}

    tt_ids: dict[int, set[int]] = {}
    for t in tasks:
        tid = int(t["id"])
        s = set(extra.get(f"task:{tid}", []))
        if t.get("workspace_id") is not None:
            s.add(int(t["workspace_id"]))
        if s:
            tt_ids[tid] = s

    tat_ids: dict[int, set[int]] = {}
    for a in actions:
        aid = int(a["id"])
        s = set(extra.get(f"task_action:{aid}", []))
        if a.get("workspace_id") is not None:
            s.add(int(a["workspace_id"]))
        if s:
            tat_ids[aid] = s

    tct_ids: dict[int, set[int]] = {}
    for tc in tests:
        tcid = int(tc["id"])
        s = set(extra.get(f"test:{tcid}", []))
        if tc.get("workspace_id") is not None:
            s.add(int(tc["workspace_id"]))
        if s:
            tct_ids[tcid] = s

    return {
        "projs": projs,
        "tasks": tasks,
        "actions": actions,
        "tests": tests,
        "runs": runs,
        "warn_pids": warn_pids,
        "pt_map": pt_map,
        "pt_ids": pt_ids,
        "tt_ids": tt_ids,
        "tat_ids": tat_ids,
        "tct_ids": tct_ids,
    }


def _match_tree_record(
    rec: dict[str, Any],
    *,
    q: str,
    st_f: str,
    br_f: str,
    pf_f: str,
    sc_f: str,
    today: _dt.date,
    warn_pids: set[int],
    target_id: int | None,
    rec_tids: set[int] | None,
    eff_platform: str = "",
) -> bool:
    if st_f and str(rec.get("status") or "") != st_f:
        return False
    if br_f:
        want = "" if br_f == "None" else br_f
        if str(rec.get("brag") or "") != want:
            return False
    if pf_f and (eff_platform or str(rec.get("platform") or "")) != pf_f:
        return False
    if sc_f and not _matches_schedule_filter(rec, sc_f, today, warn_pids):
        return False
    if target_id is not None and rec_tids is not None and int(target_id) not in rec_tids:
        return False
    if q:
        hay = " ".join(
            str(rec.get(k) or "")
            for k in ("title", "code", "req_id", "description", "comments", "status", "brag", "platform", "command_issued", "scope_ref", "notes")
        ).lower()
        if q not in hay:
            return False
    return True


def _index_tree_maps(raw: dict[str, Any]) -> dict[str, Any]:
    p_tests: dict[int, list[dict[str, Any]]] = {}
    t_tests: dict[int, list[dict[str, Any]]] = {}
    a_tests: dict[int, list[dict[str, Any]]] = {}
    g_tests: list[dict[str, Any]] = []
    tct_ids: dict[int, set[int]] = raw["tct_ids"]

    for tc in raw["tests"]:
        c = dict(tc)
        tcid = int(tc["id"])
        steps = _safe_json(tc.get("steps_json"), [])
        c["test_actions"] = [
            st for st in steps
            if isinstance(st, dict) and ("action_type" in st or "test_case_id" in st or "seq_no" in st)
        ]
        c["target_ids"] = sorted(tct_ids.get(tcid, set()))
        if tc.get("task_action_id") is not None:
            a_tests.setdefault(int(tc["task_action_id"]), []).append(c)
        elif tc.get("task_id") is not None:
            t_tests.setdefault(int(tc["task_id"]), []).append(c)
        elif tc.get("project_id") is not None:
            p_tests.setdefault(int(tc["project_id"]), []).append(c)
        else:
            g_tests.append(c)

    runs_by_p: dict[int, list[dict[str, Any]]] = {}
    for rn in raw["runs"]:
        if rn.get("project_id") is not None:
            runs_by_p.setdefault(int(rn["project_id"]), []).append(rn)

    return {
        "pt_map": raw["pt_map"],
        "pt_ids": raw["pt_ids"],
        "tt_ids": raw["tt_ids"],
        "tat_ids": raw["tat_ids"],
        "tct_ids": tct_ids,
        "p_tests": p_tests,
        "t_tests": t_tests,
        "a_tests": a_tests,
        "g_tests": g_tests,
        "runs_by_p": runs_by_p,
    }


def query_unified_project_tree(
    *,
    category: str = "All (By Project)",
    search: str = "",
    status: str = "All",
    brag: str = "All",
    schedule: str = "All",
    platform: str = "All",
    target_id: int | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Return full By-Project hierarchy filtered by Category, Search, Status, BRAG, Schedule, Platform & Workspace."""

    init_db(db_path)
    today = _dt.date.today()
    q = (search or "").strip().lower()
    st_f = "" if status in ("", "All") else status
    br_f = "" if brag in ("", "All") else brag
    pf_f = "" if platform in ("", "All") else platform
    sc_f = "" if schedule in ("", "All") else schedule
    has_f = bool(q or st_f or br_f or pf_f or sc_f or target_id is not None)

    with _connect(db_path) as con:
        raw = _load_tree_raw(con)
    m = _index_tree_maps(raw)
    warn_pids: set[int] = raw["warn_pids"]

    def _ok(rec: dict[str, Any], tids: set[int] | None = None, eff_pf: str = "") -> bool:
        return _match_tree_record(
            rec, q=q, st_f=st_f, br_f=br_f, pf_f=pf_f, sc_f=sc_f,
            today=today, warn_pids=warn_pids, target_id=target_id, rec_tids=tids, eff_platform=eff_pf,
        )

    proj_by_id = {int(pr["id"]): dict(pr) for pr in raw["projs"]}
    acts_by_t: dict[int, list[dict[str, Any]]] = {}
    for a in raw["actions"]:
        ac = dict(a)
        ac["tests"] = m["a_tests"].get(int(a["id"]), [])
        ac["target_ids"] = sorted(m["tat_ids"].get(int(a["id"]), set()))
        acts_by_t.setdefault(int(a["task_id"]), []).append(ac)

    tasks_by_p: dict[int, list[dict[str, Any]]] = {}
    for t in raw["tasks"]:
        tc = dict(t)
        pid = int(t["project_id"])
        eff_pf = str(t.get("platform") or "") or str(proj_by_id.get(pid, {}).get("platform") or "")
        tc["effective_platform"] = eff_pf
        tc["target_ids"] = sorted(m["tt_ids"].get(int(t["id"]), set()))
        raw_a, raw_tt = acts_by_t.get(int(t["id"]), []), m["t_tests"].get(int(t["id"]), [])
        t_tids = m["tt_ids"].get(int(t["id"]), m["pt_ids"].get(pid, set()))
        if has_f:
            fa = [x for x in raw_a if _ok(x, m["tat_ids"].get(int(x["id"]), t_tids), eff_pf)]
            ft = [x for x in raw_tt if _ok(x, m["tct_ids"].get(int(x["id"]), t_tids), eff_pf)]
            if not (_ok(tc, t_tids, eff_pf) or fa or ft):
                continue
            tc["actions"], tc["tests"] = fa, ft
        else:
            tc["actions"], tc["tests"] = raw_a, raw_tt
        tasks_by_p.setdefault(pid, []).append(tc)

    kids: dict[int | None, list[int]] = {}
    for pr in raw["projs"]:
        pid = int(pr["id"])
        rp = pr.get("parent_project_id")
        par = int(rp) if (rp is not None and int(rp) in proj_by_id and int(rp) != pid) else None
        kids.setdefault(par, []).append(pid)

    def _build(pid: int, seen: set[int]) -> dict[str, Any] | None:
        pr = dict(proj_by_id[pid])
        pf, ptids = str(pr.get("platform") or ""), m["pt_ids"].get(pid, set())
        pr["targets"], pr["tasks"], pr["test_runs"] = m["pt_map"].get(pid, []), tasks_by_p.get(pid, []), m["runs_by_p"].get(pid, [])
        rt = m["p_tests"].get(pid, [])
        pr["tests"] = [x for x in rt if _ok(x, m["tct_ids"].get(int(x["id"]), ptids), pf)] if has_f else rt
        pr["subprojects"] = [s for cid in kids.get(pid, []) if cid not in seen and (s := _build(cid, seen | {cid})) is not None]
        if has_f and not (_ok(pr, ptids, pf) or pr["tasks"] or pr["tests"] or pr["subprojects"]):
            return None
        return pr

    roots = [n for pid in kids.get(None, []) if (n := _build(pid, {pid})) is not None]
    return {
        "category": category,
        "root_projects": roots,
        "all_project_count": len(raw["projs"]),
        "global_tests": ([x for x in m["g_tests"] if _ok(x, None, "")] if has_f else m["g_tests"]),
        "all_targets": list_targets(active_only=True, db_path=db_path),
    }


def record_chat_history_archive(
    *,
    project_id: int | None = None,
    task_id: int | None = None,
    session_id: str = "",
    agent: str = "Cline",
    turns: list[tuple[str, str]] | None = None,
    archive_json_path: str = "",
    archive_md_path: str = "",
    summary: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Store a sanitized archived chat/context metadata record in `settings` (zero legacy archive table)."""

    init_db(db_path)
    ub, uf, now_iso = get_audit_context()
    clean_turns = [
        {"role": str(r), "text": redact_secrets(str(t))}
        for r, t in (turns or [])
        if str(t or "").strip()
    ]
    eff_summary = redact_secrets(
        (summary or (clean_turns[0]["text"][:160] if clean_turns else f"Cleared {agent} session")).strip()
    )
    arr = _safe_json(get_kv("chat_history_archives_json", "[]", db_path=db_path), [])
    next_id = max((int(x.get("id") or 0) for x in arr if isinstance(x, dict)), default=0) + 1
    rec = {
        "id": next_id,
        "project_id": project_id,
        "task_id": task_id,
        "session_id": str(session_id or "").strip(),
        "agent": str(agent or "Cline").strip(),
        "turn_count": len(clean_turns),
        "archive_json_path": str(archive_json_path or ""),
        "archive_md_path": str(archive_md_path or ""),
        "summary": eff_summary,
        "transcript_json": json.dumps(clean_turns),
        "archived_at": now_iso,
        "updated_by": ub,
        "updated_from": uf,
        "updated_at": now_iso,
    }
    arr.append(rec)
    if len(arr) > 100:
        arr = arr[-100:]
    set_kv("chat_history_archives_json", json.dumps(arr), db_path=db_path)
    return rec


def list_chat_history_archives(
    project_id: int | None = None,
    limit: int = 50,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:

    init_db(db_path)
    arr = _safe_json(get_kv("chat_history_archives_json", "[]", db_path=db_path), [])
    out = [
        dict(x) for x in reversed(arr)
        if isinstance(x, dict) and (project_id is None or x.get("project_id") == int(project_id))
    ]
    return out[:int(limit)]
