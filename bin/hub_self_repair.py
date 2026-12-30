"""Self-Diagnosis, Permission-Gated Self-Repair & Auto-Regression Pack Engine + MCP Server."""

from __future__ import annotations

import ast
import datetime as _dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import hub_logger as hlog
import hub_paths as _hp
import hub_vault as vault

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_STACK_FILE_RE = re.compile(r'File\s+"([^"]+\.py)",\s+line\s+(\d+)')
_BIN_PY_RE = re.compile(r"\b(hub_[a-z0-9_]+\.py|dev_hub\.py|sysadmin_backend\.py|build_exe\.ps1)\b", re.I)

LEARNED_REGRESSIONS_REL = Path("Data") / "self_repair_regressions.json"

READONLY_MCP_TOOLS: tuple[str, ...] = (
    "self_repair_list_issues",
    "self_repair_inspect_issue",
    "self_repair_diagnose_environment",
)

_ALLOWED_CALLABLE_PREFIXES: tuple[str, ...] = (
    "hub_backend.",
    "hub_embedded_cline.",
    "hub_paths.",
    "hub_portable_llm.",
    "hub_auto_router.",
    "hub_skills.",
    "hub_logger.",
    "hub_vault.",
    "hub_db.",
    "hub_self_repair.",
)
_BLOCKED_CALLABLE_TOKENS: tuple[str, ...] = (
    "delete", "remove", "purge", "drop", "exec", "eval", "spawn", "start_",
    "stop_", "kill", "write", "save", "upsert", "set_", "rebuild", "register_",
    "sync_", "install", "uninstall", "run_remote", "subprocess", "system",
)


def _resolve_roots(app_root: Path | None = None) -> tuple[Path, Path]:
    if app_root is not None:
        wr = Path(app_root).resolve()
        ir = _hp.get_install_root() if _hp.is_shortcut_work_root(wr) else wr
        return wr, ir
    env_root = os.environ.get("AI_PRIMER_APP_ROOT", "").strip()
    if env_root:
        wr = Path(env_root).resolve()
        ir = _hp.get_install_root() if _hp.is_shortcut_work_root(wr) else wr
        return wr, ir
    return _hp.get_app_root(), _hp.get_install_root()


def _is_source_editable(install_root: Path) -> bool:
    return (install_root / "bin" / "dev_hub.py").is_file() and (install_root / "Scripts" / "build_exe.ps1").is_file()


def _golden_cases_path(install_root: Path) -> Path:
    src = install_root / "bin" / "regression_cases.json"
    if src.is_file():
        return src
    bundled = _hp.get_bundle_root() / "bin" / "regression_cases.json"
    if bundled.is_file():
        return bundled
    return _hp.get_bin_dir() / "regression_cases.json"


def _learned_cases_paths(work_root: Path, install_root: Path) -> list[Path]:
    paths: list[Path] = []
    for base in (install_root, work_root):
        p = base / LEARNED_REGRESSIONS_REL
        if p not in paths:
            paths.append(p)
    return paths


def _read_cases_file(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = doc.get("cases", []) if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
        return [dict(c) for c in rows if isinstance(c, dict) and str(c.get("id") or "").strip()]
    except Exception:
        return []


def load_all_regression_cases(
    *,
    app_root: Path | None = None,
    include_golden: bool = True,
    include_learned: bool = True,
) -> list[dict[str, Any]]:
    """Load golden cases (bin/regression_cases.json) + learned self-repair cases."""
    work_root, install_root = _resolve_roots(app_root)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    sources: list[tuple[str, Path]] = []
    if include_golden:
        sources.append(("golden", _golden_cases_path(install_root)))
    if include_learned:
        for lp in _learned_cases_paths(work_root, install_root):
            sources.append(("learned", lp))
    for origin, path in sources:
        for c in _read_cases_file(path):
            cid = str(c.get("id") or "").strip()
            if not cid or cid in seen:
                continue
            seen.add(cid)
            rec = dict(c)
            rec.setdefault("_origin", origin)
            rec.setdefault("_source_path", str(path))
            out.append(rec)
    return out


def _as_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, (list, tuple)):
        return [str(x) for x in val if str(x)]
    s = str(val)
    return [s] if s else []


def _default_eval_slots() -> list[dict[str, Any]]:
    return [
        {"slot": 1, "name": "Local Workstation", "tier": "Local", "provider": "lmstudio", "model": "local-8b", "enabled": 1, "context_window": 32768},
        {"slot": 2, "name": "Dell-XEON", "tier": "LAN", "provider": "ollama", "model": "lan-32b", "enabled": 1, "context_window": 32768},
        {"slot": 3, "name": "Cloud Frontier", "tier": "Cloud", "provider": "gemini", "model": "gemini-2.5-pro", "enabled": 1, "context_window": 1000000},
    ]


def _resolve_whitelisted_callable(target: str):
    t = str(target or "").strip()
    if not any(t.startswith(p) for p in _ALLOWED_CALLABLE_PREFIXES):
        raise ValueError(f"Callable '{t}' is outside whitelisted hub_* modules")
    mod_name, _, fn_name = t.partition(".")
    if not fn_name or "." in fn_name or fn_name.startswith("_"):
        raise ValueError(f"Callable '{t}' must reference a public top-level function")
    low = fn_name.lower()
    if any(tok in low for tok in _BLOCKED_CALLABLE_TOKENS):
        raise ValueError(f"Callable '{t}' is not permitted in read-only declarative regression assertions")
    mod = __import__(mod_name)
    fn = getattr(mod, fn_name, None)
    if not callable(fn):
        raise ValueError(f"Callable '{t}' not found")
    return fn


def _eval_golden_kind(kind: str, cid: str, case: dict[str, Any]) -> tuple[str, str] | None:
    import hub_backend as bk

    if kind == "auto_select":
        prompt = str(case.get("prompt") or "")
        rep = case.get("prompt_repeat")
        if isinstance(rep, list) and len(rep) == 2:
            prompt = str(rep[0]) * int(rep[1])
        states = {int(k): (str(v), "") for k, v in (case.get("slot_states") or {}).items()}
        raw_ctx = case.get("live_ctx_map")
        ctx_map = {int(k): int(v) for k, v in raw_ctx.items()} if isinstance(raw_ctx, dict) else None
        min_ctx = (max(1, len(prompt) // 4) + (2500 if len(prompt) > 200 else 0)) if (case.get("is_cline") and ctx_map) else 0
        chosen, reason = bk.select_auto_llm(
            prompt, _default_eval_slots(), states,
            allow_local_classifier=False, min_context_tokens=min_ctx, live_ctx_map=ctx_map,
        )
        got_slot = int(chosen["slot"]) if isinstance(chosen, dict) and chosen.get("slot") is not None else None
        exp_slot = int(case["expected_slot"]) if case.get("expected_slot") is not None else None
        return ("Pass", f"{cid}: slot={got_slot}") if got_slot == exp_slot else ("Fail", f"{cid}: expected {exp_slot}, got {got_slot} ({reason})")

    if kind == "sanitize_alias":
        got, exp = bk.sanitize_alias(str(case.get("input") or "")), str(case.get("expected") or "")
        return ("Pass", f"{cid}: '{got}'") if got == exp else ("Fail", f"{cid}: expected '{exp}', got '{got}'")

    if kind == "format_cli_error":
        llm_ctx = case.get("llm") or {"name": "Dell-XEON", "provider": "ollama", "base_url": "http://192.168.0.16:11434"}
        got = bk.format_cli_error(str(case.get("raw") or ""), llm=llm_ctx)
        for needle in _as_list(case.get("must_contain")):
            if needle not in got:
                return "Fail", f"{cid}: missing '{needle}'"
        for bad in _as_list(case.get("must_not_contain")):
            if bad in got:
                return "Fail", f"{cid}: leaked '{bad}'"
        return "Pass", f"{cid}: error format ok"

    if kind == "sanitize_text":
        got = hlog.sanitize_text(str(case.get("input") or ""))
        for needle in _as_list(case.get("must_contain")):
            if needle not in got:
                return "Fail", f"{cid}: missing '{needle}'"
        for bad in _as_list(case.get("must_not_contain")):
            if bad in got:
                return "Fail", f"{cid}: leaked '{bad}'"
        return "Pass", f"{cid}: redaction ok"

    if kind == "prompt_intent":
        act, why = bk.classify_prompt_intent(str(case.get("prompt") or ""))
        if act != bool(case.get("expected_actionable")):
            return "Fail", f"{cid}: expected actionable={bool(case.get('expected_actionable'))}, got {act} ({why})"
        cap = bk.format_llm_response_caption(
            "Cline", slot={"slot": 1, "name": "Local Workstation", "model": "local-8b"}, is_actionable=act, mode="Plan",
        )
        for needle in _as_list(case.get("expect_caption_contains")):
            if needle not in cap:
                return "Fail", f"{cid}: caption missing '{needle}'"
        return "Pass", f"{cid}: actionable={act}"
    return None


def evaluate_regression_case(case: dict[str, Any], *, app_root: Path | None = None) -> tuple[str, str]:
    """Execute one declarative regression case safely and return ('Pass'|'Fail'|'N/A', detail)."""
    import hub_backend as bk
    import hub_db as db

    _work_root, install_root = _resolve_roots(app_root)
    cid = str(case.get("id") or "unnamed")
    kind = str(case.get("kind") or "").strip().lower()
    try:
        golden_res = _eval_golden_kind(kind, cid, case)
        if golden_res is not None:
            return golden_res

        if kind == "regex_file_assert":
            rel = str(case.get("path") or "").strip()
            if not rel:
                return "Fail", f"{cid}: missing 'path'"
            target = (install_root / rel).resolve()
            try:
                target.relative_to(install_root.resolve())
            except ValueError:
                return "Fail", f"{cid}: path escapes install_root"
            if not target.is_file():
                return ("N/A", f"{cid}: '{rel}' absent in frozen build") if not _is_source_editable(install_root) else ("Fail", f"{cid}: not found {rel}")
            txt = target.read_text(encoding="utf-8", errors="replace")
            for pat in _as_list(case.get("must_match")):
                if not re.search(pat, txt, re.M | re.S):
                    return "Fail", f"{cid}: pattern not found in {rel}: {pat[:80]}"
            for pat in _as_list(case.get("must_not_match")):
                if re.search(pat, txt, re.M | re.S):
                    return "Fail", f"{cid}: forbidden pattern matched in {rel}: {pat[:80]}"
            return "Pass", f"{cid}: regex ok ({rel})"

        if kind == "ast_syntax":
            rel = str(case.get("path") or "").strip()
            if rel:
                target = (install_root / rel).resolve()
                if not target.is_file():
                    return ("N/A", f"{cid}: '{rel}' absent in frozen build") if not _is_source_editable(install_root) else ("Fail", f"{cid}: not found {rel}")
                ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
                return "Pass", f"{cid}: AST ok ({rel})"
            py_files = sorted((install_root / "bin").glob("*.py"))
            if not py_files:
                return "N/A", f"{cid}: no .py files in frozen build"
            for pf in py_files:
                ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
            return "Pass", f"{cid}: {len(py_files)} Python files AST ok"

        if kind == "callable_assert":
            fn = _resolve_whitelisted_callable(str(case.get("callable") or ""))
            got = fn(*list(case.get("args") or []), **dict(case.get("kwargs") or {}))
            got_s = str(got)
            if "expected" in case and got != case["expected"]:
                return "Fail", f"{cid}: expected {case['expected']!r}, got {got!r}"
            if "expected_bool" in case and bool(got) != bool(case["expected_bool"]):
                return "Fail", f"{cid}: expected bool {bool(case['expected_bool'])}, got {got!r}"
            for needle in _as_list(case.get("must_contain")):
                if needle not in got_s:
                    return "Fail", f"{cid}: missing '{needle}'"
            for bad in _as_list(case.get("must_not_contain")):
                if bad in got_s:
                    return "Fail", f"{cid}: leaked '{bad}'"
            return "Pass", f"{cid}: callable assertion ok"

        if kind == "issue_redaction":
            with tempfile.TemporaryDirectory(prefix="sr_issue_") as td:
                tp = Path(td)
                pdir = tp / "ProjA"
                pdir.mkdir(parents=True, exist_ok=True)
                res = bk.record_auto_issue(
                    project_dir=pdir,
                    error_message=str(case.get("error_detail") or "Bearer secret_tok_999 failed"),
                    source=str(case.get("source") or "self_repair_test"),
                    project_name="ProjA",
                    db_path=tp / "Data" / "hub.db", log_dir=tp / "Logs", mirror_to_admin_root=False,
                )
                md = Path(res["md_path"]).read_text(encoding="utf-8")
                for bad in _as_list(case.get("must_not_contain") or ["secret_tok_999"]):
                    if bad in md:
                        return "Fail", f"{cid}: secret '{bad}' leaked in Issue task.md"
                rec_type = str((res.get("record") or {}).get("item_type") or "")
                if rec_type != "Issue":
                    return "Fail", f"{cid}: item_type={rec_type!r}"
            return "Pass", f"{cid}: auto-issue persistence & redaction ok"

        if kind == "db_integrity":
            with tempfile.TemporaryDirectory(prefix="sr_db_") as td:
                dbp = Path(td) / "hub.db"
                db.init_db(dbp)
                con = sqlite3.connect(str(dbp))
                try:
                    chk = con.execute("PRAGMA integrity_check").fetchone()
                    ok = bool(chk and str(chk[0]).lower() == "ok")
                finally:
                    con.close()
                return ("Pass", f"{cid}: SQLite ok") if ok else ("Fail", f"{cid}: integrity_check={chk}")

        return "Fail", f"{cid}: unsupported regression case kind '{kind}'"
    except Exception as ex:
        return "Fail", f"{cid}: {type(ex).__name__}: {ex}"


def run_declarative_regression_cases(
    *,
    app_root: Path | None = None,
    include_golden: bool = True,
    include_learned: bool = True,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Execute golden + learned regression cases and return structured counts + failures."""
    cases = load_all_regression_cases(app_root=app_root, include_golden=include_golden, include_learned=include_learned)
    if case_id:
        cases = [c for c in cases if str(c.get("id") or "") == str(case_id).strip()]
    results: list[dict[str, Any]] = []
    passed = failed = na = 0
    for c in cases:
        v, detail = evaluate_regression_case(c, app_root=app_root)
        if v == "Pass":
            passed += 1
        elif v == "N/A":
            na += 1
        else:
            failed += 1
        results.append({
            "id": str(c.get("id") or ""), "kind": str(c.get("kind") or ""),
            "origin": str(c.get("_origin") or ""), "issue_id": str(c.get("issue_id") or ""),
            "verdict": v, "detail": detail,
        })
    return {
        "total": len(cases), "passed": passed, "na": na, "failed": failed,
        "failures": [r for r in results if r["verdict"] == "Fail"], "results": results,
    }


def _upsert_case_into_file(path: Path, case_obj: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            doc = {"version": 1, "cases": []}
    else:
        doc = {"version": 1, "cases": []}
    if not isinstance(doc, dict):
        doc = {"version": 1, "cases": list(doc) if isinstance(doc, list) else []}
    cases = [c for c in (doc.get("cases") or []) if isinstance(c, dict)]
    cid = str(case_obj["id"])
    for idx, existing in enumerate(cases):
        if str(existing.get("id") or "") == cid:
            cases[idx] = case_obj
            break
    else:
        cases.append(case_obj)
    doc["version"] = int(doc.get("version") or 1)
    doc["cases"] = cases
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def add_regression_case(
    *,
    case_id: str,
    kind: str,
    spec: dict[str, Any],
    issue_id: str = "",
    title: str = "",
    target: str = "auto",
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Validate, secret-scrub, live-execute, and persist a new regression case for a fixed error."""
    cid = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(case_id or "").strip()).strip("_")
    k = str(kind or "").strip().lower()
    if not cid or not k:
        return {"ok": False, "error": "Both case_id and kind are required"}

    work_root, install_root = _resolve_roots(app_root)
    clean_spec = hlog.sanitize_value(dict(spec or {}))
    if not isinstance(clean_spec, dict):
        clean_spec = {}
    case_obj: dict[str, Any] = {
        "id": cid, "kind": k,
        "title": vault.redact_secrets(str(title or cid).strip()),
        "issue_id": str(issue_id or "").strip(),
        "added_at": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    for key, val in clean_spec.items():
        if key not in ("id", "kind", "_origin", "_source_path"):
            case_obj[key] = val

    # Mandatory proof: execute BEFORE writing; refuse to save a failing/broken regression test
    verdict, detail = evaluate_regression_case(case_obj, app_root=work_root)
    if verdict == "Fail":
        return {"ok": False, "verdict": verdict, "detail": detail, "error": f"Regression case failed validation: {detail}"}

    written: list[str] = []
    tgt = str(target or "auto").strip().lower()
    if tgt in ("auto", "learned", "both"):
        lp = work_root / LEARNED_REGRESSIONS_REL
        _upsert_case_into_file(lp, case_obj)
        written.append(str(lp))
        if install_root != work_root:
            ip = install_root / LEARNED_REGRESSIONS_REL
            _upsert_case_into_file(ip, case_obj)
            written.append(str(ip))
    if tgt in ("golden", "both") or (tgt == "auto" and _is_source_editable(install_root)):
        gp = install_root / "bin" / "regression_cases.json"
        if gp.is_file():
            _upsert_case_into_file(gp, case_obj)
            written.append(str(gp))
    try:
        hlog.log_event(
            "self_repair", "regression_case_added", "ok",
            {"case_id": cid, "kind": k, "issue_id": str(issue_id or ""), "verdict": verdict, "written": written},
            log_dir=_hp.get_logs_dir(work_root),
        )
    except Exception:
        pass
    return {"ok": True, "case_id": cid, "verdict": verdict, "detail": detail, "written_paths": written}


def _collect_db_paths(work_root: Path, install_root: Path) -> list[Path]:
    out: list[Path] = []
    for base in (install_root, work_root):
        p = base / "Data" / "hub.db"
        if p.is_file() and p not in out:
            out.append(p)
    return out


def list_issues(*, app_root: Path | None = None, status: str = "Open", limit: int = 30) -> list[dict[str, Any]]:
    """List Issue and Error Report rows across install_root and work_root databases."""
    import hub_db as db

    work_root, install_root = _resolve_roots(app_root)
    want_status = str(status or "").strip().lower()
    seen: set[str] = set()
    rows_out: list[dict[str, Any]] = []
    for dbp in _collect_db_paths(work_root, install_root):
        try:
            tasks = db.list_tasks(db_path=dbp)
        except Exception:
            continue
        for t in tasks:
            it = str(t.get("item_type") or "").strip()
            if it not in ("Issue", "Error Report"):
                continue
            st = str(t.get("status") or "Open").strip()
            if want_status and want_status != "all" and st.lower() != want_status:
                continue
            tdir = str(t.get("task_dir") or "").strip()
            dedup_key = tdir.lower() if tdir else f"{str(t.get('project_folder') or '').lower()}|{str(t.get('title') or '').lower()}"
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            rows_out.append({
                "id": t.get("id"), "item_type": it,
                "title": vault.redact_secrets(str(t.get("title") or "")),
                "status": st, "priority": str(t.get("priority") or "High"),
                "project_name": str(t.get("project_name") or ""),
                "project_folder": str(t.get("project_folder") or ""),
                "task_dir": tdir, "created_at": str(t.get("created_at") or ""),
                "actual_date": str(t.get("actual_date") or ""), "db_path": str(dbp),
            })
            if len(rows_out) >= max(1, int(limit or 30)):
                return rows_out
    return rows_out


def _find_issue(issue_ref: str, *, app_root: Path | None = None) -> dict[str, Any] | None:
    ref = str(issue_ref or "").strip()
    if not ref:
        return None
    all_rows = list_issues(app_root=app_root, status="all", limit=200)
    for r in all_rows:
        if r.get("task_dir"):
            try:
                if Path(r["task_dir"]).resolve() == Path(ref).resolve():
                    return r
            except Exception:
                pass
    if ref.isdigit():
        nid = int(ref)
        for r in all_rows:
            if r.get("id") == nid:
                return r
    low = ref.lower()
    for r in all_rows:
        if low in str(r.get("title") or "").lower() or low in str(r.get("task_dir") or "").lower():
            return r
    p = Path(ref)
    if p.is_dir() and ((p / "task.md").is_file() or (p / "task.json").is_file()):
        return {"id": None, "item_type": "Issue", "title": p.name, "status": "Open", "task_dir": str(p), "project_folder": str(p.parent.parent)}
    return None


def _tail_sanitized_logs(log_dir: Path, max_lines: int = 80) -> list[str]:
    if not log_dir.is_dir():
        return []
    logs = sorted(log_dir.glob("cline_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not logs:
        logs = sorted(log_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not logs:
        return []
    try:
        lines = logs[0].read_text(encoding="utf-8", errors="replace").splitlines()
        tail = lines[-max(10, min(300, int(max_lines or 80))):]
        return [vault.redact_secrets(hlog.sanitize_text(ln)) for ln in tail]
    except Exception:
        return []


def inspect_issue(issue_ref: str, *, app_root: Path | None = None, tail_log_lines: int = 80) -> dict[str, Any]:
    """Return full sanitized diagnostic bundle for an Issue (task.md, task.json, logs, stack hints, mode)."""
    work_root, install_root = _resolve_roots(app_root)
    rec = _find_issue(issue_ref, app_root=work_root)
    if not rec:
        return {"ok": False, "error": f"Issue not found: {issue_ref}"}
    tdir = Path(rec["task_dir"]) if rec.get("task_dir") else None
    md_text = vault.redact_secrets((tdir / "task.md").read_text(encoding="utf-8", errors="replace")) if (tdir and (tdir / "task.md").is_file()) else ""
    json_doc: dict[str, Any] = {}
    if tdir and (tdir / "task.json").is_file():
        try:
            json_doc = hlog.sanitize_value(json.loads((tdir / "task.json").read_text(encoding="utf-8-sig")))
        except Exception:
            json_doc = {}
    issue_logs = _tail_sanitized_logs(tdir / "Logs", tail_log_lines) if tdir else []
    proj_dir = Path(rec["project_folder"]) if rec.get("project_folder") else work_root
    proj_logs = _tail_sanitized_logs(proj_dir / "Logs", min(tail_log_lines, 60))
    combined = md_text + "\n" + "\n".join(issue_logs) + "\n" + "\n".join(proj_logs)
    return {
        "ok": True, "issue": rec,
        "workspace_mode": "source_editable" if _is_source_editable(install_root) else "frozen_runtime",
        "install_root": str(install_root), "work_root": str(work_root),
        "task_md": md_text[:12000], "task_json": json_doc,
        "stack_hints": [f"{Path(f).name}:{ln}" for f, ln in _STACK_FILE_RE.findall(combined)][:12],
        "mentioned_source_files": sorted({m.group(1) for m in _BIN_PY_RE.finditer(combined)}),
        "issue_log_tail": issue_logs, "project_log_tail": proj_logs,
    }


def diagnose_environment(*, app_root: Path | None = None) -> dict[str, Any]:
    """Run a fast, read-only health check across DB, LLM slots, LocalLLM, Cline, Logs & Regression Packs."""
    import hub_db as db
    import hub_portable_llm as pllm

    work_root, install_root = _resolve_roots(app_root)
    db_path = work_root / "Data" / "hub.db"
    db_ok, db_msg = False, "missing"
    if db_path.is_file():
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                chk = con.execute("PRAGMA integrity_check").fetchone()
                db_ok = bool(chk and str(chk[0]).lower() == "ok")
                db_msg = str(chk[0]) if chk else "unknown"
            finally:
                con.close()
        except Exception as ex:
            db_msg = str(ex)
    slots: list[dict[str, Any]] = []
    try:
        slots = [
            {k: s.get(k) for k in ("slot", "name", "tier", "provider", "model", "enabled", "base_url")}
            for s in db.get_llm_slots(db_path=db_path)
        ]
    except Exception:
        pass
    try:
        pllm_info: dict[str, Any] = {"dir": str(pllm.portable_llm_dir(work_root)), "models_count": len(pllm.list_local_models(work_root))}
    except Exception as ex:
        pllm_info = {"error": str(ex)}
    golden_n = len(load_all_regression_cases(app_root=work_root, include_golden=True, include_learned=False))
    learned_n = len(load_all_regression_cases(app_root=work_root, include_golden=False, include_learned=True))
    recent_errs = [
        ln for ln in _tail_sanitized_logs(_hp.get_logs_dir(work_root), 120)
        if any(tok in ln.lower() for tok in ("error", "fail", "exception", "traceback", "auto_issue_created"))
    ][-20:]
    return {
        "ok": True,
        "workspace_mode": "source_editable" if _is_source_editable(install_root) else "frozen_runtime",
        "work_root": str(work_root), "install_root": str(install_root),
        "is_shortcut_workspace": _hp.is_shortcut_work_root(work_root),
        "python_exe": _hp.find_portable_python(work_root), "node_exe": _hp.find_portable_node(work_root),
        "cline_data_dir": str(_hp.get_portable_cline_data_dir(work_root)),
        "sqlite_integrity": {"ok": db_ok, "detail": db_msg, "db_path": str(db_path)},
        "llm_slots": slots, "local_llm": pllm_info,
        "open_issues_count": len(list_issues(app_root=work_root, status="Open", limit=100)),
        "regression_packs": {"golden_cases": golden_n, "learned_cases": learned_n},
        "recent_error_log_lines": recent_errs,
    }


def propose_fix(
    *,
    issue_ref: str,
    root_cause: str,
    remedial_plan: str,
    files_to_change: list[str] | None = None,
    proposed_regression_case: dict[str, Any] | None = None,
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Write an auditable, secret-scrubbed repair proposal into the Issue folder for Admin approval."""
    work_root, install_root = _resolve_roots(app_root)
    rec = _find_issue(issue_ref, app_root=work_root)
    if not rec or not rec.get("task_dir"):
        return {"ok": False, "error": f"Issue folder not found for '{issue_ref}'"}
    tdir = Path(rec["task_dir"])
    tdir.mkdir(parents=True, exist_ok=True)
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    payload = hlog.sanitize_value({
        "proposed_at": now_iso,
        "status": "Awaiting System Administrator Approval",
        "workspace_mode": "source_editable" if _is_source_editable(install_root) else "frozen_runtime",
        "issue_id": rec.get("id"), "title": rec.get("title"),
        "root_cause": vault.redact_secrets(str(root_cause or "").strip()),
        "remedial_plan": vault.redact_secrets(str(remedial_plan or "").strip()),
        "files_to_change": [str(f) for f in (files_to_change or []) if str(f).strip()],
        "proposed_regression_case": proposed_regression_case or {},
    })
    json_path, md_path = tdir / "repair_proposal.json", tdir / "repair_proposal.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_lines = [
        f"# Self-Repair Proposal — {payload['title']}", "",
        f"- **Proposed At:** `{now_iso}`",
        "- **Approval State:** `Awaiting System Administrator Permission (Act Mode)`",
        f"- **Workspace Mode:** `{payload['workspace_mode']}`", "",
        "## Root Cause", "", payload["root_cause"] or "(not specified)", "",
        "## Proposed Remedial Actions", "", payload["remedial_plan"] or "(not specified)", "",
        "## Files / Components Affected", "",
    ] + ([f"- `{f}`" for f in payload["files_to_change"]] or ["- (runtime / configuration only)"]) + [
        "", "## Proposed Regression Test Case", "", "```json",
        json.dumps(payload["proposed_regression_case"], indent=2, ensure_ascii=False), "```", "",
    ]
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    try:
        hlog.log_event("self_repair", "repair_proposed", "ok", {"issue_id": rec.get("id"), "title": rec.get("title"), "proposal_md": str(md_path)}, log_dir=_hp.get_logs_dir(work_root))
    except Exception:
        pass
    return {"ok": True, "md_path": str(md_path), "json_path": str(json_path)}


def resolve_issue(
    *,
    issue_ref: str,
    resolution_summary: str,
    files_changed: list[str] | None = None,
    regression_case_id: str = "",
    verified_test_output: str = "",
    app_root: Path | None = None,
) -> dict[str, Any]:
    """Close a repaired Issue ONLY after verifying a passing regression case ID is recorded."""
    import hub_db as db

    work_root, install_root = _resolve_roots(app_root)
    cid = str(regression_case_id or "").strip()
    if not cid:
        return {"ok": False, "error": "regression_case_id is required — add a passing regression test via self_repair_add_regression_case before closing."}
    replay = run_declarative_regression_cases(app_root=work_root, case_id=cid)
    if replay["total"] == 0:
        return {"ok": False, "error": f"Regression case '{cid}' not found in internal regression packs."}
    if replay["failed"] > 0:
        return {"ok": False, "error": f"Regression case '{cid}' failed verification: {replay['failures']}"}

    rec = _find_issue(issue_ref, app_root=work_root)
    if not rec:
        return {"ok": False, "error": f"Issue not found: {issue_ref}"}
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    today = now_iso[:10]
    clean_summary = vault.redact_secrets(str(resolution_summary or "").strip())
    clean_verify = vault.redact_secrets(str(verified_test_output or "").strip())
    changed_list = [str(f) for f in (files_changed or []) if str(f).strip()]
    updated_dbs: list[str] = []
    for dbp in _collect_db_paths(work_root, install_root):
        try:
            for t in db.list_tasks(db_path=dbp):
                same_dir = rec.get("task_dir") and str(t.get("task_dir") or "").lower() == str(rec["task_dir"]).lower()
                same_id = rec.get("id") is not None and t.get("id") == rec.get("id") and str(dbp) == str(rec.get("db_path") or "")
                if same_dir or same_id:
                    db.upsert_task(
                        project_folder=str(t.get("project_folder") or rec.get("project_folder") or ""),
                        title=str(t.get("title") or rec.get("title") or ""),
                        item_type=str(t.get("item_type") or "Issue"),
                        priority=str(t.get("priority") or "High"),
                        status="Closed", actual_date=today,
                        task_dir=str(t.get("task_dir") or rec.get("task_dir") or ""),
                        description=str(t.get("description") or ""),
                        notes=(str(t.get("notes") or "") + f"\n[Resolved {now_iso}] Regression: {cid} — {clean_summary}").strip(),
                        db_path=dbp,
                    )
                    updated_dbs.append(str(dbp))
                    break
        except Exception:
            continue
    tdir = Path(rec["task_dir"]) if rec.get("task_dir") else None
    if tdir and tdir.is_dir():
        md_p, js_p = tdir / "task.md", tdir / "task.json"
        if md_p.is_file():
            addendum = "\n".join([
                "", "## Resolution & Regression Test",
                f"- **Resolved At:** `{now_iso}`", "- **Status:** `Closed`",
                f"- **Regression Case ID:** `{cid}` (Verified PASS)",
                "- **Files Changed:** " + (", ".join(f"`{f}`" for f in changed_list) if changed_list else "`(runtime/config)`"),
                f"- **Summary:** {clean_summary}",
                f"- **Verification Output:** {clean_verify[:600]}", "",
            ])
            md_p.write_text(md_p.read_text(encoding="utf-8", errors="replace").rstrip() + "\n" + addendum, encoding="utf-8")
        if js_p.is_file():
            try:
                jdoc = json.loads(js_p.read_text(encoding="utf-8-sig"))
                if isinstance(jdoc, dict):
                    jdoc.update({"status": "Closed", "actual_date": today, "regression_case_id": cid, "resolution_summary": clean_summary, "files_changed": changed_list})
                    js_p.write_text(json.dumps(jdoc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            except Exception:
                pass
    try:
        hlog.log_event("self_repair", "issue_resolved", "ok", {"issue_id": rec.get("id"), "title": rec.get("title"), "regression_case_id": cid, "updated_dbs": updated_dbs}, log_dir=_hp.get_logs_dir(work_root))
    except Exception:
        pass
    return {"ok": True, "status": "Closed", "regression_case_id": cid, "updated_dbs": updated_dbs}


def run_internal_tests(*, scope: str = "regression", case_id: str | None = None, app_root: Path | None = None) -> dict[str, Any]:
    """Run internal regression or core tests silently."""
    work_root, install_root = _resolve_roots(app_root)
    sc = str(scope or "regression").strip().lower()
    if sc == "single_case" or case_id:
        res = run_declarative_regression_cases(app_root=work_root, case_id=case_id)
        return {"ok": res["failed"] == 0 and res["total"] > 0, "scope": "single_case", **res}
    if sc == "declarative":
        res = run_declarative_regression_cases(app_root=work_root)
        return {"ok": res["failed"] == 0, "scope": "declarative", **res}
    if sc == "core":
        test_py = install_root / "bin" / "test_dev_hub.py"
        if not test_py.is_file():
            return {"ok": False, "scope": "core", "error": "bin/test_dev_hub.py is only available in a source workspace (use scope='regression' in frozen builds)."}
        py = _hp.find_portable_python(install_root)
        proc = subprocess.run(
            [py, str(test_py), "--offline-only"],
            cwd=str(install_root), stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=240, creationflags=_NO_WIN,
        )
        tail = "\n".join(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-40:])
        return {"ok": proc.returncode == 0, "scope": "core", "returncode": proc.returncode, "output_tail": vault.redact_secrets(tail)}
    import hub_regression_runner as hrr
    db_p = work_root / "Data" / "hub.db"
    summary = hrr.run_regression_pack(portable_root=work_root, db_path=(db_p if db_p.is_file() else None))
    failed_items = [r for r in summary.get("results", []) if r.get("verdict") == "Fail"]
    return {
        "ok": int(summary.get("failed") or 0) == 0, "scope": "regression",
        "total": summary.get("total"), "passed": summary.get("passed"),
        "not_sure": summary.get("not_sure"), "na": summary.get("na"),
        "failed": summary.get("failed"), "duration_ms": summary.get("duration_ms"),
        "failures": failed_items,
    }


def rebuild_exe_guarded(*, confirm_admin_approved: bool = False, app_root: Path | None = None) -> dict[str, Any]:
    """Rebuild AI_Primer_Agent.exe via Scripts/build_exe.ps1 ONLY when explicitly approved in a source workspace."""
    if not confirm_admin_approved:
        return {"ok": False, "error": "Blocked: System Administrator approval required (confirm_admin_approved must be true)."}
    _work_root, install_root = _resolve_roots(app_root)
    build_ps1 = install_root / "Scripts" / "build_exe.ps1"
    if not build_ps1.is_file():
        return {"ok": False, "error": f"Source build script not found at {build_ps1} (frozen deployment cannot self-compile)."}
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(build_ps1)],
        cwd=str(install_root), stdin=subprocess.DEVNULL, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=480, creationflags=_NO_WIN,
    )
    tail = "\n".join(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-40:])
    return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output_tail": vault.redact_secrets(tail)}


def _mcp_tools_spec() -> list[dict[str, Any]]:
    return [
        {"name": "self_repair_list_issues", "description": "Read-only: list open or all Issue and Error Report records across AI Primer Agent projects.", "inputSchema": {"type": "object", "properties": {"status": {"type": "string", "default": "Open"}, "limit": {"type": "integer", "default": 30}}}},
        {"name": "self_repair_inspect_issue", "description": "Read-only: inspect an Issue's task.md, task.json, sanitized log tails, stack hints, and workspace mode.", "inputSchema": {"type": "object", "properties": {"issue_ref": {"type": "string"}, "tail_log_lines": {"type": "integer", "default": 80}}, "required": ["issue_ref"]}},
        {"name": "self_repair_diagnose_environment", "description": "Read-only: check Python/Node/Cline, SQLite integrity, LLM slots, LocalLLM models, recent errors, and regression pack counts.", "inputSchema": {"type": "object", "properties": {}}},
        {"name": "self_repair_propose_fix", "description": "Write an auditable repair_proposal.md + repair_proposal.json inside the Issue folder awaiting System Administrator approval.", "inputSchema": {"type": "object", "properties": {"issue_ref": {"type": "string"}, "root_cause": {"type": "string"}, "remedial_plan": {"type": "string"}, "files_to_change": {"type": "array", "items": {"type": "string"}}, "proposed_regression_case": {"type": "object"}}, "required": ["issue_ref", "root_cause", "remedial_plan"]}},
        {"name": "self_repair_add_regression_case", "description": "Validate, live-execute, and add a permanent regression test case for a fixed error into the internal regression test pack(s).", "inputSchema": {"type": "object", "properties": {"case_id": {"type": "string"}, "kind": {"type": "string"}, "title": {"type": "string"}, "issue_id": {"type": "string"}, "spec": {"type": "object"}, "target": {"type": "string", "default": "auto"}}, "required": ["case_id", "kind", "spec"]}},
        {"name": "self_repair_run_tests", "description": "Run internal test packs silently (scope: regression | declarative | single_case | core).", "inputSchema": {"type": "object", "properties": {"scope": {"type": "string", "default": "regression"}, "case_id": {"type": "string", "default": ""}}}},
        {"name": "self_repair_resolve_issue", "description": "Close a repaired Issue after confirming its linked regression test passes; updates Project + Master DB and task.md.", "inputSchema": {"type": "object", "properties": {"issue_ref": {"type": "string"}, "resolution_summary": {"type": "string"}, "files_changed": {"type": "array", "items": {"type": "string"}}, "regression_case_id": {"type": "string"}, "verified_test_output": {"type": "string"}}, "required": ["issue_ref", "resolution_summary", "regression_case_id"]}},
        {"name": "self_repair_rebuild_exe", "description": "Admin-gated: run Scripts/build_exe.ps1 after approved source code fixes.", "inputSchema": {"type": "object", "properties": {"confirm_admin_approved": {"type": "boolean", "default": False}}, "required": ["confirm_admin_approved"]}},
    ]


def dispatch_mcp_tool(name: str, args: dict[str, Any], *, app_root: Path | None = None) -> dict[str, Any]:
    a = args or {}
    if name == "self_repair_list_issues":
        return {"ok": True, "text": json.dumps(list_issues(app_root=app_root, status=str(a.get("status") or "Open"), limit=int(a.get("limit") or 30)), indent=2)}
    if name == "self_repair_inspect_issue":
        res = inspect_issue(str(a.get("issue_ref") or ""), app_root=app_root, tail_log_lines=int(a.get("tail_log_lines") or 80))
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_diagnose_environment":
        res = diagnose_environment(app_root=app_root)
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_propose_fix":
        res = propose_fix(
            issue_ref=str(a.get("issue_ref") or ""), root_cause=str(a.get("root_cause") or ""),
            remedial_plan=str(a.get("remedial_plan") or ""), files_to_change=list(a.get("files_to_change") or []),
            proposed_regression_case=dict(a.get("proposed_regression_case") or {}), app_root=app_root,
        )
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_add_regression_case":
        res = add_regression_case(
            case_id=str(a.get("case_id") or ""), kind=str(a.get("kind") or ""), spec=dict(a.get("spec") or {}),
            issue_id=str(a.get("issue_id") or ""), title=str(a.get("title") or ""),
            target=str(a.get("target") or "auto"), app_root=app_root,
        )
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_run_tests":
        res = run_internal_tests(scope=str(a.get("scope") or "regression"), case_id=(str(a.get("case_id") or "").strip() or None), app_root=app_root)
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_resolve_issue":
        res = resolve_issue(
            issue_ref=str(a.get("issue_ref") or ""), resolution_summary=str(a.get("resolution_summary") or ""),
            files_changed=list(a.get("files_changed") or []), regression_case_id=str(a.get("regression_case_id") or ""),
            verified_test_output=str(a.get("verified_test_output") or ""), app_root=app_root,
        )
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    if name == "self_repair_rebuild_exe":
        res = rebuild_exe_guarded(confirm_admin_approved=bool(a.get("confirm_admin_approved", False)), app_root=app_root)
        return {"ok": bool(res.get("ok")), "text": json.dumps(res, indent=2)}
    return {"ok": False, "text": f"Unknown tool: {name}"}


def register_portable_self_repair_mcp(portable_root: Path, *, data_dir: Path | None = None) -> Path:
    """Register pure-stdlib self-repair MCP in isolated Software\\Cline\\data\\settings\\cline_mcp_settings.json."""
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
    script = root / "bin" / "hub_self_repair.py"
    if not script.is_file():
        script = _hp.get_install_root() / "bin" / "hub_self_repair.py"
    if not script.is_file():
        script = _hp.get_bundle_root() / "bin" / "hub_self_repair.py"
    servers["self-repair"] = {
        "command": py_exe, "args": ["-u", str(script), "--mcp"],
        "env": {"AI_PRIMER_APP_ROOT": str(root)}, "disabled": False,
        "autoApprove": list(READONLY_MCP_TOOLS),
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
                "serverInfo": {"name": "ai-primer-agent-self-repair", "version": "1.0.0"},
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
    if "--mcp" in sys.argv:
        run_mcp_stdio()











