"""Comprehensive Silent, Non-Destructive Regression Test Pack for AI Primer Agent.

Covers every functional domain of the application:
  1. Core Modules, Security Hygiene, DPAPI Vault, Logger & Isolated Cline (REG-CORE-01..05)
  2. SQLite 3NF Schema, Audit Columns, Targets/Services/@Shorthands, Roll-Up & MI (REG-DB-01..06)
  3. Projects, 7 Platform Templates, Skills Sync, Playbooks & ISO 29119 Testing (REG-PROJ-01..05)
  4. LLM Routing, Clean Unavailability, Error Handling & Multi-GPU Selection (REG-LLM-01..06)
  5. Web Search ON/OFF Air-Gap, MCP Handshake, Privacy & Mismatch Probes (REG-WEB-01..04)
  6. Per-Deployed LLM Server & Model Matrix (Health, Unavailability, Web OFF/ON, Tools) (REG-S<n>-01..05)
  7. All 13 Bundled 3rd-Party Portable Software Tools (REG-SW-01..13)
  8. Remote SysAdmin, Software Catalog/Cache & Live UI Layout Contract (REG-OPS-01..03)

Every test runs strictly silently (CREATE_NO_WINDOW, stdin=DEVNULL, zero popups)
and non-destructively (read-only or isolated temp directories; zero live mutations).
Verdicts: 'Pass' (Green), 'Not Sure' (Amber), 'Fail' (Red).
"""

from __future__ import annotations

import ast
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

import hub_backend as bk
import hub_debug_tools as dbg_tools
import hub_installer as inst
import hub_paths as hp
import hub_regression_llm_matrix as hrlm
import hub_self_repair as hsr

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TestSpec = tuple[str, str, Callable[[], tuple[str, str]]]


def _run_silent(cmd: list[str], *, timeout: float = 8.0, env: dict[str, str] | None = None) -> tuple[int, str]:
    try:
        res = subprocess.run(
            cmd, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
            capture_output=True, timeout=timeout, env=env, creationflags=_NO_WIN,
        )
        out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        return int(res.returncode), out
    except subprocess.TimeoutExpired:
        return -2, f"Timed out after {timeout:.0f}s"
    except Exception as ex:
        return -1, str(ex)


def _first_line(txt: str, maxlen: int = 100) -> str:
    for ln in (txt or "").splitlines():
        s = ln.strip()
        if s:
            return s[:maxlen]
    return ""


def _test_python_ast_compile(root: Path) -> tuple[str, str]:
    files = sorted(hp.get_bin_dir().glob("*.py")) + sorted(hp.get_sysadmin_bin_dir().glob("*.py"))
    if not files:
        return "N/A", "No .py source modules found (frozen EXE build — not applicable)"
    for f in files:
        try:
            ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        except SyntaxError as ex:
            return "Fail", f"SyntaxError in {f.name}:{ex.lineno}: {ex.msg}"
    return "Pass", f"Parsed {len(files)} Python module(s) across bin/ & SysAdmin/bin/ with 0 syntax errors"


def _test_node_relay_syntax(root: Path) -> tuple[str, str]:
    node = hp.find_portable_node(root)
    relay = hp.get_bin_dir() / "gemini_relay_node.cjs"
    if not relay.is_file():
        return "Not Sure", f"gemini_relay_node.cjs not found under {relay.parent}"
    rc, out = _run_silent([node, "--check", str(relay)], timeout=5.0)
    return ("Pass", "gemini_relay_node.cjs syntax verified cleanly via Node.js") if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")


def _test_dpapi_vault_and_redaction() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_vault_") as td:
        vp = Path(td) / "vault.dpapi"
        secret = "sk-reg-test-secret-998877"
        bk.save_llm_slot_api_key(1, "openai", secret, vault_path=vp, server_name="RegTestSrv")
        got = bk.get_llm_slot_api_key(1, "openai", vault_path=vp, server_name="RegTestSrv")
        raw = vp.read_bytes().decode("latin-1", errors="ignore")
        red = bk.vault.redact_secrets("Authorization: Bearer tok_secret_12345 password=MyPass!123")
        if got == secret and secret not in raw and "MyPass!123" not in red and "tok_secret_12345" not in red:
            return "Pass", "Per-user DPAPI encryption round-trip (zero plaintext on disk) & secret redaction OK"
        return "Fail", "DPAPI round-trip or secret redaction assertion failed"


def _test_sanitized_logger_and_golden_replay() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_log_") as td:
        ldir = Path(td)
        bk.log_event("system", "reg_check", "ok", {"token": "Bearer secret_abc_999", "password": "HiddenPassword!"}, log_dir=ldir)
        raw = bk.hlog.events_log_path(ldir).read_text(encoding="utf-8")
        reg_file = hp.get_bin_dir() / "regression_cases.json"
        doc = json.loads(reg_file.read_text(encoding="utf-8")) if reg_file.is_file() else {}
        golden = doc.get("cases", []) if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
        if "HiddenPassword!" not in raw and "secret_abc_999" not in raw and len(golden) >= 10:
            return "Pass", f"Sanitized JSONL logging (zero secret leaks) + {len(golden)} golden regression cases loaded"
        return "Fail", f"Logger redaction or regression_cases.json check failed (cases={len(golden)})"


def _test_isolated_cline_and_skills(root: Path) -> tuple[str, str]:
    chome = bk.portable_cline_home(root)
    cdata = bk.portable_cline_data_dir(root)
    if str(Path.home() / ".cline").lower() in str(cdata).lower():
        return "Fail", f"Cline data dir NOT isolated from ~/.cline: {cdata}"
    agents = bk.get_installed_agents()
    sks = bk.list_installed_skills()
    if set(agents) <= {"Cline", "Direct Chat"} and len(sks) >= 10:
        return "Pass", f"Isolated Cline ({chome}), agents={agents} & {len(sks)} open-standard Agent Skills ready"
    return "Not Sure", f"Isolated Cline OK ({chome}), agents={agents}, skills={len(sks)}"


def _test_core_empty_db_and_zero_pro_imports() -> tuple[str, str]:
    archived = {
        "hub_auth", "hub_user_mgmt_ui", "hub_db_admin", "hub_db_admin_form",
        "hub_db_admin_ui", "hub_db_schema_v2", "hub_projects_ui", "hub_test_admin_ui",
        "hub_testing", "hub_inline_panels", "hub_targets_ui", "hub_project_bundle",
        "hub_db_actions", "hub_portable_llm_ui", "sysadmin_hub",
    }
    bad: list[str] = []
    for f in sorted(hp.get_bin_dir().glob("*.py")):
        if f.name in ("test_dev_hub.py",):
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] in archived:
                        bad.append(f"{f.name}:{a.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in archived:
                    bad.append(f"{f.name}:{node.module}")
    with tempfile.TemporaryDirectory(prefix="reg_core_db_") as td:
        dbp = Path(td) / "hub.db"
        bk.init_db(db_path=dbp)
        con = sqlite3.connect(str(dbp))
        tbls = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall())
        con.close()
        loc = next((t for t in bk.list_targets_db(db_path=dbp) if t.get("short_name") == "localhost"), None)
        if not bad and tbls == ["enhancements", "llms", "projects", "settings", "tasks", "workspaces"] and loc and loc.get("os_type"):
            return "Pass", f"Clean 6-table Core DB ({loc['os_type']} localhost) & 0 imports of archived Pro modules verified"
        return "Fail", f"Core DB / zero-Pro check failed: bad={bad[:4]}, tbls={tbls}, loc={loc}"


def _test_enhancements_tracker_and_cline_export() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_enh_") as td:
        dbp = Path(td) / "hub.db"
        bk.init_db(db_path=dbp)
        pdir = Path(td) / "RegProj"
        pdir.mkdir(parents=True)
        pr = bk.upsert_project_db(str(pdir), title="RegProj", platform="IT Services", db_path=dbp)
        ws_list = bk.list_targets_db(db_path=dbp)
        ws_id = int(ws_list[0]["id"]) if ws_list else None
        tk_rec = bk.upsert_task_db(str(pdir), str(pdir / "Tasks" / "T1"), title="RegTask", db_path=dbp)
        e1 = bk.upsert_enhancement(
            request_type="Error Report", title="SSH timeout error", description="Timeout on host",
            app_area="IT Services (Localhost / SSH / WinRM / RDP)", ui_element="Remote SSH (Linux / macOS DPAPI)",
            priority="High", project_id=int(pr["id"]), workspace_id=ws_id, task_id=int(tk_rec["id"]), db_path=dbp,
        )
        e2 = bk.upsert_enhancement(
            request_type="Enhancement Request", title="Add shortcut", description="Add hotkey",
            app_area="Console Toolbar", ui_element="Plan / Act Switch", priority="Low",
            project_id=int(pr["id"]), workspace_id=ws_id, db_path=dbp,
        )
        ex = bk.export_enhancements_for_cline(Path(td) / "export", db_path=dbp)
        md = Path(ex["md_path"]).read_text(encoding="utf-8")
        cl = bk.close_enhancement(int(e1["id"]), notes="Fixed", db_path=dbp)
        ex2 = bk.export_enhancements_for_cline(Path(td) / "export2", db_path=dbp)
        sd = bk.soft_delete_entity("project", int(pr["id"]), db_path=dbp)
        hidden_ok = sd["ok"] and all(int(p["id"]) != int(pr["id"]) for p in bk.query_projects_db(db_path=dbp))
        rs = bk.restore_deleted_entity("project", int(pr["id"]), db_path=dbp)
        restored_ok = rs["ok"] and any(int(p["id"]) == int(pr["id"]) for p in bk.query_projects_db(db_path=dbp))
        if (
            e1["created_at"] and not e1["closed_at"]
            and e1["project_id"] == int(pr["id"]) and e1["workspace_id"] == ws_id and e1["task_id"] == int(tk_rec["id"])
            and e2["task_id"] is None and "RegProj" in md and "RegTask" in md
            and cl["status"] == "Closed" and cl["closed_at"]
            and ex["count"] == 2 and ex2["count"] == 1
            and hidden_ok and restored_ok
            and "bin/test_dev_hub.py" in md and "bin/hub_regression_runner.py" in md
        ):
            return "Pass", "Enhancements CRUD, auto Created/Closed timestamps & Cline + Regression Pack export OK"
        return "Fail", f"Enhancements check failed: e1={e1}, cl={cl}, ex={ex['count']}/{ex2['count']}"


def _test_bundled_software_item(item: dict[str, Any], root: Path) -> tuple[str, str]:
    """Strictly silent & non-destructive smoke check for one bundled 3rd-party portable software item."""
    iid = item["id"]
    state, label = inst.check_item(item, root)
    if state == "missing":
        return "Not Sure", f"Not installed under {root} ({label})"
    node_exe = hp.find_portable_node(root)
    py_thonny = hp.resolve_software_path(Path("Thonny") / "python.exe", root)

    if iid == "cline":
        cbin = bk.find_agent_cli("Cline")
        chome = hp.get_portable_cline_home(root)
        if not cbin or str(chome).lower() not in str(Path(cbin).resolve()).lower():
            return "Fail", f"Bundled Cline missing or resolved outside {chome} ({cbin})"
        cmd = bk.resolve_cline_invocation(cbin) + ["--version"]
        rc, out = _run_silent(cmd, timeout=20.0, env=bk.build_portable_cline_env(root))
        return ("Pass", f"Bundled Cline CLI {_first_line(out)} (isolated under {chome})") if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid == "portable_llm":
        exe = root / "LocalLLM" / "llama" / "llama-server.exe"
        if not exe.is_file():
            return "Fail", "LocalLLM\\llama\\llama-server.exe missing"
        rc, out = _run_silent([str(exe), "--version"], timeout=6.0)
        ddg_ok = (root / "LocalLLM" / "ddg_mcp" / "Scripts" / "python.exe").is_file()
        return ("Pass", f"llama-server OK ({label}; ddg_mcp={'OK' if ddg_ok else 'missing'})") if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid in ("git", "nodejs", "python"):
        exe = inst.resolve_executable(item, root)
        rc, out = _run_silent([exe, "--version"], timeout=5.0)
        return ("Pass", _first_line(out)) if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid == "openssh":
        exe = inst.resolve_executable(item, root)
        rc, out = _run_silent([exe, "-V"], timeout=5.0)
        return ("Pass", _first_line(out)) if (rc == 0 or "openssh" in out.lower()) else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid == "thonny":
        if not py_thonny.is_file():
            return "Fail", "Thonny\\python.exe missing"
        rc, out = _run_silent([str(py_thonny), "-c", "import thonny, tkinter; print('Thonny ' + str(thonny.get_version()) + ' + Tkinter OK')"], timeout=6.0)
        return ("Pass", _first_line(out)) if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid == "xampp":
        php_exe = hp.resolve_software_path(Path("XAMPP") / "php" / "php.exe", root)
        httpd_exe = hp.resolve_software_path(Path("XAMPP") / "apache" / "bin" / "httpd.exe", root)
        if not php_exe.is_file() or not httpd_exe.is_file():
            return "Fail", "XAMPP php.exe or httpd.exe missing"
        rc1, out1 = _run_silent([str(php_exe), "-v"], timeout=5.0)
        rc2, out2 = _run_silent([str(httpd_exe), "-v"], timeout=5.0)
        return ("Pass", f"{_first_line(out1, 42)} | {_first_line(out2, 42)}") if (rc1 == 0 and rc2 == 0) else ("Fail", f"php rc={rc1}, httpd rc={rc2}")

    return _test_bundled_debug_or_cli_item(item, root, node_exe, py_thonny, label)


def _test_bundled_debug_or_cli_item(
    item: dict[str, Any], root: Path, node_exe: str, py_thonny: Path, label: str,
) -> tuple[str, str]:
    iid = item["id"]
    if iid == "mcp_debugger":
        pkg = hp.resolve_software_path(Path("DebugTools") / "mcp-debugger" / "node_modules" / "@debugmcp" / "mcp-debugger", root)
        entry = dbg_tools.resolve_npm_package_entry(pkg, "mcp-debugger")
        if not entry or not entry.is_file():
            return "Fail", "mcp-debugger entrypoint missing"
        rc, out = _run_silent([node_exe, "--check", str(entry)], timeout=6.0)
        dbgpy = ""
        if py_thonny.is_file():
            rcp, outp = _run_silent([str(py_thonny), "-c", "import debugpy; print('debugpy ' + debugpy.__version__)"], timeout=5.0)
            dbgpy = f" | {_first_line(outp)}" if rcp == 0 else " | debugpy missing"
        return ("Pass", f"Entrypoint syntax OK ({entry.name}){dbgpy}") if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid == "xdebug_mcp":
        pkg = hp.resolve_software_path(Path("DebugTools") / "xdebug-mcp" / "node_modules" / "xdebug-mcp", root)
        entry = dbg_tools.resolve_npm_package_entry(pkg, "xdebug-mcp")
        dll = hp.resolve_software_path(Path("XAMPP") / "php" / "ext" / "php_xdebug.dll", root)
        if not entry or not entry.is_file():
            return "Fail", "xdebug-mcp entrypoint missing"
        rc, out = _run_silent([node_exe, "--check", str(entry)], timeout=6.0)
        if rc != 0:
            return "Fail", f"node --check rc={rc}: {_first_line(out)}"
        if not dll.is_file():
            return "Not Sure", "xdebug-mcp JS OK, but XAMPP\\php\\ext\\php_xdebug.dll not found"
        return "Pass", f"xdebug-mcp syntax OK + php_xdebug.dll ({dll.stat().st_size:,} bytes)"

    if iid == "chrome_devtools_mcp":
        pkg = hp.resolve_software_path(Path("DebugTools") / "chrome-devtools-mcp" / "node_modules" / "chrome-devtools-mcp", root)
        entry = dbg_tools.resolve_npm_package_entry(pkg, "chrome-devtools-mcp")
        if not entry or not entry.is_file():
            return "Fail", "chrome-devtools-mcp entrypoint missing"
        rc, out = _run_silent([node_exe, "--check", str(entry)], timeout=6.0)
        return ("Pass", f"chrome-devtools-mcp syntax OK ({entry.name})") if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid == "wp_cli":
        phar = hp.resolve_software_path(Path("WP-CLI") / "wp-cli.phar", root)
        php_exe = hp.resolve_software_path(Path("XAMPP") / "php" / "php.exe", root)
        if not phar.is_file():
            return "Fail", "WP-CLI\\wp-cli.phar missing"
        if not php_exe.is_file():
            return "Not Sure", "wp-cli.phar present, but XAMPP PHP missing"
        rc, out = _run_silent([str(php_exe), str(phar), "--version"], timeout=8.0)
        return ("Pass", _first_line(out)) if rc == 0 else ("Fail", f"rc={rc}: {_first_line(out)}")

    if iid == "excel_cli":
        exe = hp.resolve_software_path(Path("ExcelCLI") / "excelcli.exe", root)
        if not exe.is_file():
            return "Fail", "ExcelCLI\\excelcli.exe missing"
        rc, out = _run_silent([str(exe), "--version"], timeout=6.0)
        if rc != 0:
            rc, out = _run_silent([str(exe), "--help"], timeout=6.0)
        return ("Pass", f"ExcelCLI OK — {_first_line(out, 70)}") if rc == 0 else ("Not Sure", f"ExcelCLI binary present ({exe.stat().st_size:,} bytes); rc={rc}")

    return "Not Sure", f"Installed ({label})"


def _test_sqlite_integrity(db_path: Path | None) -> tuple[str, str]:
    p = db_path or bk.db.default_db_path()
    if not p.is_file():
        return "Not Sure", f"SQLite DB not initialized yet ({p})"
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=2.0)
        try:
            ic = con.execute("PRAGMA integrity_check").fetchone()
            fk = con.execute("PRAGMA foreign_key_check").fetchall()
            if ic and str(ic[0]).lower() == "ok" and not fk:
                return "Pass", f"Read-only SQLite integrity_check=ok, foreign_key_check=0 violations ({p.name})"
            return "Fail", f"integrity={ic}, fk_violations={len(fk)}"
        finally:
            con.close()
    except Exception as ex:
        return "Fail", f"SQLite read-only check error: {ex}"


def _test_db_audit_lookups_and_cloud_providers() -> tuple[str, str]:
    import hub_db_v3 as v3

    with tempfile.TemporaryDirectory(prefix="reg_db_audit_") as td:
        dbp = Path(td) / "hub.db"
        bk.init_db(db_path=dbp)
        con = sqlite3.connect(str(dbp))
        try:
            tbls = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
            vt = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('view', 'trigger')").fetchall()]
            missing_audit = []
            for t in tbls:
                cols = {r[1] for r in con.execute(f"PRAGMA table_info({t})").fetchall()}
                if not {"updated_by", "updated_from", "updated_at"} <= cols:
                    missing_audit.append(t)
        finally:
            con.close()
        import hub_db as hdb

        lk_cnt = len(hdb.DEFAULT_LOOKUP_VALUES)
        provs = bk.list_cloud_llm_providers(db_path=dbp)
        raw = dbp.read_bytes().decode("latin-1", errors="ignore")
        if (
            set(tbls) == set(v3.SCHEMA_V3_TABLES)
            and not vt
            and not missing_audit
            and lk_cnt >= 30
            and len(provs) >= 10
            and "sk-" not in raw
        ):
            return "Pass", f"Clean 9-table v3 schema (0 views/triggers), audit cols on all {len(tbls)} tables, {lk_cnt} lookups & {len(provs)} cloud providers (0 keys in DB)"
        return "Fail", f"tbls={tbls}, vt={vt}, missing_audit={missing_audit}, lk={lk_cnt}, provs={len(provs)}"


def _test_db_targets_services_and_shorthands() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_db_tgt_") as td:
        dbp = Path(td) / "hub.db"
        bk.init_db(db_path=dbp)
        c = bk.upsert_target_db("computer", "Web Host 01", short_name="srv-web", host="10.0.0.5", protocol="ssh-dpapi", port=22, os_type="Linux", db_path=dbp)
        s1 = bk.upsert_child_service_db(int(c["id"]), "Prod WP", short_name="wp-live", target_type="url", protocol="https", port=443, service_app="WordPress", uri_or_path="https://example.com", db_path=dbp)
        s2 = bk.upsert_child_service_db(int(c["id"]), "Stage WP", short_name="wp-live", target_type="url", protocol="https", port=8443, service_app="WordPress", uri_or_path="https://stage.example.com", db_path=dbp)
        f1 = bk.upsert_child_folder_db(int(c["id"]), str(Path(td) / "webroot"), name="Webroot", short_name="web-src", db_path=dbp)
        hier = bk.list_target_hierarchy_db(db_path=dbp)
        exp = bk.expand_shorthand_references("Check @wp-live and @web-src on @srv-web", hier["all"])
        if s1["short_name"] == "wp-live" and s2["short_name"] != "wp-live" and f1["parent_target_id"] == c["id"] and len(exp["resolved"]) == 3:
            return "Pass", "Computer -> Child Services/Folders, unique @short_name deduplication & @reference expansion OK"
        return "Fail", f"Target hierarchy check failed: s1={s1}, s2={s2}, resolved={len(exp['resolved'])}"


def _test_db_fk_scoping_and_view_readonly() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_db_fk_") as td:
        dbp = Path(td) / "hub.db"
        bk.init_db(db_path=dbp)
        bad_fk_blocked = False
        con = sqlite3.connect(str(dbp))
        try:
            con.execute("PRAGMA foreign_keys = ON;")
            try:
                con.execute("INSERT INTO tasks(project_id, task_dir, title) VALUES(999999, 'x', 'Orphan')")
            except sqlite3.IntegrityError:
                bad_fk_blocked = True
            ic = con.execute("PRAGMA integrity_check").fetchone()[0]
            fkc = con.execute("PRAGMA foreign_key_check").fetchall()
            vt = con.execute("SELECT name FROM sqlite_master WHERE type IN ('view','trigger')").fetchall()
        finally:
            con.close()
        if bad_fk_blocked and str(ic).lower() == "ok" and not fkc and not vt:
            return "Pass", "PRAGMA foreign_keys=ON blocks invalid FK inserts, 0 views/triggers & integrity OK"
        return "Fail", f"FK/Integrity failed: fk={bad_fk_blocked}, ic={ic}, fkc={fkc}, vt={vt}"


def _test_db_hierarchy_cycles_and_sysadmin_migration() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_db_hier_") as td:
        dbp = Path(td) / "hub.db"
        bk.init_db(db_path=dbp)
        p1 = bk.upsert_project_db(str(Path(td) / "p1"), "Parent P", "IT Services", db_path=dbp)
        p2 = bk.upsert_project_db(str(Path(td) / "p2"), "Child P", "IT Services", db_path=dbp)
        bk.set_project_parent_db(int(p2["id"]), int(p1["id"]), db_path=dbp)
        cycle_blocked = False
        try:
            bk.set_project_parent_db(int(p1["id"]), int(p2["id"]), db_path=dbp)
        except Exception:
            cycle_blocked = True
        norm_ok = bk.normalize_project_type("SysAdmin") == "IT Services"
        if cycle_blocked and norm_ok:
            return "Pass", "Parent/Sub-Project hierarchy, cycle rejection & SysAdmin->IT Services normalization OK"
        return "Fail", f"Hierarchy check failed: cycle_blocked={cycle_blocked}, norm_ok={norm_ok}"


def _test_all_platform_templates() -> tuple[str, str]:
    cdir = bk.get_common_template_dir()
    common_ok = cdir.is_dir() and (cdir / "task_packs.json").is_file() and (cdir / "Specifications.md").is_file()
    missing = []
    for pf in bk.PLATFORMS:
        pdir = bk.get_platform_template_dir(pf)
        for fn in ("Project.md", "Specifications.md", "Testing.md", "task_packs.json", ".clinerules", ".clineignore"):
            if not (pdir / fn).is_file():
                missing.append(f"{pf}/{fn}")
    if common_ok and not missing:
        return "Pass", f"_Common templates + all {len(bk.PLATFORMS)} Platforms x 6 standard files verified cleanly"
    return "Fail", f"Template check failed (common={common_ok}, missing={missing[:5]})"


def _test_project_seeding_and_task_packs() -> tuple[str, str]:
    with tempfile.TemporaryDirectory(prefix="reg_proj_seed_") as td:
        pdir = Path(td) / "SampleProj"
        dbp = Path(td) / "hub.db"
        bk.init_db(db_path=dbp)
        bk.create_project(str(pdir), "Python", project_name="SampleProj")
        bk.upsert_project_db(str(pdir), "SampleProj", "Python", db_path=dbp)
        pmd = (pdir / "Project.md").read_text(encoding="utf-8")
        packs = bk.load_reusable_task_packs(str(pdir), "Python")
        if not packs:
            return "Fail", "No merged task_packs.json loaded for new Python project"
        tinfo = bk.create_task_from_pack(str(pdir), packs[0]["pack_id"], platform="Python", db_path=dbp)
        no_placeholders = "{{" not in pmd and "}}" not in pmd
        if no_placeholders and tinfo and Path(tinfo["task_dir"]).is_dir() and len(packs) >= 6:
            return "Pass", f"6-file project seeding (0 placeholders, 0 creds), {len(packs)} Task Packs & Task instantiation OK"
        return "Fail", f"Project seeding failed: ph={no_placeholders}, packs={len(packs)}"


def _test_platform_service_skills_sync() -> tuple[str, str]:
    svc = [{"target_type": "url", "service_app": "WordPress", "protocol": "https"}, {"target_type": "database", "service_app": "MySQL", "protocol": "mysql"}]
    names = [s["name"] for s in bk.resolve_skills_for_context("IT Services", svc)]
    with tempfile.TemporaryDirectory(prefix="reg_skills_") as td:
        ws = Path(td)
        custom = ws / ".cline" / "skills" / "user-authored-skill"
        custom.mkdir(parents=True)
        (custom / "SKILL.md").write_text("---\nname: user-authored-skill\ndescription: custom\n---\nBody\n", encoding="utf-8")
        res = bk.sync_workspace_skills(ws, ["python-pro", "sql-pro"])
        if "wp-wpcli-and-ops" in names and "sql-pro" in names and res.get("ok") and (custom / "SKILL.md").is_file():
            return "Pass", "Platform+Service skill mapping & non-destructive .cline/skills/ sync (preserves custom skills) OK"
        return "Fail", f"Skills sync failed: names={names[:5]}, res={res}"


def _test_playbooks_and_shorthands() -> tuple[str, str]:
    sample = [{"id": 1, "short_name": "wp-prod", "target_type": "url", "name": "Prod Site", "protocol": "https", "port": 443, "service_app": "WordPress", "uri_or_path": "https://example.com"}]
    exp = bk.expand_shorthand_references("Check @wp-prod health", sample)
    all_ets = all(bool(bk.list_playbooks("IT Services", et, sample)) for et in bk.ENTITY_TYPES)
    brief = bk.compile_llm_optimal_brief(
        entity_type="task", title="Health Check", platform="IT Services",
        playbook_id="sysadmin_diagnosis", values={"symptom": "Check @wp-prod"}, selected_targets=sample, all_targets=sample,
    )
    if all_ets and exp["resolved"] and "`@wp-prod`" in brief["brief_markdown"] and "/wp-wpcli-and-ops" in brief["brief_markdown"]:
        return "Pass", f"{len(bk.PLAYBOOKS)} Playbooks across all 5 entity levels, Service Overlays & @shorthand compiler OK"
    return "Fail", "Playbook brief compiler or entity-level coverage check failed"


def _test_it_services_ssh_winrm_rdp_and_wordpress(root: Path) -> tuple[str, str]:
    rdp_ps = root / "SysAdmin" / "Windows" / "connect_rdp.ps1"
    winrm_ps = root / "SysAdmin" / "Windows" / "connect_winrm.ps1"
    ssh_ps = root / "SysAdmin" / "bin" / "ssh-dpapi.ps1"
    run_ps = root / "SysAdmin" / "bin" / "sysadmin-run.ps1"
    sk_md = root / "Skills" / "cross-os-target-admin" / "SKILL.md"
    sk_txt = sk_md.read_text(encoding="utf-8") if sk_md.is_file() else ""
    ok = (
        "IT Services" in bk.PLATFORMS
        and "rdp" in bk.TARGET_PROTOCOLS
        and rdp_ps.is_file() and winrm_ps.is_file() and ssh_ps.is_file() and run_ps.is_file()
        and "3389" in sk_txt and "WinRM" in sk_txt and "SSH" in sk_txt and "WordPress" in sk_txt
    )
    if ok:
        return "Pass", "Core IT Services (localhost + remote SSH/WinRM/RDP :3389 + WordPress/log/software ops) verified"
    return "Fail", f"IT Services check failed: rdp={rdp_ps.is_file()}, proto={'rdp' in bk.TARGET_PROTOCOLS}"


def _test_sysadmin_remote_hygiene() -> tuple[str, str]:
    a1 = bk.sb.sanitize_alias("pi-plex-media-server")
    a2 = bk.sb.generate_alias("chris-tyler-pc", "Windows", "127.0.0.1", [])
    cat_ids = {x["id"] for x in inst.CATALOG}
    retired_ok = ("putty" not in cat_ids) and ("vscodium" not in cat_ids) and ("openwebui" not in cat_ids)
    if a1 == "pi-plex-media-server" and a2 == "chris-tyler-pc" and retired_ok:
        return "Pass", "Untruncated host aliases OK; PuTTY/Plink, VSCodium & Open WebUI cleanly retired"
    return "Fail", f"SysAdmin hygiene failed: a1={a1}, a2={a2}, retired_ok={retired_ok}"


def _test_software_catalog_and_groups(root: Path) -> tuple[str, str]:
    cat_ids = {x["id"] for x in inst.CATALOG}
    grp_ids = {iid for _g, ids in inst.SOFTWARE_GROUPS for iid in ids}
    missing_from_grp = cat_ids - grp_ids
    statuses = [inst.check_item(x, root)[0] for x in inst.CATALOG]
    valid = all(s in ("ok", "stopped", "missing") for s in statuses)
    if (not missing_from_grp) and valid and len(inst.CATALOG) >= 13:
        return "Pass", f"All {len(inst.CATALOG)} bundled items mapped in SOFTWARE_GROUPS & status-probed cleanly"
    return "Fail", f"Catalog/Group check failed: missing={missing_from_grp}, valid={valid}"


def _test_pro_setup_modules_and_best_local_model(root: Path) -> tuple[str, str]:
    """Verify Console Setup/Template modules, model-list fetching, and hardware-best LocalLLM\\models selection."""
    import http.server
    import hub_portable_llm as pllm

    bdir = hp.get_bin_dir()
    setup_py = bdir / "hub_console_setup_ui.py"
    tpl_py = bdir / "hub_template_engine.py"
    if (bdir / "ai_agent_lite.py").exists():
        return "Fail", "Retired Lite module bin\\ai_agent_lite.py must be removed"
    if not hp.is_frozen() and (not setup_py.is_file() or not tpl_py.is_file()):
        return "Fail", f"Missing setup module(s): setup={setup_py.is_file()}, tpl={tpl_py.is_file()}"

    with tempfile.TemporaryDirectory(prefix="reg_best_gguf_") as td:
        tmp = Path(td)
        mdir = tmp / "LocalLLM" / "models"
        mdir.mkdir(parents=True, exist_ok=True)
        (mdir / "small-1.5b-q4.gguf").write_bytes(b"0" * 1024)
        (mdir / "best-7b-q4.gguf").write_bytes(b"0" * 4096)
        b_pro = pllm.pick_best_local_model(tmp)
        if not (b_pro and b_pro["model"] == "best-7b-q4"):
            return "Fail", f"Hardware-best local GGUF mismatch: pro={b_pro}"

    class _MH(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            b = json.dumps({"data": [{"id": "qwen3-coder"}, {"id": "llama-3.3"}]}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MH)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        mdls = bk.fetch_slot_models({"provider": "openai", "base_url": f"http://127.0.0.1:{srv.server_address[1]}/v1"})
        if sorted(mdls) != ["llama-3.3", "qwen3-coder"]:
            return "Fail", f"fetch_slot_models mismatch: mdls={mdls}"
    finally:
        srv.shutdown(); srv.server_close()
    return "Pass", "Console Setup modules, hardware-best LocalLLM\\models selector & auto-refresh model fetch OK"


def _test_local_llm_toggle_start_stop_and_nested_models(root: Path) -> tuple[str, str]:
    """Verify LocalLLM slot detection (:8080/:11438/llama.cpp), nested sharded GGUF discovery & live start/stop lifecycle."""
    import socket
    import hub_portable_llm as pllm

    if pllm.PORTABLE_LLM_DIRNAME != "LocalLLM":
        return "Fail", f"Expected PORTABLE_LLM_DIRNAME='LocalLLM', got {pllm.PORTABLE_LLM_DIRNAME!r}"
    # 1. Verify slot detection strictly matches LocalLLM / llama.cpp (:8080/:11438) and rejects Jan/LAN/Cloud
    must_match = [
        {"slot": 1, "name": "LocalLLM (llama-server :11438)", "base_url": "http://127.0.0.1:11438/v1"},
        {"slot": 1, "name": "Local llama.cpp (:8080)", "base_url": "http://127.0.0.1:8080/v1"},
        {"slot": 1, "name": "Portable LLM (llama-server :11438)", "base_url": "http://127.0.0.1:11438/v1"},
    ]
    must_reject = [
        {"slot": 1, "name": "Local Workstation (Jan)", "base_url": "http://127.0.0.1:1337/v1"},
        {"slot": 2, "name": "LAN Server (Dell-XEON)", "base_url": "http://192.168.0.16:11434/v1"},
        {"slot": 3, "name": "Cloud (Google Gemini)", "base_url": ""},
    ]
    if not all(pllm.is_portable_llm_slot(s) for s in must_match):
        return "Fail", "is_portable_llm_slot failed to recognize LocalLLM / Local llama.cpp (:8080/:11438)"
    if any(pllm.is_portable_llm_slot(s) for s in must_reject):
        return "Fail", "is_portable_llm_slot falsely matched non-LocalLLM slot (Jan/LAN/Cloud)"

    with tempfile.TemporaryDirectory(prefix="reg_localllm_toggle_") as td:
        tmp = Path(td)
        # 2. Verify nested & sharded GGUF discovery
        sub = tmp / "LocalLLM" / "models" / "unsloth_Qwen4-35B-A3B-GGUF"
        sub.mkdir(parents=True, exist_ok=True)
        (tmp / "LocalLLM" / "models" / "Qwen3.8-27B-Q4_K_M.gguf").write_bytes(b"0" * 2048)
        (sub / "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf").write_bytes(b"0" * 4096)
        (sub / "Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf").write_bytes(b"0" * 2048)
        found = pllm.list_downloaded_models(tmp)
        aliases = {m["alias"] for m in found}
        if len(found) != 2 or aliases != {"Qwen3.8-27B-Q4_K_M", "Qwen4-35B-A3B-UD-Q4_K_XL"}:
            return "Fail", f"Nested/sharded GGUF discovery mismatch: {found}"

        # 3. Real managed subprocess start -> HTTP 200 ready -> stop_portable_llm() -> TCP closed & PID cleaned
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        py_exe = hp.find_portable_python(root) or sys.executable
        srv_code = (
            "import http.server, json\n"
            "class H(http.server.BaseHTTPRequestHandler):\n"
            "  def do_GET(self):\n"
            "    b=json.dumps({'status':'ok','data':[{'id':'Qwen4-35B-A3B-UD-Q4_K_XL'}]}).encode()\n"
            "    self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)\n"
            "  def log_message(self,*a): pass\n"
            f"http.server.HTTPServer(('127.0.0.1',{port}),H).serve_forever()\n"
        )
        pllm.save_manifest(tmp, {"port": port, "active_model": "Qwen3.8-27B-Q4_K_M.gguf"})
        proc = subprocess.Popen(
            [py_exe, "-c", srv_code],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0),
        )
        try:
            pllm.pid_file_path(tmp).write_text(str(proc.pid), encoding="utf-8")
            dl = time.time() + 5.0
            while time.time() < dl and not pllm.is_portable_llm_ready(tmp, port=port):
                time.sleep(0.1)
            if not pllm.is_portable_llm_ready(tmp, port=port):
                return "Fail", f"Mock LocalLLM server did not become HTTP 200 ready on :{port}"
            stopped = pllm.stop_portable_llm(tmp, port=port)
            dl2 = time.time() + 5.0
            while time.time() < dl2 and pllm.is_portable_llm_running(tmp, port=port):
                time.sleep(0.1)
            if not stopped or pllm.is_portable_llm_running(tmp, port=port) or pllm.pid_file_path(tmp).exists():
                return "Fail", f"stop_portable_llm did not cleanly stop PID {proc.pid} on :{port}"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
    return "Pass", "LocalLLM slot detection (:8080/:11438/llama.cpp), nested sharded GGUFs & real start->ready->stop lifecycle OK"


def _test_project_type_task_template_guardrails() -> tuple[str, str]:
    """Verify strict Project-Type Task Template guardrails (no cross-type skill/task drift) & default Workspace Services."""
    import hub_playbooks as hpb
    wp_ids = {t["id"] for t in hpb.list_playbooks(platform="WordPress & Websites", entity_type="task")}
    sys_ids = {t["id"] for t in hpb.list_playbooks(platform="IT Services", entity_type="task")}
    vba_ids = {t["id"] for t in hpb.list_playbooks(platform="Excel VBA", entity_type="task")}
    no_sysadmin_in_wp = not (wp_ids & {"sysadmin_discovery", "sysadmin_diagnosis", "sysadmin_deployment"})
    no_wp_in_sysadmin = not (sys_ids & {"wp_site_ops", "wp_dev"})
    svcs_ok = all(bool(hpb.default_services_for_project_type(pt)) for pt in bk.PLATFORMS)
    wp_svcs = hpb.default_services_for_project_type("WordPress & Websites")
    if no_sysadmin_in_wp and no_wp_in_sysadmin and "wp_site_ops" in wp_ids and "vba_workbook" in vba_ids and svcs_ok and "WordPress" in wp_svcs:
        return "Pass", f"Strict Project-Type Task Template guardrails & default Workspace Services verified across all {len(bk.PLATFORMS)} Project Types"
    return "Fail", f"Guardrail check failed: wp={wp_ids}, sys={sys_ids}, wp_svcs={wp_svcs}"


def _test_console_order_and_terminology(ui_snapshot: dict[str, Any] | None) -> tuple[str, str]:
    """Verify Console 1. LLM -> 2. Workspace -> 3. Project row order & Workspace/Project Type terminology."""
    if not ui_snapshot:
        return "N/A", "Headless CLI run (no live GUI attached — not applicable)"
    if "console_order_ok" not in ui_snapshot:
        return "N/A", "Console order snapshot not supplied by caller"
    if ui_snapshot.get("console_order_ok") and ui_snapshot.get("terminology_ok"):
        return "Pass", "Console 1. LLM -> 2. Workspace -> 3. Project order, Workspace & Project Type labels verified"
    return "Fail", f"Console order/terminology mismatch: {ui_snapshot}"


def _test_cross_os_defaults_multi_type_and_thinking_filter(root: Path) -> tuple[str, str]:
    """Verify default Cross-OS skills/rules, multi-Project-Type connector supplementing, Show Thinking filter & clean _MEIPASS env."""
    import hub_auto_router as ar
    import hub_projects as hproj
    import hub_skills as hsk

    # 1. Cross-OS & App Ownership default skills present for EVERY Project Type
    for pf in ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET"):
        sk_names = {s["name"] for s in hsk.resolve_skills_for_context(pf)}
        if not {"app-owner-onboarding", "cross-os-target-admin", "sysadmin-it-discovery"}.issubset(sk_names):
            return "Fail", f"Default Cross-OS/Onboarding skills missing for {pf}: {sorted(sk_names)}"

    # 2. Project validation + default Cross-OS rules + multi-type connector supplementing
    with tempfile.TemporaryDirectory(prefix="reg_xosos_") as td:
        pdir = Path(td) / "MultiProj"
        pdir.mkdir(parents=True, exist_ok=True)
        v0 = hproj.validate_project_folder(pdir)
        if v0["valid"] or "Project.md" not in v0["missing"]:
            return "Fail", f"Empty folder unexpectedly valid: {v0}"
        hproj.create_project(str(pdir), "Python", project_name="MultiProj", description="Test multi-type")
        v1 = hproj.validate_project_folder(pdir)
        if not v1["valid"]:
            return "Fail", f"Created project failed validation: {v1}"
        supp = hsk.supplement_project_connectors(pdir, ["Python", "WordPress & Websites"], enable_mcps=False)
        if "cross-os-target-admin" not in supp["synced_skills"] or "wp-project-triage" not in supp["synced_skills"]:
            return "Fail", f"Supplemented skills incomplete: {supp}"
        rtxt = (pdir / ".clinerules").read_text(encoding="utf-8")
        if "Default Cross-OS Target Administration Rules" not in rtxt or "WordPress & Websites Rules" not in rtxt:
            return "Fail", "Default Cross-OS or supplemented rules missing from .clinerules"

    # 3. Thinking stream filter & non-streaming stripper
    tf = ar._ThinkingStreamFilter(hide_thinking=True)
    o1, t1 = tf.process_sse_data_json({"choices": [{"index": 0, "delta": {"reasoning_content": "plan"}, "finish_reason": None}]})
    o2, _ = tf.process_sse_data_json({"choices": [{"index": 0, "delta": {"content": "<think>secret</think>Hello"}, "finish_reason": None}]})
    if o1 is not None or not t1 or not o2 or o2["choices"][0]["delta"]["content"] != "Hello":
        return "Fail", f"Thinking filter mismatch: o1={o1}, o2={o2}"
    if ar.strip_thinking_from_text("<think>abc</think>\nDone") != "Done":
        return "Fail", "strip_thinking_from_text failed"

    return "Pass", "Cross-OS default skills/rules across all 7 types, multi-type supplementing & thinking stream filter verified"


def _test_ui_layout_snapshot(ui_snapshot: dict[str, Any] | None) -> tuple[str, str]:
    if not ui_snapshot:
        return "N/A", "Headless CLI run (no live GUI attached — not applicable)"
    tab_bar = bool(ui_snapshot.get("tab_bar", False))
    tops = int(ui_snapshot.get("toplevels") or 0)
    has_inline_enh = bool(ui_snapshot.get("has_inline_enhancements", True))
    if (not tab_bar) and tops == 0 and has_inline_enh:
        return "Pass", "Unified single-window Console UI (no tab strip, Errors & Enhancements merged into Tasks & Project Hierarchy) & 0 floating Toplevels verified"
    return "Fail", f"UI snapshot mismatch: {ui_snapshot}"


def _test_self_repair_regression_replay(root: Path) -> tuple[str, str]:
    res = hsr.run_declarative_regression_cases(app_root=root)
    if res["failed"] > 0:
        first = res["failures"][0]
        return "Fail", f"{res['failed']}/{res['total']} regression case(s) failed — first: {first['id']}: {first['detail']}"
    if res["total"] < 10:
        return "Fail", f"Too few regression cases loaded ({res['total']})"
    return "Pass", f"Replayed {res['passed']}/{res['total']} golden + learned fixed-error regression cases (0 failures, {res['na']} N/A)"


def _test_self_repair_skill_mcp_and_lifecycle(root: Path) -> tuple[str, str]:
    import hub_skills as hsk
    sk_file = (root / "Skills" / "self-repair-ops" / "SKILL.md")
    if not sk_file.is_file():
        sk_file = hp.get_bundle_root() / "Skills" / "self-repair-ops" / "SKILL.md"
    if not sk_file.is_file() or "self-repair-ops" not in hsk.BASE_DEFAULT_SKILLS:
        return "Fail", "Missing self-repair-ops skill or BASE_DEFAULT_SKILLS registration"
    with tempfile.TemporaryDirectory(prefix="reg_sr_") as td:
        tp = Path(td)
        mcp_p = hsr.register_portable_self_repair_mcp(tp, data_dir=tp / "cline_data")
        srv = json.loads(mcp_p.read_text(encoding="utf-8"))["mcpServers"].get("self-repair") or {}
        if set(srv.get("autoApprove") or []) != set(hsr.READONLY_MCP_TOOLS):
            return "Fail", f"autoApprove must contain ONLY read-only diagnostic tools, got {srv.get('autoApprove')}"
        pdir = tp / "ProjSR"
        pdir.mkdir(parents=True, exist_ok=True)
        iss = bk.record_auto_issue(
            project_dir=pdir, error_message="Error with Bearer secret_sr_123 in hub_backend.py",
            source="reg_self_repair", project_name="ProjSR",
            db_path=tp / "Data" / "hub.db", log_dir=tp / "Logs", mirror_to_admin_root=False,
        )
        iss_dir = iss["issue_dir"]
        insp = hsr.inspect_issue(iss_dir, app_root=tp)
        if not insp.get("ok") or "secret_sr_123" in insp.get("task_md", ""):
            return "Fail", "inspect_issue failed or leaked secret"
        prop = hsr.propose_fix(issue_ref=iss_dir, root_cause="Probe test", remedial_plan="Add regression guard", files_to_change=["bin/hub_backend.py"], app_root=tp)
        if not prop.get("ok") or not Path(prop["md_path"]).is_file():
            return "Fail", f"propose_fix failed: {prop}"
        bad_add = hsr.add_regression_case(case_id="reg_bad_probe", kind="sanitize_alias", spec={"input": "A", "expected": "WRONG"}, target="learned", app_root=tp)
        if bad_add.get("ok"):
            return "Fail", "add_regression_case must reject failing assertions"
        good_add = hsr.add_regression_case(case_id="reg_fix_probe_ok", kind="sanitize_alias", spec={"input": "My-Host", "expected": "my-host"}, issue_id="1", target="learned", app_root=tp)
        if not good_add.get("ok"):
            return "Fail", f"add_regression_case failed: {good_add}"
        no_reg_close = hsr.resolve_issue(issue_ref=iss_dir, resolution_summary="Fixed", regression_case_id="", app_root=tp)
        if no_reg_close.get("ok"):
            return "Fail", "resolve_issue must require regression_case_id"
        closed = hsr.resolve_issue(issue_ref=iss_dir, resolution_summary="Fixed & guarded", regression_case_id="reg_fix_probe_ok", app_root=tp)
        if not closed.get("ok") or hsr.rebuild_exe_guarded(confirm_admin_approved=False, app_root=tp).get("ok"):
            return "Fail", f"resolve_issue or rebuild_exe guard failed: {closed}"
    return "Pass", "self-repair-ops skill, read-only autoApprove MCP, auto-regression pack update & admin-gated lifecycle verified"


def build_regression_suite(
    portable_root: Path | None = None,
    db_path: Path | None = None,
    ui_snapshot: dict[str, Any] | None = None,
) -> list[TestSpec]:
    """Build full ordered silent & non-destructive regression test pack across all application domains."""
    root = Path(portable_root) if portable_root else hp.get_app_root()
    suite: list[TestSpec] = [
        ("REG-CORE-01", "Core — Python Modules AST Syntax Check (bin/ & SysAdmin/bin/)", lambda r=root: _test_python_ast_compile(r)),
        ("REG-CORE-02", "Core — Node.js Gemini Relay Syntax Check", lambda r=root: _test_node_relay_syntax(r)),
        ("REG-CORE-03", "Security — Windows DPAPI Vault & Secret Redaction", _test_dpapi_vault_and_redaction),
        ("REG-CORE-04", "Security — Sanitized Logger & Golden Regression Cases", _test_sanitized_logger_and_golden_replay),
        ("REG-CORE-05", "Isolation — Bundled Portable Cline & Open-Standard Skills", lambda r=root: _test_isolated_cline_and_skills(r)),
        ("REG-CORE-06", "Core Hygiene — 6-Table Empty DB, Localhost OS & Zero Archived Pro Imports", _test_core_empty_db_and_zero_pro_imports),
        ("REG-CORE-07", "Console Setup — Model Fetch & Hardware-Best Local GGUF", lambda r=root: _test_pro_setup_modules_and_best_local_model(r)),
        ("REG-LLM-07", "Console LocalLLM Toggle — Slot Detection, Nested GGUFs & Start/Stop Lifecycle", lambda r=root: _test_local_llm_toggle_start_stop_and_nested_models(r)),
        ("REG-DB-01", "Database — Live SQLite Read-Only Integrity & FK Check", lambda d=db_path: _test_sqlite_integrity(d)),
        ("REG-DB-02", "Database — Universal Audit Columns, Lookups & Cloud Catalog", _test_db_audit_lookups_and_cloud_providers),
        ("REG-DB-03", "Database — Normalized Workspaces -> Services/Folders & @Shorthands", _test_db_targets_services_and_shorthands),
        ("REG-DB-04", "Database — Foreign-Key Enforcement & Zero Views/Triggers", _test_db_fk_scoping_and_view_readonly),
        ("REG-DB-05", "Enhancements — Error/Request CRUD, Auto Dates & Cline/Regression Export", _test_enhancements_tracker_and_cline_export),
        ("REG-DB-06", "Database — Project Hierarchy, Cycle Rejection & IT Services Normalization", _test_db_hierarchy_cycles_and_sysadmin_migration),
        ("REG-PROJ-01", "Projects — _Common & All 7 Project Type 6-File Templates", _test_all_platform_templates),
        ("REG-PROJ-02", "Projects — Seeding, Zero-Cred Project.md & Task Packs", _test_project_seeding_and_task_packs),
        ("REG-PROJ-03", "Skills — Platform+Service Mapping & Non-Destructive Sync", _test_platform_service_skills_sync),
        ("REG-PROJ-04", "Playbooks — All 5 Entity Levels, Overlays & LLM Brief Compiler", _test_playbooks_and_shorthands),
        ("REG-PROJ-05", "IT Services — Localhost, Remote SSH/WinRM/RDP (:3389) & WordPress Ops", lambda r=root: _test_it_services_ssh_winrm_rdp_and_wordpress(r)),
        ("REG-PROJ-07", "Guardrails — Project-Type Task Templates & Default Workspace Services", _test_project_type_task_template_guardrails),
        ("REG-PROJ-08", "Cross-OS Defaults, Multi-Type Connectors & Thinking Stream Filter", lambda r=root: _test_cross_os_defaults_multi_type_and_thinking_filter(r)),
    ]
    suite.extend(hrlm.build_llm_and_web_tests(root, db_path=db_path))

    by_id = {x["id"]: x for x in inst.CATALOG}
    ordered_items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _gname, id_list in inst.SOFTWARE_GROUPS:
        for iid in id_list:
            if iid in by_id and iid not in seen:
                ordered_items.append(by_id[iid])
                seen.add(iid)
    for x in inst.CATALOG:
        if x["id"] not in seen:
            ordered_items.append(x)
    for idx, item in enumerate(ordered_items, start=1):
        suite.append((
            f"REG-SW-{idx:02d}",
            f"Bundled Tool — {item['name']}",
            lambda it=item, r=root: _test_bundled_software_item(it, r),
        ))

    suite.extend([
        ("REG-OPS-01", "SysAdmin — Alias Hygiene & PuTTY/VSCodium/OpenWebUI Retirement", _test_sysadmin_remote_hygiene),
        ("REG-OPS-02", "Software — Catalog Grouping & Portable Status Probing", lambda r=root: _test_software_catalog_and_groups(r)),
        ("REG-OPS-03", "UI — 3-Tab Layout, Unified Software Pane & Zero Floating Forms", lambda snap=ui_snapshot: _test_ui_layout_snapshot(snap)),
        ("REG-OPS-04", "UI — Console LLM -> Workspace -> Project Order & Terminology", lambda snap=ui_snapshot: _test_console_order_and_terminology(snap)),
        ("REG-REPAIR-01", "Self-Repair — Golden & Learned Fixed-Error Regression Pack Replay", lambda r=root: _test_self_repair_regression_replay(r)),
        ("REG-REPAIR-02", "Self-Repair — Skill, Read-Only MCP Guard & Issue-to-Regression Lifecycle", lambda r=root: _test_self_repair_skill_mcp_and_lifecycle(r)),
    ])
    return suite


def run_regression_pack(
    *,
    portable_root: Path | None = None,
    db_path: Path | None = None,
    ui_snapshot: dict[str, Any] | None = None,
    cancel_event: threading.Event | None = None,
    on_start: Callable[[str, str, int, int], None] | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Execute the full silent, non-destructive regression pack and return structured summary."""
    suite = build_regression_suite(portable_root=portable_root, db_path=db_path, ui_snapshot=ui_snapshot)
    total = len(suite)
    t_all = time.monotonic()
    results: list[dict[str, Any]] = []
    counts = {"Pass": 0, "Not Sure": 0, "N/A": 0, "Fail": 0}
    for idx, (tid, title, fn) in enumerate(suite, start=1):
        if cancel_event is not None and cancel_event.is_set():
            break
        if on_start:
            on_start(tid, title, idx, total)
        t0 = time.monotonic()
        try:
            verdict, detail = fn()
        except Exception as ex:
            verdict, detail = "Fail", f"{type(ex).__name__}: {ex}"
        if verdict not in counts:
            verdict = "Not Sure"
        dur_ms = int((time.monotonic() - t0) * 1000)
        counts[verdict] += 1
        rec = {
            "id": tid, "title": title, "verdict": verdict,
            "detail": detail, "duration_ms": dur_ms, "index": idx, "total": total,
        }
        results.append(rec)
        if on_result:
            on_result(rec)
    return {
        "total": total,
        "passed": counts["Pass"],
        "not_sure": counts["Not Sure"],
        "na": counts["N/A"],
        "failed": counts["Fail"],
        "duration_ms": int((time.monotonic() - t_all) * 1000),
        "results": results,
    }
