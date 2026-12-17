"""Canonical Workspace / Target Registry, Parent-Project Scoped Attachments, Embedded Test Actions & Unified Tree Query (v3 Schema).

Operates exclusively on the clean 9-table v3 SQLite schema (projects, workspaces, tasks,
task_actions, tests, test_runs, llms, users, settings) with zero legacy junction tables,
views, or triggers.
"""

from __future__ import annotations

import datetime as _dt
import json
import re as _re
import sqlite3
from pathlib import Path
from typing import Any

import hub_vault as vault
from hub_db_v3 import (
    SERVICE_APPS,
    TARGET_OS_TYPES,
    TARGET_PROTOCOLS,
    TARGET_ROLES,
    TARGET_TYPES,
    build_canonical_target_key,
    detect_host_os_label,
    ensure_default_localhost_workspace,
    ensure_unique_short_name,
    normalize_short_name,
)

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
    name: str,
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
    clean_name = (name or host or uri_or_path or "Workspace").strip()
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
    in_meta = {k: vault.redact_secrets(v) if isinstance(v, str) else v for k, v in in_meta.items()}

    existing = con.execute("SELECT * FROM workspaces WHERE canonical_key = ?", (ckey,)).fetchone()
    if existing is None:
        sn = ensure_unique_short_name(con, short_name or clean_name)
        meta_s = vault.redact_secrets(json.dumps(in_meta))
        cur = con.execute(
            """
            INSERT INTO workspaces(
                project_id, parent_workspace_id, target_type, canonical_key, short_name,
                name, host, port, protocol, service_app, os_type, uri_or_path,
                metadata_json, enabled, is_default, updated_by, updated_from, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                project_id, par_id, tt, ckey, sn, clean_name, clean_host, clean_port,
                clean_proto, clean_sa, clean_os, clean_uri, meta_s,
                1 if active else 0, ub, uf, now_iso,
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

    con.execute(
        """
        UPDATE workspaces SET
            project_id = COALESCE(?, project_id),
            parent_workspace_id = COALESCE(?, parent_workspace_id),
            target_type = ?,
            short_name = ?,
            name = ?,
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
            project_id, par_id, tt, eff_sn, clean_name,
            clean_host, clean_host, clean_port,
            clean_proto, clean_proto, clean_sa, clean_sa,
            clean_os, clean_os, clean_uri, clean_uri,
            vault.redact_secrets(json.dumps(merged_meta)),
            1 if active else 0, ub, uf, now_iso, eid,
        ),
    )
    row = con.execute("SELECT * FROM workspaces WHERE id = ?", (eid,)).fetchone()
    return _row_to_target(row)


def upsert_target(
    target_type: str,
    name: str,
    *,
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
    import hub_db as hdb

    hdb.init_db(db_path)
    with hdb._connect(db_path) as con:
        return upsert_target_on_con(
            con,
            target_type=target_type,
            name=name,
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
            audit=hdb.get_audit_context(),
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
    metadata: dict | str | None = None,
    active: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create or update a child Service/URL/Database attached to a parent Workspace Computer (or standalone)."""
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
    metadata: dict | str | None = None,
    active: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Create or update a child Folder attached to a parent Workspace Computer (or standalone)."""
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
        metadata=metadata,
        active=active,
        db_path=db_path,
    )


def delete_target(target_id: int, *, force_detach: bool = False, db_path: Path | None = None) -> bool:
    """Delete a canonical Workspace (and child Services/Folders). Detaches links cleanly when force_detach=True."""
    import hub_db as hdb

    hdb.init_db(db_path)
    tid = int(target_id)
    with hdb._connect(db_path) as con:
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
                _save_extra_entity_targets(con, extra, hdb.get_audit_context())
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
    import hub_db as hdb

    hdb.init_db(db_path)
    with hdb._connect(db_path) as con:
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
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    import hub_db as hdb

    hdb.init_db(db_path)
    where, params = [], []
    if not include_deleted:
        where.append("COALESCE(is_deleted, 0) = 0")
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
    with hdb._connect(db_path) as con:
        rows = con.execute(
            f"SELECT * FROM workspaces{w_sql} ORDER BY target_type ASC, lower(name) ASC, id ASC",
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
    all_ws = [_row_to_target(r) for r in con.execute("SELECT * FROM workspaces ORDER BY target_type ASC, lower(name) ASC, id ASC").fetchall()]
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
    import hub_db as hdb

    hdb.init_db(db_path)
    with hdb._connect(db_path) as con:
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
    import hub_db as hdb

    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
    pid, tid = int(project_id), int(target_id)
    clean_role = role if role in TARGET_ROLES else "primary"
    clean_notes = vault.redact_secrets(notes)
    with hdb._connect(db_path) as con:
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
            (eff_pid, vault.redact_secrets(json.dumps(meta)), 1 if is_default else 0, ub, uf, now_iso, tid),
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
            "name": updated["name"],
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
    import hub_db as hdb

    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
    pid, tid = int(project_id), int(target_id)
    en_val = 1 if enabled else 0
    with hdb._connect(db_path) as con:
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
            (upd_ws_en, vault.redact_secrets(json.dumps(meta)), ub, uf, now_iso, tid),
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
    import hub_db as hdb

    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
    pid, tid = int(project_id), int(target_id)
    with hdb._connect(db_path) as con:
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
            (new_pid, vault.redact_secrets(json.dumps(meta)), ub, uf, now_iso, tid),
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
    import hub_db as hdb

    ekey = _normalize_entity_key(entity_type)
    eid = int(entity_id)
    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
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

    with hdb._connect(db_path) as con:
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
    import hub_db as hdb

    ekey = _normalize_entity_key(entity_type)
    eid = int(entity_id)
    hdb.init_db(db_path)
    if ekey == "project":
        return list_project_targets(eid, include_ancestors=False, include_children=False, db_path=db_path)

    with hdb._connect(db_path) as con:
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
            f"SELECT * FROM workspaces WHERE id IN ({ph}) ORDER BY target_type ASC, lower(name) ASC, id ASC",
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
    import hub_db as hdb

    ekey = _normalize_entity_key(entity_type)
    if ekey == "project":
        return list_targets(active_only=True, db_path=db_path)
    hdb.init_db(db_path)
    pid = parent_project_id
    if pid is None and entity_id is not None:
        with hdb._connect(db_path) as con:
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


def ensure_default_localhost_target_in_con(con: sqlite3.Connection, audit_ctx: tuple[str, str, str]) -> None:
    """Seed/refresh the default 'localhost' (127.0.0.1) Workspace Computer with auto-detected OS."""
    ensure_default_localhost_workspace(con, audit_ctx)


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
    import hub_db as hdb

    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
    tcid = int(test_case_id)
    atype = action_type if action_type in TEST_ACTION_TYPES else "assertion"
    sm = safety_mode if safety_mode in hdb.SAFETY_MODES else "readonly"
    in_s = vault.redact_secrets(json.dumps(command_or_input) if isinstance(command_or_input, (dict, list)) else str(command_or_input or "{}"))
    exp_s = vault.redact_secrets(json.dumps(expected) if isinstance(expected, (dict, list)) else str(expected or "{}"))
    mock_s = vault.redact_secrets(json.dumps(mock_result) if isinstance(mock_result, (dict, list)) else str(mock_result or "{}"))

    with hdb._connect(db_path) as con:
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
                "notes": vault.redact_secrets(notes),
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
                "notes": vault.redact_secrets(notes),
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


def list_test_actions(test_case_id: int, db_path: Path | None = None) -> list[dict[str, Any]]:
    import hub_db as hdb

    hdb.init_db(db_path)
    tcid = int(test_case_id)
    with hdb._connect(db_path) as con:
        row = con.execute("SELECT steps_json FROM tests WHERE id = ?", (tcid,)).fetchone()
        if not row:
            return []
        steps = _safe_json(row["steps_json"], [])
        out: list[dict[str, Any]] = []
        for idx, st in enumerate(steps, start=1):
            if isinstance(st, dict):
                d = dict(st)
                d.setdefault("id", tcid * 1000 + int(d.get("seq_no") or idx))
                d.setdefault("test_case_id", tcid)
                d.setdefault("seq_no", idx)
                out.append(d)
        out.sort(key=lambda x: (int(x.get("seq_no") or 0), int(x.get("id") or 0)))
        return out


def delete_test_action(action_id: int, db_path: Path | None = None) -> bool:
    import hub_db as hdb

    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
    aid = int(action_id)
    with hdb._connect(db_path) as con:
        for row in con.execute("SELECT id, steps_json FROM tests").fetchall():
            steps = _safe_json(row["steps_json"], [])
            new_steps = [st for st in steps if not (isinstance(st, dict) and st.get("id") is not None and int(st["id"]) == aid)]
            if len(new_steps) != len(steps):
                con.execute(
                    "UPDATE tests SET steps_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(new_steps), ub, uf, now_iso, int(row["id"])),
                )
                return True
    return False


def record_test_action_result(
    run_result_id: int,
    test_action_id: int | None,
    seq_no: int,
    status: str,
    *,
    duration_ms: float = 0.0,
    actual: dict | None = None,
    expected: dict | None = None,
    used_mock: bool = False,
    error_msg: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Store a per-action execution result inside `test_runs.results_json` and update step status on `tests`."""
    import hub_db as hdb

    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
    rrid = int(run_result_id)
    rec = {
        "id": rrid * 100 + int(seq_no),
        "run_result_id": rrid,
        "test_action_id": int(test_action_id) if test_action_id is not None else None,
        "seq_no": int(seq_no),
        "status": status,
        "duration_ms": round(float(duration_ms), 2),
        "actual_json": vault.redact_secrets(json.dumps(actual or {})),
        "expected_json": vault.redact_secrets(json.dumps(expected or {})),
        "used_mock": 1 if used_mock else 0,
        "error_msg": vault.redact_secrets(error_msg or ""),
        "executed_at": now_iso,
        "updated_by": ub,
        "updated_from": uf,
        "updated_at": now_iso,
    }
    with hdb._connect(db_path) as con:
        for run_row in con.execute("SELECT id, results_json FROM test_runs ORDER BY id DESC LIMIT 100").fetchall():
            arr = _safe_json(run_row["results_json"], [])
            matched = False
            for item in arr:
                if isinstance(item, dict) and item.get("id") is not None and int(item["id"]) == rrid:
                    ar = item.setdefault("action_results", [])
                    if isinstance(ar, list):
                        rec["id"] = rrid * 100 + len(ar) + 1
                        ar.append(rec)
                    matched = True
                    break
            if matched:
                con.execute(
                    "UPDATE test_runs SET results_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(arr), ub, uf, now_iso, int(run_row["id"])),
                )
                break

        if test_action_id is not None:
            st_map = {"PASS": ("Completed", "Green"), "FAIL": ("Failed", "Red")}
            ast, abr = st_map.get(status.upper(), ("In Progress", "Amber"))
            taid = int(test_action_id)
            for trow in con.execute("SELECT id, steps_json FROM tests").fetchall():
                steps = _safe_json(trow["steps_json"], [])
                changed = False
                for st in steps:
                    if isinstance(st, dict) and st.get("id") is not None and int(st["id"]) == taid:
                        st["status"] = ast
                        st["brag"] = abr
                        st["last_executed_at"] = now_iso
                        st["updated_by"], st["updated_from"], st["updated_at"] = ub, uf, now_iso
                        changed = True
                        break
                if changed:
                    con.execute(
                        "UPDATE tests SET steps_json = ?, updated_by = ?, updated_from = ?, updated_at = ? WHERE id = ?",
                        (json.dumps(steps), ub, uf, now_iso, int(trow["id"])),
                    )
                    break
    return rec


def list_test_action_results(run_result_id: int, db_path: Path | None = None) -> list[dict[str, Any]]:
    import hub_db as hdb

    hdb.init_db(db_path)
    rrid = int(run_result_id)
    with hdb._connect(db_path) as con:
        for run_row in con.execute("SELECT id, results_json FROM test_runs ORDER BY id DESC LIMIT 100").fetchall():
            arr = _safe_json(run_row["results_json"], [])
            for item in arr:
                if isinstance(item, dict) and item.get("id") is not None and int(item["id"]) == rrid:
                    ar = item.get("action_results")
                    if isinstance(ar, list):
                        return sorted(ar, key=lambda x: (int(x.get("seq_no") or 0), int(x.get("id") or 0)))
                    return []
    return []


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
    projs = [dict(r) for r in con.execute("SELECT * FROM projects ORDER BY lower(title) ASC, id ASC").fetchall()]
    tasks = [dict(r) for r in con.execute("SELECT * FROM tasks ORDER BY id ASC").fetchall()]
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
    import hub_db as hdb

    hdb.init_db(db_path)
    today = _dt.date.today()
    q = (search or "").strip().lower()
    st_f = "" if status in ("", "All") else status
    br_f = "" if brag in ("", "All") else brag
    pf_f = "" if platform in ("", "All") else platform
    sc_f = "" if schedule in ("", "All") else schedule
    has_f = bool(q or st_f or br_f or pf_f or sc_f or target_id is not None)

    with hdb._connect(db_path) as con:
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
    import hub_db as hdb

    hdb.init_db(db_path)
    ub, uf, now_iso = hdb.get_audit_context()
    clean_turns = [
        {"role": str(r), "text": vault.redact_secrets(str(t))}
        for r, t in (turns or [])
        if str(t or "").strip()
    ]
    eff_summary = vault.redact_secrets(
        (summary or (clean_turns[0]["text"][:160] if clean_turns else f"Cleared {agent} session")).strip()
    )
    arr = _safe_json(hdb.get_kv("chat_history_archives_json", "[]", db_path=db_path), [])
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
    hdb.set_kv("chat_history_archives_json", json.dumps(arr), db_path=db_path)
    return rec


def list_chat_history_archives(
    project_id: int | None = None,
    limit: int = 50,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    import hub_db as hdb

    hdb.init_db(db_path)
    arr = _safe_json(hdb.get_kv("chat_history_archives_json", "[]", db_path=db_path), [])
    out = [
        dict(x) for x in reversed(arr)
        if isinstance(x, dict) and (project_id is None or x.get("project_id") == int(project_id))
    ]
    return out[:int(limit)]
