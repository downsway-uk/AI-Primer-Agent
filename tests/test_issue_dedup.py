"""Parametrized tests for tolerant auto-issue deduplication and project issue cleanup."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import storage as db
import workspace as bk


@pytest.mark.parametrize(
    ("src_a", "err_a", "src_b", "err_b"),
    [
        (
            "auto_route_failure",
            "secret in tool output (credential assignment) kept private (timed out)",
            "auto_route_failure",
            "available server task (timed out)",
        ),
        (
            "auto_route_failure",
            "available server task (timed out)",
            "auto_route_failure",
            "Upstream silent for 300s (budget=300s, cold_load=False)",
        ),
        (
            "auto_route_failure",
            "available server task ([WinError 10054] An existing connection was forcibly closed by the remote host)",
            "auto_route_failure",
            "context-escalated task (context ~45,629 tok) ([WinError 10054] An existing connection..",
        ),
        (
            "cline_console_error",
            "Error: Response stream ended without a finish reason. █",
            "cline_console_error",
            "Error: Response stream ended without a finish reason.",
        ),
        (
            "task_failed",
            "WP-CLI failed with exit 1 while updating plugin alpha at 2027-01-01T12:10:00Z",
            "task_failed",
            "WP-CLI command failed (exit 1) when updating plugin beta at 2027-01-01T14:25:12Z",
        ),
        (
            "error",
            "SQLite database is locked while writing project task record",
            "error",
            "SQLite database locked when writing project task records",
        ),
    ],
)
def test_tolerant_signatures_match_same_underlying_issue(
    src_a: str, err_a: str, src_b: str, err_b: str,
) -> None:
    sig_a = bk.extract_issue_signature(err_a, source=src_a)
    sig_b = bk.extract_issue_signature(err_b, source=src_b)
    res = bk.compare_issue_signatures(sig_a, sig_b)
    assert res.matched is True, (sig_a, sig_b, res)


@pytest.mark.parametrize(
    ("src_a", "err_a", "src_b", "err_b"),
    [
        (
            "auto_route_failure",
            "available server task (timed out)",
            "auto_route_failure",
            "available server task ([WinError 10054] An existing connection was forcibly closed by the remote host)",
        ),
        (
            "auto_route_failure",
            "LLM 2 HTTP 401: Unauthorized invalid api key",
            "auto_route_failure",
            "LLM 2 HTTP 500: Internal Server Error",
        ),
        (
            "task_failed",
            "WP-CLI failed with exit 1 while updating plugin",
            "task_failed",
            "WP-CLI failed with exit 2 while updating plugin",
        ),
        (
            "error",
            "Disk space critically low on volume C",
            "error",
            "TLS certificate verify failed for upstream endpoint",
        ),
    ],
)
def test_tolerant_signatures_do_not_false_merge_distinct_issues(
    src_a: str, err_a: str, src_b: str, err_b: str,
) -> None:
    sig_a = bk.extract_issue_signature(err_a, source=src_a)
    sig_b = bk.extract_issue_signature(err_b, source=src_b)
    res = bk.compare_issue_signatures(sig_a, sig_b)
    assert res.matched is False, (sig_a, sig_b, res)


def test_record_auto_issue_deduplicates_open_and_reopens_after_fix(tmp_path: Path) -> None:
    proj_dir = tmp_path / "SampleProj"
    proj_dir.mkdir(parents=True)
    db_path = tmp_path / "Data" / "hub.db"
    log_dir = tmp_path / "Logs"
    db.init_db(db_path)

    r1 = bk.record_auto_issue(
        project_dir=proj_dir,
        error_message="Error: Response stream ended without a finish reason. █",
        source="cline_console_error",
        project_name="SampleProj",
        db_path=db_path,
        log_dir=log_dir,
        mirror_to_admin_root=False,
    )
    assert r1["ok"] and r1["created"] is True and r1["is_duplicate"] is False and r1["occurrence_count"] == 1
    assert "█" not in r1["title"]

    r2 = bk.record_auto_issue(
        project_dir=proj_dir,
        error_message="Response stream ended without a finish reason.",
        source="cline_console_error",
        project_name="SampleProj",
        db_path=db_path,
        log_dir=log_dir,
        mirror_to_admin_root=False,
    )
    assert r2["ok"] and r2["created"] is False and r2["is_duplicate"] is True
    assert r2["issue_id"] == r1["issue_id"] and r2["occurrence_count"] == 2
    assert "## Recurrence History" in Path(r1["md_path"]).read_text(encoding="utf-8")
    doc = json.loads(Path(r1["json_path"]).read_text(encoding="utf-8"))
    assert doc["occurrence_count"] == 2 and len(doc["occurrences"]) == 2

    r3 = bk.record_auto_issue(
        project_dir=proj_dir,
        error_message="LLM 2 HTTP 500: out of memory allocating KV cache",
        source="cline_console_error",
        project_name="SampleProj",
        db_path=db_path,
        log_dir=log_dir,
        mirror_to_admin_root=False,
    )
    assert r3["ok"] and r3["created"] is True and r3["issue_id"] != r1["issue_id"]

    db.update_task_fields(int(r1["issue_id"]), {"status": "Closed"}, db_path=db_path)
    r4 = bk.record_auto_issue(
        project_dir=proj_dir,
        error_message="Error: Response stream ended without a finish reason.",
        source="cline_console_error",
        project_name="SampleProj",
        db_path=db_path,
        log_dir=log_dir,
        mirror_to_admin_root=False,
    )
    assert r4["ok"] and r4["created"] is True and r4["issue_id"] not in (r1["issue_id"], r3["issue_id"])


def test_deduplicate_project_issues_consolidates_existing_duplicates(tmp_path: Path) -> None:
    proj_dir = tmp_path / "LegacyProj"
    proj_dir.mkdir(parents=True)
    db_path = tmp_path / "Data" / "hub.db"
    log_dir = tmp_path / "Logs"
    db.init_db(db_path)

    a1 = bk.record_auto_issue(
        project_dir=proj_dir, error_message="secret in tool output (credential assignment) kept private (timed out)",
        source="auto_route_failure", project_name="LegacyProj", db_path=db_path, log_dir=log_dir,
        mirror_to_admin_root=False, allow_duplicate=True,
    )
    a2 = bk.record_auto_issue(
        project_dir=proj_dir, error_message="available server task (timed out)",
        source="auto_route_failure", project_name="LegacyProj", db_path=db_path, log_dir=log_dir,
        mirror_to_admin_root=False, allow_duplicate=True,
    )
    b1 = bk.record_auto_issue(
        project_dir=proj_dir, error_message="available server task ([WinError 10054] An existing connection was forcibly closed)",
        source="auto_route_failure", project_name="LegacyProj", db_path=db_path, log_dir=log_dir,
        mirror_to_admin_root=False, allow_duplicate=True,
    )
    b2 = bk.record_auto_issue(
        project_dir=proj_dir, error_message="context-escalated task (context ~45,629 tok) ([WinError 10054] An existing connection..)",
        source="auto_route_failure", project_name="LegacyProj", db_path=db_path, log_dir=log_dir,
        mirror_to_admin_root=False, allow_duplicate=True,
    )

    dry = bk.deduplicate_project_issues(db_path=db_path, dry_run=True)
    assert dry["ok"] and dry["total_before"] == 4 and dry["total_after"] == 2 and dry["merged_count"] == 0

    real = bk.deduplicate_project_issues(db_path=db_path, dry_run=False)
    assert real["ok"] and real["total_before"] == 4 and real["total_after"] == 2 and real["merged_count"] == 2
    assert set(real["merged_ids"]) == {a2["issue_id"], b2["issue_id"]}
    assert not Path(a2["issue_dir"]).exists() and not Path(b2["issue_dir"]).exists()
    assert Path(a1["issue_dir"]).is_dir() and Path(b1["issue_dir"]).is_dir()
    assert "## Recurrence History" in Path(a1["md_path"]).read_text(encoding="utf-8")
