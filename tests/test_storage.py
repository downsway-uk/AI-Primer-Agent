"""Behavior-focused pytest suite for bin/models.py and bin/storage.py."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from models import ItemStatus, ItemType, LlmSlotInput, LlmTier, Priority, ProjectInput, TaskInput, WorkspaceInput
from storage import AUDIT_TAIL_COLS, HubRepository


def test_schema_columns_unique_keys_and_localhost_seed(tmp_path: Path) -> None:
    repo = HubRepository(tmp_path / "hub.db")
    repo.init_schema()

    with repo.connect() as con:
        tables = sorted(
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
        )
        assert tables == ["enhancements", "llms", "projects", "settings", "tasks", "workspaces"]
        for tbl in tables:
            cols = [str(r[1]) for r in con.execute(f'PRAGMA table_info("{tbl}")')]
            assert tuple(cols[-3:]) == AUDIT_TAIL_COLS
        ws_cols = [str(r[1]) for r in con.execute('PRAGMA table_info("workspaces")')]
        assert "title" in ws_cols and "name" not in ws_cols and "status" in ws_cols

    workspaces = repo.list_workspaces()
    computers = [w for w in workspaces if w.target_type == "computer"]
    connections = [w for w in workspaces if w.target_type == "connection"]
    assert len(computers) == 1 and computers[0].title == "localhost"
    assert len(connections) == 1 and connections[0].parent_workspace_id == computers[0].id


@pytest.mark.parametrize(
    ("bad_input", "model_cls"),
    [
        ({"folder_path": "  ", "title": "Valid"}, ProjectInput),
        ({"folder_path": "C:/Dev/App", "title": ""}, ProjectInput),
        ({"title": "  "}, WorkspaceInput),
        ({"project_id": 0, "task_dir": "C:/Dev/T1", "title": "Task"}, TaskInput),
        ({"slot": 0, "name": "Bad"}, LlmSlotInput),
    ],
)
def test_boundary_models_reject_invalid_inputs(
    bad_input: dict[str, object], model_cls: type[BaseModel]
) -> None:
    with pytest.raises(ValidationError):
        model_cls.model_validate(bad_input)


def test_strict_case_insensitive_unique_constraints(tmp_path: Path) -> None:
    repo = HubRepository(tmp_path / "hub.db")
    proj = repo.upsert_project(ProjectInput(folder_path=str(tmp_path / "P1"), title="Alpha"))

    with pytest.raises(sqlite3.IntegrityError):
        repo.upsert_project(ProjectInput(folder_path=str(tmp_path / "P2"), title="alpha"))

    with pytest.raises(sqlite3.IntegrityError):
        repo.upsert_workspace(WorkspaceInput(title="LOCALHOST", host="192.168.0.10"))

    repo.upsert_task(TaskInput(project_id=proj.id, task_dir=str(tmp_path / "P1" / "T1"), title="Audit"))
    with pytest.raises(sqlite3.IntegrityError):
        repo.upsert_task(TaskInput(project_id=proj.id, task_dir=str(tmp_path / "P1" / "T2"), title="audit"))


def test_updated_from_records_host_program_and_calling_function(tmp_path: Path) -> None:
    repo = HubRepository(tmp_path / "hub.db")
    proj = repo.upsert_project(ProjectInput(folder_path=str(tmp_path / "Proj"), title="ProvenanceApp"))
    parts = [p.strip() for p in proj.updated_from.split("|")]
    assert len(parts) == 3
    assert "test_storage.py:test_updated_from_records_host_program_and_calling_function" in parts[2]


def test_soft_remove_restore_and_delete_forever_lifecycle(tmp_path: Path) -> None:
    repo = HubRepository(tmp_path / "hub.db")
    proj = repo.upsert_project(ProjectInput(folder_path=str(tmp_path / "P"), title="LifecycleProj"))
    task = repo.upsert_task(
        TaskInput(
            project_id=proj.id,
            task_dir=str(tmp_path / "P" / "T1"),
            title="Fix Bug",
            item_type=ItemType.ISSUE,
            priority=Priority.HIGH,
        )
    )
    assert isinstance(task.status_at, float) and task.status_at > 0.0
    assert isinstance(task.updated_at, float) and task.updated_at > 0.0

    # Non-status edit preserves status_at while advancing updated_at
    edited = repo.upsert_task(
        TaskInput(
            project_id=proj.id,
            task_dir=str(tmp_path / "P" / "T1"),
            title="Fix Bug",
            description="Updated details only",
            item_type=ItemType.ISSUE,
            priority=Priority.HIGH,
        )
    )
    assert edited.status_at == task.status_at

    assert repo.soft_remove("task", task.id) == 1
    assert repo.list_tasks(project_id=proj.id) == []
    assert len(repo.list_tasks(project_id=proj.id, include_removed=True)) == 1

    assert repo.restore_removed("task", task.id) == 1
    assert len(repo.list_tasks(project_id=proj.id)) == 1

    assert repo.delete_forever("task", task.id) == 1
    assert repo.list_tasks(project_id=proj.id, include_removed=True) == []
    assert repo.restore_removed("task", task.id) == 0

    with repo.connect() as con:
        status, status_at, updated_at = con.execute(
            "SELECT status, status_at, updated_at FROM tasks WHERE id = ?", (task.id,)
        ).fetchone()
        assert status == ItemStatus.DELETED.value
        assert isinstance(status_at, float) and status_at >= task.status_at
        assert isinstance(updated_at, float) and updated_at >= status_at
        # Verify zero is_deleted / deleted_at columns, all *_at columns are REAL, and status_at follows status
        for tbl in ("projects", "workspaces", "tasks", "llms", "settings", "enhancements"):
            info = con.execute(f'PRAGMA table_info("{tbl}")').fetchall()
            cols = [str(r[1]) for r in info]
            assert "is_deleted" not in cols and "deleted_at" not in cols, (tbl, cols)
            for r in info:
                if str(r[1]).endswith("_at"):
                    assert str(r[2]).upper() == "REAL", (tbl, r[1], r[2])
            if "status" in cols:
                assert cols[cols.index("status") + 1] == "status_at", (tbl, cols)

    recreated = repo.upsert_task(TaskInput(project_id=proj.id, task_dir=str(tmp_path / "P" / "T1"), title="Fix Bug"))
    assert recreated.id != task.id and recreated.title == "Fix Bug"


def test_test_isolation_guard_blocks_production_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prod_db = tmp_path / "prod_hub.db"
    monkeypatch.setenv("AI_PRIMER_TEST_ISOLATION", "1")
    repo = HubRepository(prod_db, production_db_path=prod_db)
    with pytest.raises(RuntimeError, match="Test isolation violation"):
        repo.init_schema()


def test_llm_slots_and_settings_roundtrip(tmp_path: Path) -> None:
    repo = HubRepository(tmp_path / "hub.db")
    saved = repo.save_llm_slot(
        LlmSlotInput(slot=1, name="LocalLLM", tier=LlmTier.LOCAL, base_url="http://127.0.0.1:11438/v1", model="Qwen3.8")
    )
    assert saved.slot == 1 and repo.list_llm_slots()[0].model == "Qwen3.8"
    repo.set_setting("cline_mode", "Plan")
    assert repo.get_setting("cline_mode") == "Plan"


def test_legacy_v4_migration_drops_is_deleted_adds_status_at_and_converts_timestamps_to_float(tmp_path: Path) -> None:
    dbp = tmp_path / "legacy_v4.db"
    con = sqlite3.connect(str(dbp))
    con.executescript(
        """
        CREATE TABLE projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT, parent_project_id INTEGER, project_uuid TEXT DEFAULT '',
            folder_path TEXT UNIQUE NOT NULL, title TEXT UNIQUE NOT NULL COLLATE NOCASE, platform TEXT DEFAULT 'Python',
            created_date TEXT DEFAULT '', description TEXT DEFAULT '', target_date TEXT DEFAULT '', actual_date TEXT DEFAULT '',
            status TEXT DEFAULT 'In Progress', brag TEXT DEFAULT 'Green', comments TEXT DEFAULT '', config_json TEXT DEFAULT '{}',
            is_test_locked INTEGER DEFAULT 0, warnings_json TEXT DEFAULT '[]',
            is_deleted INTEGER DEFAULT 0, deleted_at TEXT DEFAULT '',
            updated_by TEXT DEFAULT 'u', updated_from TEXT DEFAULT 'h', updated_at TEXT DEFAULT '2026-12-30T10:00:00'
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT DEFAULT '', updated_by TEXT DEFAULT '', updated_from TEXT DEFAULT '', updated_at TEXT DEFAULT '2026-12-30T10:00:00');
        INSERT INTO settings(key, value) VALUES('schema_version', '4');
        INSERT INTO projects(folder_path, title, status, is_deleted, deleted_at, updated_at)
            VALUES('C:/Tmp/Active', 'ActiveProj', 'In Progress', 0, '', '2026-12-30T10:00:00');
        INSERT INTO projects(folder_path, title, status, is_deleted, deleted_at, updated_at)
            VALUES('C:/Tmp/Gone', 'GoneProj', 'In Progress', 1, '2026-12-30T12:00:00', '2026-12-30T12:00:00');
        """
    )
    con.commit()
    con.close()

    repo = HubRepository(dbp)
    active = repo.list_projects(include_removed=True)
    assert [p.title for p in active] == ["ActiveProj"]
    assert isinstance(active[0].status_at, float) and active[0].status_at > 0.0
    assert isinstance(active[0].updated_at, float) and active[0].updated_at > 0.0

    with repo.connect() as con2:
        cols = [str(r[1]) for r in con2.execute("PRAGMA table_info(projects)").fetchall()]
        assert "is_deleted" not in cols and "deleted_at" not in cols
        assert cols[cols.index("status") + 1] == "status_at"
        st, st_at, upd_at = con2.execute(
            "SELECT status, status_at, updated_at FROM projects WHERE title = 'GoneProj'"
        ).fetchone()
        assert st == "Deleted" and isinstance(st_at, float) and st_at > 0.0 and isinstance(upd_at, float)


def test_task_cline_session_blob_roundtrip_and_clear(tmp_path: Path) -> None:
    from storage import (
        clear_task_cline_session_blob,
        get_task_by_id,
        load_task_cline_session_blob,
        save_task_cline_session_blob,
        upsert_project,
        upsert_task,
    )

    dbp = tmp_path / "hub.db"
    pdir = tmp_path / "ProjA"
    tdir = pdir / "Tasks" / "T1"
    upsert_project(str(pdir), "ProjA", "Python", db_path=dbp)
    t_rec = upsert_task(str(pdir), str(tdir), "T1", "Python", db_path=dbp)
    tid = int(t_rec["id"])
    payload = {
        "schema_version": 2,
        "session_id": "sess_db_001",
        "message_count": 2,
        "file_contents": {
            "sess_db_001.json": '{"session_id":"sess_db_001"}',
            "sess_db_001.messages.json": '[{"role":"user","content":"Hi"},{"role":"assistant","content":"Hello"}]',
        },
    }
    assert save_task_cline_session_blob(task_id=tid, session_id="sess_db_001", payload=payload, db_path=dbp) is True
    loaded = load_task_cline_session_blob(task_id=tid, db_path=dbp)
    assert loaded is not None and loaded["session_id"] == "sess_db_001"
    assert "sess_db_001.messages.json" in (loaded.get("file_contents") or {})
    # Public task queries must never expose raw bytes in cline_session_blob
    t_pub = get_task_by_id(tid, db_path=dbp)
    assert t_pub is not None and "cline_session_blob" not in t_pub and t_pub.get("has_cline_session_blob") is True
    assert clear_task_cline_session_blob(task_id=tid, db_path=dbp) is True
    assert load_task_cline_session_blob(task_id=tid, db_path=dbp) is None


