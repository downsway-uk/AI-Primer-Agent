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
    assert len(workspaces) == 1 and workspaces[0].title == "localhost"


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

    assert repo.soft_remove("task", task.id) == 1
    assert repo.list_tasks(project_id=proj.id) == []
    assert len(repo.list_tasks(project_id=proj.id, include_removed=True)) == 1

    assert repo.restore_removed("task", task.id) == 1
    assert len(repo.list_tasks(project_id=proj.id)) == 1

    assert repo.delete_forever("task", task.id) == 1
    assert repo.list_tasks(project_id=proj.id, include_removed=True) == []
    assert repo.restore_removed("task", task.id) == 0

    with repo.connect() as con:
        status, is_del = con.execute("SELECT status, is_deleted FROM tasks WHERE id = ?", (task.id,)).fetchone()
        assert status == ItemStatus.DELETED.value and int(is_del) == 1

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
