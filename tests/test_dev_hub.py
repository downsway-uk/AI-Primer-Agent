"""Streamlined Automated Pre-Release Test Suite for AI Primer Agent.

Run:
    Software\\Thonny\\python.exe -u bin\\test_dev_hub.py --offline-only
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import py_compile
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
IDE_ROOT = TESTS_DIR.parent
BIN_DIR = IDE_ROOT / "bin"
for _p in (BIN_DIR, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import app as hub  # noqa: E402
import llm as ar  # noqa: E402
import workspace as bk  # noqa: E402
import storage as db  # noqa: E402
import mcp as mcp_proxy  # noqa: E402
import storage as hp  # noqa: E402
import llm as pllm  # noqa: E402
import workspace as proj  # noqa: E402
import hub_regression_runner as reg  # noqa: E402
import cline as hsk  # noqa: E402

ARCHIVED_PRO_MODULES = {
    "hub_auth", "hub_user_mgmt_ui", "hub_db_admin", "hub_db_admin_form",
    "hub_db_admin_ui", "hub_db_schema_v2", "hub_projects_ui", "hub_test_admin_ui",
    "hub_testing", "hub_inline_panels", "hub_targets_ui", "hub_project_bundle",
    "hub_db_actions", "hub_portable_llm_ui", "sysadmin_hub",
}
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_01_syntax_zero_pro_imports_and_archive() -> str:
    py_files = sorted(BIN_DIR.glob("*.py")) + sorted((IDE_ROOT / "SysAdmin" / "bin").glob("*.py"))
    bad_imports: list[str] = []
    for f in py_files:
        py_compile.compile(str(f), doraise=True)
        if f.name == "test_dev_hub.py":
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] in ARCHIVED_PRO_MODULES:
                        bad_imports.append(f"{f.name}:{a.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in ARCHIVED_PRO_MODULES:
                    bad_imports.append(f"{f.name}:{node.module}")
    assert not bad_imports, f"Found imports of archived Pro modules: {bad_imports}"
    node = hp.find_portable_node(IDE_ROOT)
    r = subprocess.run([node, "--check", str(BIN_DIR / "gemini_relay_node.cjs")], capture_output=True, text=True, creationflags=_NO_WIN)
    assert r.returncode == 0, f"gemini_relay_node.cjs check failed: {r.stderr}"
    arc_bin = IDE_ROOT / "Archive" / "Pro_Edition_Deprecated" / "bin"
    if arc_bin.is_dir():
        assert (arc_bin / "hub_auth.py").is_file() and (arc_bin / "hub_db_admin.py").is_file()
    lic_p = IDE_ROOT / "LICENSE"
    assert lic_p.is_file(), "Root LICENSE file missing"
    lic_txt = lic_p.read_text(encoding="utf-8")
    assert "MIT License" in lic_txt and "WITHOUT WARRANTY" in lic_txt and "downsway-uk" in lic_txt, "LICENSE content invalid"
    return f"Compiled {len(py_files)} Python modules, Node relay OK, 0 archived Pro imports, MIT LICENSE & Archive verified"


def test_02_dpapi_vault_sanitized_logger_and_golden_cases() -> str:
    with tempfile.TemporaryDirectory(prefix="t02_sec_") as td:
        vp = Path(td) / "vault.dpapi"
        secret = "sk-core-test-secret-778899"
        bk.save_llm_slot_api_key(1, "openai", secret, vault_path=vp, server_name="TestSrv")
        assert bk.get_llm_slot_api_key(1, "openai", vault_path=vp, server_name="TestSrv") == secret
        assert secret not in vp.read_bytes().decode("latin-1", errors="ignore")
        red = bk.vault.redact_secrets("Bearer tok_xyz_999 password=SuperSecret!123")
        assert "SuperSecret!123" not in red and "tok_xyz_999" not in red
        ldir = Path(td) / "Logs"
        bk.log_event("system", "t02", "ok", {"password": "HiddenPassword!9", "token": "Bearer secret_tok_88"}, log_dir=ldir)
        bk.log_error("t02_err", RuntimeError("boom"), log_dir=ldir, project_dir=Path(td))
        import mcp as _hro_l
        import mcp as _hoi_l
        _hro_l._audit_remote("test_conn", {"host": "127.0.0.1"}, app_root=Path(td))
        _hoi_l._audit_oi("probe", {"host": "127.0.0.1"}, app_root=Path(td))
        log_p = bk.hlog.events_log_path(ldir)
        assert log_p.name.startswith("cline_") and log_p.suffix == ".log", f"Expected cline_*.log, got {log_p.name}"
        assert not list(ldir.glob("*.jsonl")), f"Separate .jsonl files must NOT be created in Logs\\: {list(ldir.glob('*'))}"
        raw_log = log_p.read_text(encoding="utf-8")
        assert "HiddenPassword!9" not in raw_log and "secret_tok_88" not in raw_log
        assert "remote_ops" in raw_log and "open_interpreter" in raw_log and "t02_err" in raw_log
        ev_recs = bk.hlog.read_recent_events(limit=20, log_dir=ldir)
        assert len(ev_recs) >= 4, ev_recs
    gdoc = json.loads((TESTS_DIR / "regression_cases.json").read_text(encoding="utf-8"))
    cases = gdoc.get("cases", []) if isinstance(gdoc, dict) else gdoc
    assert len(cases) >= 10
    replay = bk.run_declarative_regression_cases(app_root=IDE_ROOT)
    assert replay["failed"] == 0 and replay["passed"] >= 10, replay
    return f"DPAPI vault (zero plaintext), sanitized logging & {replay['passed']}/{replay['total']} golden+learned regression cases replayed PASS"


def test_03_core_6_table_sqlite_schema_and_migration() -> str:
    with tempfile.TemporaryDirectory(prefix="t03_db_") as td:
        dbp = Path(td) / "hub.db"
        db.init_db(dbp)
        con = sqlite3.connect(str(dbp))
        try:
            tbls = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall())
            vt = con.execute("SELECT name FROM sqlite_master WHERE type IN ('view','trigger')").fetchall()
            ic = con.execute("PRAGMA integrity_check").fetchone()[0]
            fkc = con.execute("PRAGMA foreign_key_check").fetchall()
            con.execute("PRAGMA foreign_keys = ON;")
            fk_blocked = False
            try:
                con.execute("INSERT INTO tasks(project_id, task_dir, title) VALUES(99999, 'bad', 'Orphan')")
            except sqlite3.IntegrityError:
                fk_blocked = True
            # Verify workspaces.title (no 'name' col), workspaces.status, and (updated_by, updated_from, updated_at) last on EVERY table!
            for tbl_nm in tbls:
                tcols = [str(r[1]) for r in con.execute(f'PRAGMA table_info("{tbl_nm}")').fetchall()]
                assert tcols[-3:] == ["updated_by", "updated_from", "updated_at"], (tbl_nm, tcols)
            ws_cols = [str(r[1]) for r in con.execute('PRAGMA table_info("workspaces")').fetchall()]
            assert "title" in ws_cols and "name" not in ws_cols and "status" in ws_cols, ws_cols
            # Verify strict UNIQUE constraints on projects.title, workspaces.title, and (tasks.project_id, tasks.title)
            con.execute("INSERT INTO projects(folder_path, title) VALUES('C:/tmp/u1', 'UniqueProj')")
            proj_uniq_blocked = False
            try:
                con.execute("INSERT INTO projects(folder_path, title) VALUES('C:/tmp/u2', 'uniqueproj')")
            except sqlite3.IntegrityError:
                proj_uniq_blocked = True
            ws_uniq_blocked = False
            try:
                con.execute("INSERT INTO workspaces(canonical_key, title) VALUES('computer:dup', 'LOCALHOST')")
            except sqlite3.IntegrityError:
                ws_uniq_blocked = True
            pid_u = int(con.execute("SELECT id FROM projects WHERE title = 'UniqueProj'").fetchone()[0])
            con.execute("INSERT INTO tasks(project_id, task_dir, title) VALUES(?, 'C:/tmp/u1/t1', 'UniqueTask')", (pid_u,))
            task_uniq_blocked = False
            try:
                con.execute("INSERT INTO tasks(project_id, task_dir, title) VALUES(?, 'C:/tmp/u1/t2', 'uniquetask')", (pid_u,))
            except sqlite3.IntegrityError:
                task_uniq_blocked = True
            con.rollback()
        finally:
            con.close()
        assert tbls == ["enhancements", "llms", "projects", "settings", "tasks", "workspaces"], tbls
        assert not vt and str(ic).lower() == "ok" and not fkc and fk_blocked
        assert proj_uniq_blocked and ws_uniq_blocked and task_uniq_blocked, (proj_uniq_blocked, ws_uniq_blocked, task_uniq_blocked)
        loc = next((t for t in bk.list_targets_db(db_path=dbp) if t.get("short_name") == "localhost"), None)
        assert loc and loc.get("os_type") and loc.get("title") == "localhost", loc
        loc_conns = [
            t for t in bk.list_targets_db(parent_target_id=int(loc["id"]), db_path=dbp)
            if str(t.get("target_type") or "") == "connection"
        ]
        assert len(loc_conns) >= 1, f"Default localhost workspace must seed a real DB connection row: {loc_conns}"
        # Verify connection soft-delete -> restore -> hard-delete lifecycle directly in SQLite
        c_row = bk.upsert_child_service_db(
            int(loc["id"]), "Open Interpreter (Local)", target_type="connection",
            service_app="Open Interpreter (Local)", protocol="open-interpreter", db_path=dbp,
        )
        assert bk.soft_delete_entity("connection", int(c_row["id"]), db_path=dbp)["ok"] is True
        assert bk.restore_deleted_entity("connection", int(c_row["id"]), db_path=dbp)["ok"] is True
        assert bk.hard_delete_entity("connection", int(c_row["id"]), db_path=dbp)["status"] == "Deleted"
        # Verify updated_from captures host | program | module:calling_function AND Delete Forever marks status='Deleted' (never shown/restored)
        p_aud = bk.upsert_project_db(str(Path(td) / "AuditProj"), title="AuditProj", platform="Python", db_path=dbp)
        t_aud = bk.upsert_task_db(str(Path(td) / "AuditProj"), str(Path(td) / "AuditProj" / "Tasks" / "T_Aud"), title="AuditTask", db_path=dbp)
        uf_val = str(t_aud.get("updated_from") or "")
        assert " | " in uf_val and "test_03_core_6_table_sqlite_schema_and_migration" in uf_val, f"updated_from missing caller: {uf_val!r}"
        hd_res = bk.hard_delete_entity("task", int(t_aud["id"]), db_path=dbp)
        assert hd_res["ok"] and hd_res.get("status") == "Deleted", hd_res
        con_hd = sqlite3.connect(str(dbp))
        st_hd, st_at_hd, uf_hd, upd_at_hd = con_hd.execute(
            "SELECT status, status_at, updated_from, updated_at FROM tasks WHERE id = ?", (int(t_aud["id"]),)
        ).fetchone()
        for tbl_c in ("projects", "workspaces", "tasks", "llms", "settings", "enhancements"):
            tinfo_c = con_hd.execute(f'PRAGMA table_info("{tbl_c}")').fetchall()
            cnames_c = [str(r[1]) for r in tinfo_c]
            assert "is_deleted" not in cnames_c and "deleted_at" not in cnames_c, (tbl_c, cnames_c)
            if "status" in cnames_c:
                assert cnames_c[cnames_c.index("status") + 1] == "status_at", (tbl_c, cnames_c)
            for r_c in tinfo_c:
                if str(r_c[1]).endswith("_at"):
                    assert str(r_c[2]).upper() == "REAL", (tbl_c, r_c[1], r_c[2])
        con_hd.close()
        assert st_hd == "Deleted" and isinstance(st_at_hd, float) and st_at_hd > 0 and isinstance(upd_at_hd, float) and "test_03_core_6_table_sqlite_schema_and_migration" in str(uf_hd), (st_hd, st_at_hd, uf_hd, upd_at_hd)
        assert not any(int(t["id"]) == int(t_aud["id"]) for p in bk.query_projects_db(include_deleted=True, db_path=dbp) for t in (p.get("tasks") or []))
        assert not any(int(d["id"]) == int(t_aud["id"]) and d["entity_type"] == "task" for d in bk.list_deleted_entities(db_path=dbp))
        assert bk.restore_deleted_entity("task", int(t_aud["id"]), db_path=dbp)["ok"] is False
        con2 = sqlite3.connect(str(dbp))
        con2.execute("INSERT INTO projects(folder_path, title, platform) VALUES('C:/tmp/legacy', 'Leg', 'SysAdmin')")
        con2.execute("UPDATE settings SET value='3' WHERE key='schema_version'")
        con2.commit()
        con2.close()
        db.init_db(dbp)
        con3 = sqlite3.connect(str(dbp))
        pf = con3.execute("SELECT platform FROM projects WHERE title='Leg'").fetchone()[0]
        con3.close()
        assert pf == "IT Services", f"Expected SysAdmin migrated to IT Services, got {pf!r}"
    return "6-table Core SQLite schema, 0 views/triggers, FK enforcement, localhost seed & SysAdmin->IT Services migration OK"


def test_04_error_formatting_and_meipass_sanitizer() -> str:
    import ctypes
    import subprocess
    msg = bk.format_cli_error("ECONNREFUSED 127.0.0.1:8080\n    at B:/~BUN/root/cline.js:12:4")
    assert "B:/~BUN" not in msg and len(msg) > 5
    orig_mei = getattr(sys, "_MEIPASS", None)
    orig_frozen = getattr(sys, "frozen", None)
    try:
        sys._MEIPASS = r"C:\Temp\_MEI99999"
        os.environ["_MEIPASS2"] = r"C:\Temp\_MEI99999"
        os.environ["TCL_LIBRARY"] = r"C:\Temp\_MEI99999\tcl"
        cenv = hp.clean_subprocess_env()
        assert "_MEIPASS2" not in cenv and "TCL_LIBRARY" not in cenv and cenv.get("PYINSTALLER_RESET_ENVIRONMENT") == "1"
        # Verify isolated_child_dll_dir() strips inherited SetDllDirectoryW for child processes and restores parent
        if sys.platform == "win32":
            sys.frozen = True
            k32 = ctypes.windll.kernel32
            k32.SetDllDirectoryW(r"C:\Windows\Temp")
            try:
                with hp.isolated_child_dll_dir():
                    child_dir = subprocess.check_output(
                        [sys.executable, "-c", "import ctypes; b=ctypes.create_unicode_buffer(512); ctypes.windll.kernel32.GetDllDirectoryW(512, b); print(b.value)"],
                        text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    ).strip()
                assert child_dir == "", f"Child inherited DLL dir: {child_dir!r}"
                buf = ctypes.create_unicode_buffer(512)
                k32.GetDllDirectoryW(512, buf)
                assert buf.value == r"C:\Windows\Temp", f"Parent DLL dir not restored: {buf.value!r}"
            finally:
                k32.SetDllDirectoryW(None)
    finally:
        if orig_mei is None:
            if hasattr(sys, "_MEIPASS"):
                delattr(sys, "_MEIPASS")
        else:
            sys._MEIPASS = orig_mei
        if orig_frozen is None:
            if hasattr(sys, "frozen"):
                delattr(sys, "frozen")
        else:
            sys.frozen = orig_frozen
        os.environ.pop("_MEIPASS2", None)
        os.environ.pop("TCL_LIBRARY", None)
    # Verify cleanup_temp_artifacts removes session paths, stale app temp dirs & stale AI Primer Agent _MEI* orphans only
    with tempfile.TemporaryDirectory(prefix="t04_cleanup_") as td:
        troot = Path(td)
        old_ts = time.time() - 300.0
        reg_f = troot / "session_tmp.txt"
        reg_f.write_text("tmp", encoding="utf-8")
        hp.register_temp_path(reg_f)
        stale_app = troot / "hub_llm_disc_stale1"
        stale_app.mkdir()
        os.utime(stale_app, (old_ts, old_ts))
        stale_marked = troot / "_MEI000dead1"
        stale_marked.mkdir()
        (stale_marked / hp._MEI_MARKER_NAME).write_text("99999999", encoding="utf-8")
        (stale_marked / "dummy.dll").write_bytes(b"x")
        stale_legacy = troot / "_MEI000leg1"
        stale_legacy.mkdir()
        (stale_legacy / "VCRUNTIME140.dll").write_bytes(b"x")
        os.utime(stale_legacy, (old_ts, old_ts))
        foreign_mei = troot / "_MEI000other1"
        foreign_mei.mkdir()
        (foreign_mei / "other_app.pyd").write_bytes(b"x")
        os.utime(foreign_mei, (old_ts, old_ts))
        live_marked = troot / "_MEI000live1"
        live_marked.mkdir()
        (live_marked / hp._MEI_MARKER_NAME).write_text(str(os.getpid()), encoding="utf-8")
        res_cln = hp.cleanup_temp_artifacts(temp_dir=troot, include_stale_mei=True, min_age_sec=60.0)
        assert res_cln == {"session": 1, "app": 1, "mei": 2}, res_cln
        assert not reg_f.exists() and not stale_app.exists() and not stale_marked.exists() and not stale_legacy.exists()
        assert foreign_mei.is_dir() and live_marked.is_dir()

        # Verify hub_updater version compare, PE/SHA integrity, mock Release/main/Atom detection & atomic upgrade
        import workspace as _hupd
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        assert _hupd.parse_version("v2.1.0.0") == (2, 1) and _hupd.is_newer_version("v2.2.0", "2.1.0") is True
        assert _hupd.is_newer_version("2.1.0", "2.1.0") is False and _hupd.is_newer_version("2.0.9", "2.1.0") is False
        old_exe = troot / "AI_Primer_Agent.exe"
        old_exe.write_bytes(b"MZ" + b"OLD_EXE_DATA" * 100)
        new_bytes = b"MZ" + b"NEW_EXE_V29_" * 120
        stg_sample = troot / "sample.exe"
        stg_sample.write_bytes(new_bytes)
        new_git_sha, new_sha256 = _hupd.compute_git_blob_sha1(stg_sample), _hupd.compute_file_sha256(stg_sample)
        assert _hupd.verify_downloaded_exe(stg_sample, expected_size=len(new_bytes), expected_git_sha=new_git_sha, expected_sha256=new_sha256, min_bytes=64)[0]
        bad_f = troot / "bad.exe"
        bad_f.write_bytes(b"<!DOCTYPE html>404" * 20)
        assert not _hupd.verify_downloaded_exe(bad_f, min_bytes=64)[0]
        assert not _hupd.verify_downloaded_exe(stg_sample, expected_git_sha="0" * 40, min_bytes=64)[0]

        mode_box, port_box = ["release"], [0]

        class _MockGH(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _send(self, code: int, payload: bytes, ct: str = "application/json") -> None:
                self.send_response(code); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(payload))); self.end_headers(); self.wfile.write(payload)
            def do_GET(self):
                m, p = mode_box[0], self.path
                dl = f"http://127.0.0.1:{port_box[0]}/dl"
                if p == "/rel":
                    if m == "release":
                        self._send(200, json.dumps({"tag_name": "v2.9.0", "name": "v2.9.0", "published_at": "2027-01-05T12:00:00Z", "body": "Notes", "assets": [{"name": "AI_Primer_Agent.exe", "size": len(new_bytes), "digest": f"sha256:{new_sha256}", "browser_download_url": dl}]}).encode())
                    else:
                        self._send(404, b"")
                elif p == "/cnt":
                    if m == "ratelimit": self._send(403, b""); return
                    sha_o = _hupd.compute_git_blob_sha1(old_exe) if m == "same" else new_git_sha
                    self._send(200, json.dumps({"sha": sha_o, "size": len(new_bytes), "download_url": dl}).encode())
                elif p == "/cmt":
                    if m == "ratelimit": self._send(403, b""); return
                    dt_s = "2020-01-01T00:00:00Z" if m == "older" else "2099-01-01T00:00:00Z"
                    self._send(200, json.dumps([{"sha": "abc1234", "commit": {"message": "Build", "committer": {"date": dt_s}}}]).encode())
                elif p == "/raw":
                    self._send(200, (f'APP_VERSION = "{"2.9.1" if m == "ratelimit" else _hupd.APP_VERSION}"\n').encode(), "text/plain")
                elif p == "/atom":
                    self._send(200, b'<feed><entry><id>Commit/deadbeef</id><updated>2099-01-02T00:00:00Z</updated><title>Atom</title><link href="https://github.com/downsway-uk/AI-Primer-Agent"/></entry></feed>', "application/xml")
                elif p == "/dl":
                    self._send(200, new_bytes, "application/octet-stream")
                else:
                    self._send(404, b"")

        msrv = ThreadingHTTPServer(("127.0.0.1", 0), _MockGH)
        port_box[0] = msrv.server_address[1]
        bu = f"http://127.0.0.1:{port_box[0]}"
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            kw = dict(target_exe=old_exe, releases_api_url=f"{bu}/rel", exe_contents_api_url=f"{bu}/cnt", exe_commits_api_url=f"{bu}/cmt", raw_updater_url=f"{bu}/raw", atom_url=f"{bu}/atom", raw_exe_url=f"{bu}/dl")
            assert _hupd.check_for_app_update(**kw)["update_available"] is True
            mode_box[0] = "newer"; r_n = _hupd.check_for_app_update(**kw); assert r_n["update_available"] and r_n["source"] == "main"
            mode_box[0] = "same"; assert not _hupd.check_for_app_update(**kw)["update_available"]
            mode_box[0] = "older"; assert not _hupd.check_for_app_update(**kw)["update_available"]
            mode_box[0] = "ratelimit"; r_rl = _hupd.check_for_app_update(**kw); assert r_rl["update_available"] and r_rl["latest_version"] == "2.9.1"
            stg_d = troot / "upd_stg"
            stg_f = stg_d / "AI_Primer_Agent.exe.new"
            assert _hupd.download_update_exe(f"{bu}/dl", stg_f, expected_size=len(new_bytes), expected_git_sha=new_git_sha, expected_sha256=new_sha256, min_bytes=64)[0]
            ok_a, _, need_ex = _hupd.apply_downloaded_upgrade(stg_f, old_exe, is_frozen=False)
            assert ok_a and (not need_ex) and old_exe.read_bytes() == new_bytes and old_exe.with_suffix(".exe.bak").is_file()
            ps_txt = _hupd.build_windows_update_script(99999, old_exe, stg_f, stg_d)
            assert ps_txt.isascii() and "--post-upgrade" in ps_txt and "Move-Item" in ps_txt
        finally:
            msrv.shutdown()
            msrv.server_close()
    return "CLI error formatting, _MEIPASS isolator, temp cleanup & GitHub self-updater verified"


def test_05_isolated_cline_and_global_mode_sync() -> str:
    import subprocess
    import mcp as hdocs

    cdata = bk.portable_cline_data_dir(IDE_ROOT)
    assert str(Path.home() / ".cline").lower() not in str(cdata).lower()
    agents = bk.get_installed_agents()
    assert set(agents) <= {"Cline", "Direct Chat"}
    with tempfile.TemporaryDirectory(prefix="t05_mode_") as td:
        tmp = Path(td)
        fake_cd = tmp / "cline_data"
        (fake_cd / "settings").mkdir(parents=True)
        gs = fake_cd / "settings" / "global-settings.json"
        gs.write_text(json.dumps({"autoUpdateEnabled": True, "planActMode": "plan"}, indent=2), encoding="utf-8")
        assert bk.get_cline_mode(data_dir=fake_cd) == "Plan"
        bk.set_cline_mode("Act", data_dir=fake_cd)
        doc = json.loads(gs.read_text(encoding="utf-8"))
        assert doc["planActMode"] == "act" and doc["autoUpdateEnabled"] is True

        # Verify unified docs-hub MCP registry, per-server toggle, privacy guardrail, offline cache & Web Search air-gap sync
        reg_p = tmp / "Data" / "mcp_docs_registry.json"
        reg = hdocs.load_docs_registry(reg_p, create_if_missing=True)
        assert reg_p.is_file() and len(reg["mcpServers"]) == 11
        assert {
            "microsoft-learn", "ietf-rfc", "apple-docs", "context7", "tldr-docs", "cve-intel",
            "wordpress-docs", "python-docs", "php-docs", "linux-archwiki", "mdn-docs",
        }.issubset(reg["mcpServers"].keys())
        assert len(hdocs.get_enabled_tools(reg_p)) == 11
        # Toggle one server OFF in JSON -> omitted from tools/list & blocked cleanly on call
        reg["mcpServers"]["apple-docs"]["enabled"] = False
        reg_p.write_text(json.dumps(reg, indent=2), encoding="utf-8")
        en_names = {t["name"] for t in hdocs.get_enabled_tools(reg_p)}
        assert "docs_apple" not in en_names and len(en_names) == 10
        assert hdocs.dispatch_tool_call("docs_apple", {"query": "security"}, registry_path=reg_p)["ok"] is False
        # Project-type filter reduces context footprint cleanly
        wp_names = {t["name"] for t in hdocs.get_enabled_tools(reg_p, project_type="WordPress & Websites")}
        assert "docs_wordpress" in wp_names and "docs_php" in wp_names and "docs_mdn" in wp_names and "docs_python" not in wp_names
        # Secret-bearing query blocked before any outbound network call
        blk = hdocs.dispatch_tool_call("docs_ms_learn", {"query": "Bearer sk-secret-token-123"}, registry_path=reg_p)
        assert blk["ok"] is False and "privacy guardrail" in blk["text"].lower()
        # Offline cache serves TLDR with zero network required
        cdir = tmp / "Data" / "doc_cache"
        hdocs._cache_write("tldr/linux/demo_cmd.md", b"# demo_cmd\n> Offline cached command\n", cache_dir=cdir)
        t_res = hdocs.dispatch_tool_call("docs_tldr", {"command": "demo_cmd", "platform_os": "linux"}, registry_path=reg_p, cache_dir=cdir)
        assert t_res["ok"] is True and "Offline cached command" in t_res["text"]
        # Registration & Web Search ON/OFF air-gap synchronization in cline_mcp_settings.json
        bk.register_portable_web_search_mcp(IDE_ROOT, data_dir=fake_cd)
        mcp_f = hdocs.register_portable_docs_mcp(IDE_ROOT, data_dir=fake_cd)
        bk.set_web_search_enabled(False, data_dir=fake_cd)
        mc_off = json.loads(mcp_f.read_text(encoding="utf-8"))["mcpServers"]
        assert mc_off["web-search"]["disabled"] is True and mc_off["docs-hub"]["disabled"] is True
        bk.set_web_search_enabled(True, data_dir=fake_cd)
        mc_on = json.loads(mcp_f.read_text(encoding="utf-8"))["mcpServers"]
        assert mc_on["web-search"]["disabled"] is False and mc_on["docs-hub"]["disabled"] is False
        # Stdio JSON-RPC 2.0 handshake & tools/list verification
        env_m = os.environ.copy()
        env_m["DOCS_HUB_REGISTRY"] = str(reg_p)
        p_mcp = subprocess.Popen(
            [sys.executable, "-u", str(BIN_DIR / "mcp.py"), "--mode", "docs"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", env=env_m,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            assert p_mcp.stdin and p_mcp.stdout
            p_mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n")
            p_mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
            p_mcp.stdin.flush()
            r1 = json.loads(p_mcp.stdout.readline())
            r2 = json.loads(p_mcp.stdout.readline())
            assert r1["result"]["serverInfo"]["name"] == "ai-primer-agent-docs-hub"
            assert len(r2["result"]["tools"]) == 10
        finally:
            try:
                p_mcp.stdin.close()
                p_mcp.wait(timeout=3)
            except Exception:
                p_mcp.kill()
    return f"Isolated Cline ({cdata.name}), agents={agents}, planActMode & 11-repo docs-hub MCP verified"


def test_06_seven_project_types_it_services_and_templates() -> str:
    expected = ["IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET"]
    assert list(bk.PLATFORMS.keys()) == expected, list(bk.PLATFORMS.keys())
    assert bk.normalize_project_type("SysAdmin") == "IT Services"
    assert bk.normalize_project_type("powershell") == "PowerShell"
    assert proj.TEMPLATES_ROOT.resolve() == (IDE_ROOT / "Templates").resolve(), proj.TEMPLATES_ROOT
    assert (proj.TEMPLATES_ROOT / "IT Services" / "Project.md").is_file()
    assert (proj.TEMPLATES_ROOT / "PowerShell" / "Project.md").is_file()
    for pf in expected:
        pdir = proj.get_platform_template_dir(pf)
        for fn in ("Project.md", "Specifications.md", "Testing.md", "task_packs.json", ".clinerules", ".clineignore"):
            assert (pdir / fn).is_file(), f"Missing template {pf}/{fn}"
        r_tpl = (pdir / ".clinerules").read_text(encoding="utf-8").lower()
        assert "clean, compact, and succinct" in r_tpl, f"Missing clean/compact/succinct rule in {pf}/.clinerules"
    with tempfile.TemporaryDirectory(prefix="t06_proj_") as td:
        for pf, nm in (("IT Services", "ITOpsDemo"), ("PowerShell", "PsOpsDemo")):
            pdir = Path(td) / nm
            proj.create_project(str(pdir), pf, project_name=nm)
            v = proj.validate_project_folder(pdir)
            assert v["valid"], v
            pmd = (pdir / "Project.md").read_text(encoding="utf-8")
            assert "{{" not in pmd and pf in pmd
            rtxt = (pdir / ".clinerules").read_text(encoding="utf-8").lower()
            assert "clean, compact, and succinct" in rtxt, f"Missing coding rule in seeded {pf}/.clinerules"
            assert "docs-hub" in rtxt, f"Missing docs-hub routing guidance in seeded {pf}/.clinerules"
        # Verify Data\hub.db is the sole project registry (ensure_project_junction creates ZERO .project_link.json / junctions)
        fake_suite = Path(td) / "SuiteRoot"
        fake_projects = fake_suite / "Projects"
        fake_projects.mkdir(parents=True)
        ext_proj = Path(td) / "ExternalApps" / "ClientPortal"
        ext_proj.mkdir(parents=True)
        (ext_proj / "secret_marker.txt").write_text("external_only", encoding="utf-8")
        j1 = proj.ensure_project_junction(ext_proj, "ClientPortal", projects_root=fake_projects)
        assert j1["ok"] and j1["status"] == "db_only" and j1["link_path"] == "", j1
        assert list(fake_projects.iterdir()) == [], f"No .project_link.json or junctions may be created: {list(fake_projects.iterdir())}"
        # GitHub sync & audit MUST still exclude any legacy .project_link.json files cleanly
        (fake_projects / "ClientPortal.project_link.json").write_text(json.dumps({"target_path": str(ext_proj)}), encoding="utf-8")
        import workspace as hgh
        gh_dst = Path(td) / "GitHubMirror"
        (fake_suite / "README.md").write_text("# Demo\n", encoding="utf-8")
        sync_r = hgh.sync_workspace_to_github_folder(fake_suite, gh_dst, app_root=IDE_ROOT)
        assert sync_r["ok"] and not (gh_dst / "Projects" / "ClientPortal").exists() and not (gh_dst / "Projects" / "ClientPortal.project_link.json").exists(), sync_r
        # Verify cross-OS installers & POSIX-safe vault
        assert (IDE_ROOT / "install.ps1").is_file() and (IDE_ROOT / "install.sh").is_file() and (IDE_ROOT / "requirements.txt").is_file()
        assert "customtkinter" in (IDE_ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        vault_src = (IDE_ROOT / "bin" / "storage.py").read_text(encoding="utf-8")
        assert "if IS_WINDOWS:" in vault_src and "\nimport ctypes.wintypes" not in vault_src
        sh_txt = (IDE_ROOT / "install.sh").read_text(encoding="utf-8")
        assert sh_txt.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in sh_txt and "AI-Primer-Agent.git" in sh_txt
        assert "\r" not in sh_txt and sh_txt.count("\ncase ") == sh_txt.count("\nesac")
    return "All 8 Project Types (incl. 'IT Services' & 'PowerShell'), 8x6 templates, docs-hub rules, sole DB registry & cross-OS installers verified"


def test_07_core_it_services_ssh_winrm_rdp_and_wordpress() -> str:
    assert "rdp" in bk.TARGET_PROTOCOLS and "RDP" in bk.SERVICE_APPS
    for rel in (
        "SysAdmin/Windows/connect_rdp.ps1",
        "SysAdmin/Windows/connect_winrm.ps1",
        "SysAdmin/Windows/win-rm.ps1",
        "SysAdmin/bin/ssh-dpapi.ps1",
        "SysAdmin/bin/sysadmin-run.ps1",
        "Skills/app-owner-onboarding/SKILL.md",
        "Skills/cross-os-target-admin/SKILL.md",
        "Skills/powershell-scripting/SKILL.md",
        "Skills/bash-scripting/SKILL.md",
    ):
        assert (IDE_ROOT / rel).is_file(), f"Missing Core IT Services asset: {rel}"
    for sk in ("app-owner-onboarding", "cross-os-target-admin", "powershell-scripting", "bash-scripting"):
        assert (hp.get_portable_cline_home(IDE_ROOT) / "skills" / sk / "SKILL.md").is_file(), f"Missing synced skill {sk}"
    ob_txt = (IDE_ROOT / "Skills" / "app-owner-onboarding" / "SKILL.md").read_text(encoding="utf-8")
    for kw in ("Workflow A", "Workflow B", ".clinerules", ".clineignore", "Project.md", "Specifications.md", "Testing.md", "Zero Plaintext Secrets"):
        assert kw in ob_txt, f"Missing '{kw}' in app-owner-onboarding SKILL.md"
    # Verify 3rd-party tools live under Software\ while LocalLLM stays at root
    sw_dir = hp.get_software_dir(IDE_ROOT)
    assert sw_dir.is_dir(), f"Missing Software directory: {sw_dir}"
    for tool in ("Cline", "Git", "GitHubCLI", "NodeJS", "Thonny"):
        assert (sw_dir / tool).is_dir(), f"Missing Software\\{tool}"
    assert (IDE_ROOT / "LocalLLM").is_dir() and not (sw_dir / "LocalLLM").exists()
    sk_txt = (IDE_ROOT / "Skills" / "cross-os-target-admin" / "SKILL.md").read_text(encoding="utf-8")
    for kw in ("WinRM", "SSH", "RDP", "3389", "WordPress", "Get-WinEvent", "journalctl", "winget"):
        assert kw in sk_txt, f"Missing '{kw}' in cross-os-target-admin SKILL.md"
    for pf in bk.PLATFORMS:
        names = {s["name"] for s in hsk.resolve_skills_for_context(pf)}
        assert "app-owner-onboarding" in names and "cross-os-target-admin" in names and "sysadmin-it-discovery" in names, (pf, names)
    # Verify App Ownership Playbook & Shared Task Packs cover both onboarding and existing-app drift refresh
    import cline as _hpb
    for pf in bk.PLATFORMS:
        t_ids = {t["id"] for t in _hpb.list_playbooks(platform=pf, entity_type="task")}
        assert "app_owner_onboarding" in t_ids, (pf, t_ids)
    tp_doc = json.loads((IDE_ROOT / "Templates" / "_Common" / "task_packs.json").read_text(encoding="utf-8"))
    tp_ids = {p["pack_id"] for p in (tp_doc.get("packs") or [])}
    assert {"TP-COMMON-01", "TP-COMMON-07"}.issubset(tp_ids), tp_ids
    # OS-aware default scripting skill/tool checks: Windows -> PowerShell; Non-Windows -> Bash; Mixed -> Both
    win_names = {s["name"] for s in hsk.resolve_skills_for_context("Python", [{"os_type": "Windows 11", "protocol": "local"}])}
    lin_names = {s["name"] for s in hsk.resolve_skills_for_context("Python", [{"os_type": "Ubuntu Linux", "protocol": "ssh-dpapi"}])}
    mac_names = {s["name"] for s in hsk.resolve_skills_for_context("Python", [{"os_type": "macOS", "protocol": "ssh-dpapi"}])}
    mix_names = {s["name"] for s in hsk.resolve_skills_for_context("IT Services", [{"os_type": "Windows 11"}, {"os_type": "Debian Linux"}])}
    assert "powershell-scripting" in win_names and "bash-scripting" not in win_names, win_names
    assert "bash-scripting" in lin_names and "powershell-scripting" not in lin_names, lin_names
    assert "bash-scripting" in mac_names and "powershell-scripting" not in mac_names, mac_names
    assert "powershell-scripting" in mix_names and "bash-scripting" in mix_names, mix_names
    assert "PowerShell" in _hpb.default_services_for_project_type("Python", "Windows 11")
    assert "Bash Shell" in _hpb.default_services_for_project_type("Python", "Ubuntu Linux")
    return "Core IT Services (SSH/WinRM/RDP/WP), App Ownership Onboarding Skill/Template & OS-aware default skills verified"


def _verify_phases_1_2_3(tmp: Path) -> None:
    import subprocess
    import mcp as hrem
    import mcp as hoi
    import workspace as hcb

    def _mcp_tools(mode: str, expected_srv: str) -> set[str]:
        p = subprocess.Popen([sys.executable, "-u", str(BIN_DIR / "mcp.py"), "--mode", mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=_NO_WIN)
        try:
            assert p.stdin and p.stdout
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n" + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
            p.stdin.flush()
            r1, r2 = json.loads(p.stdout.readline()), json.loads(p.stdout.readline())
            assert r1["result"]["serverInfo"]["name"] == expected_srv
            return {t["name"] for t in r2["result"]["tools"]}
        finally:
            try:
                p.stdin.close(); p.wait(timeout=3)
            except Exception:
                p.kill()

    # Phase 1: Integrated Remote Access + remote-ops MCP
    assert hrem.test_remote_connectivity("127.0.0.1", protocol="local")["ok"] is True
    assert hrem.run_remote_command("127.0.0.1", "rm -rf /tmp/x", protocol="local", readonly=True, app_root=tmp)["ok"] is False
    fake_cd = tmp / "cline_data"
    assert "remote-ops" in json.loads(hrem.register_portable_remote_ops_mcp(IDE_ROOT, data_dir=fake_cd).read_text(encoding="utf-8"))["mcpServers"]
    assert _mcp_tools("remote", "ai-primer-agent-remote-ops") == {
        "remote_list_workspaces", "remote_test_connection", "remote_exec_command", "remote_open_desktop",
        "remote_transfer_file", "remote_tmux_send", "remote_tmux_capture",
    }

    # Phase 2: Open Interpreter Deploy scripts, surgical config.toml, talk guardrail & MCP
    for rel_oi in ("SysAdmin/OpenInterpreter/windows/deploy_open_interpreter.ps1", "SysAdmin/OpenInterpreter/linux/deploy_open_interpreter.sh", "Skills/open-interpreter-ops/SKILL.md"):
        assert (IDE_ROOT / rel_oi).is_file(), f"Missing Phase 2 asset: {rel_oi}"
    oi_cfg = tmp / "oi_home"
    oi_cfg.mkdir()
    (oi_cfg / "config.toml").write_text('model_provider = "network_ollama"\nmodel = "old"\n\n[model_providers.network_ollama]\nname = "Old"\nbase_url = "http://127.0.0.1:11434/v1"\nwire_api = "chat"\n\n[tui]\nscreen_reader_detection_done = true\n', encoding="utf-8")
    hoi.set_oi_instance_llm(oi_cfg, {"provider": "network_ollama", "model": "qwen4:35b", "base_url": "http://192.168.0.16:11434/v1", "name": "Dell-XEON"})
    assert (oi_cfg / "config.toml.bak").is_file() and hoi.read_oi_config(oi_cfg)["llm"]["model"] == "qwen4:35b"
    assert "screen_reader_detection_done = true" in (oi_cfg / "config.toml").read_text(encoding="utf-8")
    assert hoi.talk_to_open_interpreter("wipe disk now", host="localhost", readonly=True, app_root=tmp)["ok"] is False
    assert "open-interpreter" in json.loads(hoi.register_portable_open_interpreter_mcp(IDE_ROOT, data_dir=fake_cd).read_text(encoding="utf-8"))["mcpServers"]
    assert _mcp_tools("oi", "ai-primer-agent-open-interpreter") == {"oi_list_instances", "oi_probe_instance", "oi_configure_llm", "oi_talk", "oi_deploy_workspace"}

    # Phase 2b: Self-Repair Skill, MCP Server (read-only autoApprove), Auto-Regression Pack & Admin-Gated Lifecycle
    import mcp as hsr
    assert (IDE_ROOT / "Skills" / "self-repair-ops" / "SKILL.md").is_file()
    sr_mcp = json.loads(hsr.register_portable_self_repair_mcp(IDE_ROOT, data_dir=fake_cd).read_text(encoding="utf-8"))["mcpServers"]["self-repair"]
    assert set(sr_mcp["autoApprove"]) == set(hsr.READONLY_MCP_TOOLS), sr_mcp
    assert _mcp_tools("self-repair", "ai-primer-agent-self-repair") == {
        "self_repair_list_issues", "self_repair_inspect_issue", "self_repair_diagnose_environment",
        "self_repair_propose_fix", "self_repair_add_regression_case", "self_repair_run_tests",
        "self_repair_resolve_issue", "self_repair_rebuild_exe",
    }
    sr_root = tmp / "sr_ws"
    sr_proj = sr_root / "DemoProj"
    sr_proj.mkdir(parents=True, exist_ok=True)
    sr_iss = bk.record_auto_issue(
        project_dir=sr_proj, error_message="Bearer sr_tok_secret_999 boom in hub_backend.py",
        source="unit_test", project_name="DemoProj",
        db_path=sr_root / "Data" / "hub.db", log_dir=sr_root / "Logs", mirror_to_admin_root=False,
    )
    sr_dir = sr_iss["issue_dir"]
    sr_insp = hsr.inspect_issue(sr_dir, app_root=sr_root)
    assert sr_insp["ok"] is True and "sr_tok_secret_999" not in sr_insp["task_md"] and "hub_backend.py" in sr_insp["mentioned_source_files"], sr_insp
    assert hsr.add_regression_case(case_id="reg_bad", kind="sanitize_alias", spec={"input": "X", "expected": "NO"}, target="learned", app_root=sr_root)["ok"] is False
    sr_add = hsr.add_regression_case(case_id="reg_fix_demo", kind="callable_assert", spec={"callable": "workspace.sanitize_alias", "args": ["Test-Host"], "expected": "test-host"}, issue_id="1", target="learned", app_root=sr_root)
    assert sr_add["ok"] is True and any(Path(p).is_file() for p in sr_add["written_paths"]), sr_add
    assert hsr.run_declarative_regression_cases(app_root=sr_root, include_golden=False, case_id="reg_fix_demo")["passed"] == 1
    assert hsr.resolve_issue(issue_ref=sr_dir, resolution_summary="Fixed", regression_case_id="", app_root=sr_root)["ok"] is False
    sr_closed = hsr.resolve_issue(issue_ref=sr_dir, resolution_summary="Fixed & guarded", files_changed=["bin/hub_backend.py"], regression_case_id="reg_fix_demo", app_root=sr_root)
    assert sr_closed["ok"] is True and "Closed" in Path(sr_iss["md_path"]).read_text(encoding="utf-8"), sr_closed
    assert hsr.rebuild_exe_guarded(confirm_admin_approved=False, app_root=sr_root)["ok"] is False
    sr_exp = db.export_work_item_for_cline(Path(sr_dir), {"item_type": "Issue", "title": "Simulated Crash", "task_dir": sr_dir})
    assert "self-repair-ops" in sr_exp["prompt"] and "self_repair_add_regression_case" in Path(sr_exp["md_path"]).read_text(encoding="utf-8")
    # Dry-run remote deployment plans for Linux (SSH+SCP), macOS (SSH+SCP), Windows 11 (WinRM) & unsupported OS/device rejection
    dr_lin = hoi.deploy_oi_to_workspace("192.168.0.50", os_type="Linux", protocol="ssh-dpapi", model="qwen4:35b", base_url="http://192.168.0.16:11434/v1", dry_run=True, app_root=IDE_ROOT)
    assert dr_lin["ok"] is True and dr_lin["dry_run"] is True and "deploy_open_interpreter.sh" in dr_lin["script"] and "SCP" in dr_lin["stdout"], dr_lin
    dr_mac = hoi.deploy_oi_to_workspace("192.168.0.51", os_type="macOS", protocol="ssh-dpapi", dry_run=True, app_root=IDE_ROOT)
    assert dr_mac["ok"] is True and "macos" in dr_mac["script"].lower(), dr_mac
    dr_win = hoi.deploy_oi_to_workspace("192.168.0.52", os_type="Windows 11", protocol="winrm", dry_run=True, app_root=IDE_ROOT)
    assert dr_win["ok"] is True and "deploy_open_interpreter.ps1" in dr_win["script"] and "WINRM" in dr_win["summary"], dr_win
    dr_bad_proto = hoi.deploy_oi_to_workspace("192.168.0.52", os_type="Windows 11", protocol="rdp", dry_run=True, app_root=IDE_ROOT)
    assert dr_bad_proto["ok"] is False and "SSH" in dr_bad_proto["summary"] and "WinRM" in dr_bad_proto["summary"], dr_bad_proto
    for unsup_dev in ("Network Device", "Router / Switch / Firewall", "Printer / Peripheral", "Windows 10", "Windows Server"):
        dr_dev = hoi.deploy_oi_to_workspace("192.168.0.60", os_type=unsup_dev, protocol="ssh-dpapi", dry_run=True, app_root=IDE_ROOT)
        assert dr_dev["ok"] is False and "Windows 11, macOS, and Linux" in dr_dev["summary"], (unsup_dev, dr_dev)
    # Verify DPAPI encrypted remote credentials (zero plaintext bytes on disk + SSH askpass refuses host-key prompts)
    import storage as _hv
    v_tmp = tmp / "remote_cred.dpapi"
    secret_pw = "SuperSecret!RemotePass987"
    _hv.save_target_credential("192.168.0.77", 22, "ssh-dpapi", "opsuser", secret_pw, vault_path=v_tmp)
    raw_v = v_tmp.read_bytes()
    assert secret_pw.encode("utf-8") not in raw_v and b"opsuser" not in raw_v, "Vault must never store plaintext credentials!"
    got_c = _hv.get_target_credential("192.168.0.77", 22, "ssh-dpapi", vault_path=v_tmp)
    assert got_c["has_credential"] is True and got_c["user"] == "opsuser" and got_c["password"] == secret_pw, got_c
    assert hrem._run_ssh_askpass_mode(["Are you sure you want to continue connecting (yes/no)?"]) == 1
    assert _hv.delete_target_credential("192.168.0.77", 22, "ssh-dpapi", vault_path=v_tmp) is True
    assert _hv.has_target_credential("192.168.0.77", 22, "ssh-dpapi", vault_path=v_tmp) is False

    # Phase 3: Onboarding scan, managed Projects\<Name>\ & stripped Child app_profile.json
    wp_src = tmp / "ClientWP"
    wp_src.mkdir()
    (wp_src / "wp-config.php").write_text("<?php // wp", encoding="utf-8")
    (wp_src / "docker-compose.yml").write_text("services:\n  web:\n    image: nginx\n", encoding="utf-8")
    ob = hcb.analyze_project_onboarding_needs(wp_src, "WordPress & Websites", include_remote_access=False, include_open_interpreter=False)
    assert {"WordPress", "Docker / Compose"}.issubset(ob["detected_stacks"]) and "wp-project-triage" in ob["recommended_skills"] and "python-pro" in ob["recommended_skills"]
    assert not ({"cpp-pro", "csharp-expert", "cross-os-target-admin", "open-interpreter-ops"} & set(ob["recommended_skills"]))
    prov = hcb.provision_managed_project_workspace("Acme WP Site", "WordPress & Websites", wp_src, projects_root=tmp / "ManagedProjects", include_remote_access=False, include_local_llm=False, include_open_interpreter=False)
    assert prov["ok"] and Path(prov["profile_path"]).is_file() and (Path(prov["managed_dir"]) / "Project.md").is_file()
    prof = hcb.load_app_profile(prov["managed_dir"])
    assert prof and prof["include_python_core"] is True and prof["include_remote_access"] is False and "WordPress & Websites" in prof["project_types"] and "C / C++" not in prof["project_types"]
    assert (IDE_ROOT / "Scripts" / "build_child_exe.ps1").is_file()


def test_08_workspaces_multi_type_connectors_and_skills_sync() -> str:
    with tempfile.TemporaryDirectory(prefix="t08_ws_") as td:
        tmp = Path(td)
        dbp, pdir = tmp / "hub.db", tmp / "MultiApp"
        db.init_db(dbp)
        c = bk.upsert_target_db("computer", "web-01", host="10.0.0.10", os_type="Windows", protocol="rdp", port=3389, short_name="web01", db_path=dbp)
        s1 = bk.upsert_child_service_db(int(c["id"]), "WordPress", protocol="https", port=443, short_name="wp-live", db_path=dbp)
        s2 = bk.upsert_child_service_db(int(c["id"]), "MySQL", protocol="mysql", port=3306, short_name="wp-live", db_path=dbp)
        assert s1["short_name"] == "wp-live" and s2["short_name"] != "wp-live"
        proj.create_project(str(pdir), "Python", project_name="MultiApp")
        supp = hsk.supplement_project_connectors(pdir, ["Python", "WordPress & Websites"], enable_mcps=False)
        assert "cross-os-target-admin" in supp["synced_skills"] and "wp-project-triage" in supp["synced_skills"]
        rtxt = (pdir / ".clinerules").read_text(encoding="utf-8")
        assert "Default Cross-OS Target Administration Rules" in rtxt and "WordPress & Websites Rules" in rtxt
        _verify_phases_1_2_3(tmp)
    return "Workspaces, Remote Access MCP, Open Interpreter bridge & Profile-driven Onboarding/Child .exe verified"


def test_09_enhancements_backend_and_cline_regression_export() -> str:
    with tempfile.TemporaryDirectory(prefix="t09_enh_") as td:
        dbp = Path(td) / "hub.db"
        db.init_db(dbp)
        e1 = bk.upsert_enhancement(
            request_type="Error Report", title="LocalLLM toggle stall",
            description="Switch stayed amber on slow load",
            app_area="Active Workspace", ui_element="LocalLLM Toggle Switch (Offline / Active)",
            priority="High", db_path=dbp,
        )
        e2 = bk.upsert_enhancement(
            request_type="Enhancement Request", title="RDP quick launch",
            description="Launch mstsc from IT Services",
            app_area="IT Services (Localhost / SSH / WinRM / RDP)", ui_element="Remote RDP (Windows :3389 / mstsc)",
            priority="Medium", db_path=dbp,
        )
        assert isinstance(e1["created_at"], float) and e1["created_at"] > 0 and e1["closed_at"] is None
        assert isinstance(e1["status_at"], float) and e1["status_at"] > 0
        ex = bk.export_enhancements_for_cline(Path(td) / "queue", db_path=dbp)
        assert ex["count"] == 2 and Path(ex["md_path"]).is_file() and Path(ex["json_path"]).is_file()
        md = Path(ex["md_path"]).read_text(encoding="utf-8")
        assert "tests/test_dev_hub.py" in md and "tests/hub_regression_runner.py" in md and "LocalLLM toggle stall" in md
        cl = bk.close_enhancement(int(e1["id"]), notes="Resolved", db_path=dbp)
        assert cl["status"] == "Closed" and isinstance(cl["closed_at"], float) and cl["closed_at"] > 0
        assert isinstance(cl["status_at"], float) and cl["status_at"] >= e1["status_at"]
        ro = bk.reopen_enhancement(int(e1["id"]), db_path=dbp)
        assert ro["status"] == "Open" and ro["closed_at"] is None
    return "Enhancements CRUD, auto Created/Closed timestamps & Cline + Regression Pack export verified"


def test_10_auto_router_ollama_schema_and_thinking_filter() -> str:
    assert mcp_proxy.normalize_json_schema({"type": "object"})["properties"] == {}
    bad_tools = [{"type": "function", "function": {"name": "get_status", "parameters": {"type": "object"}}}]
    norm = ar.sanitize_openai_tools_payload({"tools": bad_tools})
    assert norm["tools"][0]["function"]["parameters"]["properties"] == {}
    tf = ar._ThinkingStreamFilter(hide_thinking=True)
    o1, t1 = tf.process_sse_data_json({"choices": [{"index": 0, "delta": {"reasoning_content": "step1"}, "finish_reason": None}]})
    o2, _ = tf.process_sse_data_json({"choices": [{"index": 0, "delta": {"content": "<think>internal</think>Final"}, "finish_reason": None}]})
    assert o1 is None and t1 and o2["choices"][0]["delta"]["content"] == "Final"
    assert ar.strip_thinking_from_text("<think>abc</think>Done") == "Done"
    # Smart privacy guardrail: docs & unit-test fixtures must NOT block Cloud failover; real secrets & sensitive user prompts MUST!
    assert ar.is_payload_sensitive("Review the folders and files in this project.", "README mentions DPAPI, password policy, token redaction") is False
    assert ar.is_payload_sensitive("Update docs", 'secret = "sk-core-test-secret-778899"\npassword=SuperSecret!123') is False
    assert ar.is_payload_sensitive("Check my password on server", "Check my password on server") is True
    assert ar.is_payload_sensitive("Summarize this", "Authorization: " + "Bearer tok_super_secret_1234567890") is True
    assert ar.is_payload_sensitive("Summarize this", "key=" + "sk-live-" + "secret1234567890abcdef") is True
    # Non-sensitive >32k session reading a real secret in tool output must redact it before Cloud (never stall on 32k Local/LAN)
    big_tool_body = {
        "messages": [
            {"role": "user", "content": "Update the project docs."},
            {"role": "tool", "content": ("code line " * 14000) + "\nkey=" + "sk-live-" + "secret1234567890abcdef"},
        ]
    }
    ladder_red, why_red, _et_r, is_s_r = ar.build_failover_ladder(
        big_tool_body,
        [
            {"slot": 1, "name": "L1", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:1/v1", "model": "m1", "context_window": 32768, "enabled": 1},
            {"slot": 2, "name": "L2", "tier": "LAN", "provider": "openai", "base_url": "http://127.0.0.1:2/v1", "model": "m2", "context_window": 32768, "enabled": 1},
            {"slot": 3, "name": "L3", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "m3", "context_window": 1000000, "enabled": 1},
        ],
        {1: ("green", "OK"), 2: ("green", "OK"), 3: ("green", "OK")},
    )
    assert (not is_s_r) and [int(s["slot"]) for s in ladder_red] == [3] and "redacted" in why_red.lower(), (ladder_red, why_red)
    red_body = ar.redact_tool_secrets_for_cloud(big_tool_body)
    assert "sk-live-secret1234567890abcdef" not in red_body["messages"][1]["content"] and "[REDACTED_SECRET]" in red_body["messages"][1]["content"]
    # Strictly sensitive >32k user prompt with only 32k Local/LAN slots must fail fast instead of looping 400 / 300s timeout
    ladder_blk, why_blk, _et_b, is_s_b = ar.build_failover_ladder(
        {"messages": [{"role": "user", "content": "Check my password " + ("x" * 130000)}]},
        [
            {"slot": 1, "name": "L1", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:1/v1", "model": "m1", "context_window": 32768, "enabled": 1},
            {"slot": 2, "name": "L2", "tier": "LAN", "provider": "openai", "base_url": "http://127.0.0.1:2/v1", "model": "m2", "context_window": 32768, "enabled": 1},
            {"slot": 3, "name": "L3", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "m3", "context_window": 1000000, "enabled": 1},
        ],
        {1: ("green", "OK"), 2: ("green", "OK"), 3: ("green", "OK")},
    )
    assert is_s_b and ladder_blk == [] and "exceeds all Local/LAN context windows" in why_blk, (ladder_blk, why_blk)
    # Failover ladder must retain remaining healthy slots as failover tail when preferred slot times out!
    mock_slots = [
        {"slot": 1, "name": "L1", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:1/v1", "model": "m1", "context_window": 32768, "enabled": 1},
        {"slot": 2, "name": "L2", "tier": "LAN", "provider": "openai", "base_url": "http://127.0.0.1:2/v1", "model": "m2", "context_window": 32768, "enabled": 1},
        {"slot": 3, "name": "L3", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "m3", "context_window": 1000000, "enabled": 1},
    ]
    ladder, _why, _et, is_s = ar.build_failover_ladder(
        {"messages": [{"role": "system", "content": "DPAPI password policy docs " + ("doc " * 9000)}, {"role": "user", "content": "Review all files and refactor diagnostics in this codebase" + (" details" * 40)}]},
        mock_slots, {1: ("green", "OK"), 2: ("green", "OK"), 3: ("green", "OK")},
        live_ctx_map={1: 8192, 2: 32768, 3: 1000000},
    )
    assert (not is_s) and [int(s["slot"]) for s in ladder] == [2, 3], f"Unexpected failover ladder: {[s['slot'] for s in ladder]}"

    class _H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            assert body["tools"][0]["function"]["parameters"]["properties"] == {}
            resp = json.dumps({"id": "c1", "choices": [{"index": 0, "message": {"role": "assistant", "content": "<think>t</think>OK"}, "finish_reason": "stop"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        rtr = ar.AutoRouterServer(
            slots_provider=lambda: [{"slot": 1, "name": "MockL1", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "mock-m", "context_window": 32768, "enabled": 1}],
            states_provider=lambda: {1: ("green", "Ready")},
            show_thinking_provider=lambda: False,
        )
        rtr.start()
        try:
            req = urllib.request.Request(
                f"{rtr.base_url}/chat/completions",
                data=json.dumps({"model": "auto-router", "messages": [{"role": "user", "content": "Hi"}], "tools": bad_tools}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                got = json.loads(resp.read().decode("utf-8"))
            assert got["choices"][0]["message"]["content"] == "OK", got
        finally:
            rtr.stop()
        # Verify real timeout failover: Slot 2 stalls > upstream_timeout -> Auto-Router fails over cleanly to Slot 1!
        class _SlowH(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                time.sleep(2.0)

        slow_srv = ThreadingHTTPServer(("127.0.0.1", 0), _SlowH)
        threading.Thread(target=slow_srv.serve_forever, daemon=True).start()
        try:
            slow_port = slow_srv.server_address[1]
            rtr2 = ar.AutoRouterServer(
                slots_provider=lambda: [
                    {"slot": 1, "name": "FastLocal", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "mock-m", "context_window": 32768, "enabled": 1},
                    {"slot": 2, "name": "SlowLAN", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{slow_port}/v1", "model": "slow-m", "context_window": 32768, "enabled": 1},
                ],
                states_provider=lambda: {1: ("green", "Ready"), 2: ("green", "Ready")},
                show_thinking_provider=lambda: False,
                upstream_timeout=0.6,
            )
            rtr2.start()
            try:
                req2 = urllib.request.Request(
                    f"{rtr2.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "messages": [{"role": "user", "content": "@lan " + ("review code " * 25)}], "tools": bad_tools}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req2, timeout=6.0) as resp2:
                    got2 = json.loads(resp2.read().decode("utf-8"))
                    slot_hdr = resp2.headers.get("X-Auto-Router-Slot")
                assert got2["choices"][0]["message"]["content"] == "OK" and slot_hdr == "1", (got2, slot_hdr)
            finally:
                rtr2.stop()
        finally:
            slow_srv.shutdown()
            slow_srv.server_close()

        # Verify Gemini /v1beta/openai payload sanitizer (prevents HTTP 400 Bad Request), HTTP 400 failover & exchange logging!
        g_clean = ar.sanitize_payload_for_provider(
            {
                "model": "gemini-2.5", "stream": True,
                "stream_options": {"include_usage": True}, "store": True, "parallel_tool_calls": True,
                "max_completion_tokens": 4096,
                "messages": [{"role": "developer", "content": "sys"}, {"role": "user", "content": "hi"}],
                "tools": [{"type": "function", "function": {
                    "name": "run_commands", "strict": True,
                    "parameters": {
                        "$schema": "http://json-schema.org/draft-07/schema#",
                        "type": "object", "additionalProperties": False,
                        "properties": {"cmd": {"type": ["string", "null"], "default": "", "const": "x"}},
                    },
                }}],
            },
            provider="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        )
        assert "stream_options" not in g_clean and "store" not in g_clean and "parallel_tool_calls" not in g_clean
        assert g_clean.get("max_tokens") == 4096 and "max_completion_tokens" not in g_clean
        assert g_clean["messages"][0]["role"] == "system"
        g_params = g_clean["tools"][0]["function"]["parameters"]
        assert "$schema" not in g_params and "additionalProperties" not in g_params
        assert g_params["properties"]["cmd"]["type"] == "string" and "default" not in g_params["properties"]["cmd"]

        # Verify Gemini thought_signature capture (SSE & JSON) + re-injection + cross-model bypass sentinel!
        sig_cache: dict[str, dict] = {}
        idx_map: dict[int, str] = {}
        ar._capture_thought_signatures(
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_gem_1", "extra_content": {"google": {"thought_signature": "ENC_SIG_ABC123"}}}]}}]},
            sig_cache, idx_to_id=idx_map,
        )
        assert sig_cache.get("call_gem_1", {}).get("google", {}).get("thought_signature") == "ENC_SIG_ABC123"
        g_turn2 = ar.sanitize_payload_for_provider(
            {
                "model": "gemini-4-neon",
                "messages": [
                    {"role": "user", "content": "check files"},
                    # Turn 1 from Local Qwen (no thought_signature) -> must receive official bypass sentinel
                    {"role": "assistant", "content": None, "tool_calls": [{"id": "call_local_0", "type": "function", "function": {"name": "read_files", "arguments": "{}"}}]},
                    {"role": "tool", "tool_call_id": "call_local_0", "content": "ok"},
                    # Turn 2 from Gemini (Cline stripped extra_content) -> must re-inject cached ENC_SIG_ABC123!
                    {"role": "assistant", "content": None, "tool_calls": [{"id": "call_gem_1", "type": "function", "function": {"name": "run_commands", "arguments": "{}"}}]},
                    {"role": "tool", "tool_call_id": "call_gem_1", "content": "done"},
                ],
            },
            provider="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
            thought_sig_cache=sig_cache,
        )
        assert g_turn2["messages"][1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "skip_thought_signature_validator"
        assert g_turn2["messages"][3]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "ENC_SIG_ABC123"

        # Context-escalated 39k-token request must NOT include 32k slots in failover ladder
        ladder_big, _, est_big, _ = ar.build_failover_ladder(
            {"messages": [{"role": "user", "content": "A" * 130000}]},
            [
                {"slot": 1, "name": "Local32k", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "qwen-local", "enabled": 1, "context_window": 32768},
                {"slot": 3, "name": "Cloud1M", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-4-neon", "enabled": 1, "context_window": 1000000},
            ],
            {1: ("green", "Ready"), 3: ("green", "Ready")},
        )
        assert est_big > 32768 and [s["slot"] for s in ladder_big] == [3], (est_big, ladder_big)

        # KV-cache sticky routing keeps multi-tool turns on fast Local GPU instead of bouncing to slow LAN
        ladder_sticky, why_sticky, _, _ = ar.build_failover_ladder(
            {"messages": [
                {"role": "user", "content": "Review the project files"},
                {"role": "tool", "content": "ok"},
                {"role": "tool", "content": "ok"},
                {"role": "tool", "content": "ok"},
            ]},
            [
                {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "qwen-local", "enabled": 1, "context_window": 32768},
                {"slot": 2, "name": "LAN", "tier": "LAN", "provider": "openai", "base_url": "http://192.168.0.16:11434/v1", "model": "qwen-lan", "enabled": 1, "context_window": 32768},
            ],
            {1: ("green", "Ready"), 2: ("green", "Ready")},
        )
        assert [s["slot"] for s in ladder_sticky[:2]] == [1, 2] and "sticky" in why_sticky.lower(), (ladder_sticky, why_sticky)

        # Verify HTTP 400 from Slot 2 triggers full error-body exchange log AND automatic failover to Slot 1!
        class _Bad400H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                b = json.dumps({"error": {"message": "Unknown field stream_options"}}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        bad400_srv = ThreadingHTTPServer(("127.0.0.1", 0), _Bad400H)
        threading.Thread(target=bad400_srv.serve_forever, daemon=True).start()
        try:
            b_port = bad400_srv.server_address[1]
            ex_log: list[dict] = []
            rtr3 = ar.AutoRouterServer(
                slots_provider=lambda: [
                    {"slot": 1, "name": "FastLocal", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "mock-m", "context_window": 32768, "enabled": 1},
                    {"slot": 2, "name": "Bad400Slot", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{b_port}/v1", "model": "bad-m", "context_window": 32768, "enabled": 1},
                ],
                states_provider=lambda: {1: ("green", "Ready"), 2: ("green", "Ready")},
                show_thinking_provider=lambda: False,
                on_exchange=lambda rec: ex_log.append(rec),
            )
            rtr3.start()
            try:
                req3 = urllib.request.Request(
                    f"{rtr3.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "messages": [{"role": "user", "content": "@lan test 400 failover"}], "tools": bad_tools}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req3, timeout=5.0) as resp3:
                    got3 = json.loads(resp3.read().decode("utf-8"))
                    s_hdr3 = resp3.headers.get("X-Auto-Router-Slot")
                assert got3["choices"][0]["message"]["content"] == "OK" and s_hdr3 == "1", (got3, s_hdr3)
                assert len(ex_log) == 2 and ex_log[0]["status"] == 400 and "stream_options" in ex_log[0]["error_body"] and ex_log[1]["ok"] is True
            finally:
                rtr3.stop()
        finally:
            bad400_srv.shutdown()
            bad400_srv.server_close()
        # Option A Automatic Context Management: hardware limits, managed LocalLLM auto-grow & rollback, external guard & compaction
        init_hi, max_hi = pllm.compute_local_ctx_limits({"ram_total_gb": 64.0, "vram_total_gb": 16.0}, model_size_gb=15.7, n_ctx_train=262144)
        assert init_hi == 32768 and max_hi == 131072, (init_hi, max_hi)
        init_gpu, max_gpu = pllm.compute_local_ctx_limits({"ram_total_gb": 64.0, "vram_total_gb": 24.0}, model_size_gb=8.0, n_ctx_train=262144)
        assert init_gpu == 65536 and max_gpu == 131072, (init_gpu, max_gpu)
        init_lo, max_lo = pllm.compute_local_ctx_limits({"ram_total_gb": 12.0, "vram_total_gb": 4.0}, model_size_gb=10.0, n_ctx_train=131072)
        assert init_lo == 16384 and max_lo == 32768, (init_lo, max_lo)
        with tempfile.TemporaryDirectory(prefix="t10_ctx_") as ctd:
            ok_ext, _, msg_ext = pllm.expand_portable_llm_context(
                Path(ctd), {"slot": 2, "name": "LAN Ollama", "tier": "LAN", "base_url": "http://192.168.0.16:11434/v1", "model": "qwen3"}, 45000,
            )
            assert ok_ext is False and "external" in msg_ext.lower()
            started_ctxs: list[int] = []
            ok_grow, new_c, _ = pllm.expand_portable_llm_context(
                Path(ctd), {"slot": 1, "name": "LocalLLM", "tier": "Local", "base_url": "http://127.0.0.1:8080/v1", "model": "qwen3"}, 38000,
                hw_override={"ram_total_gb": 64.0, "vram_total_gb": 16.0},
                meta_reader=lambda _p: (started_ctxs[-1] if started_ctxs else 32768, 262144),
                starter=lambda _r, **kw: (started_ctxs.append(int(kw["ctx_size"])), "ok")[1],
                stopper=lambda _r, **_kw: True, ready_checker=lambda _r, _p: True, wait_ready_sec=1.0,
            )
            assert ok_grow is True and new_c == 65536 and started_ctxs == [65536], (ok_grow, new_c, started_ctxs)
            rb_ctxs: list[int] = []
            def _fail_64k(_r, **kw):
                c = int(kw["ctx_size"])
                rb_ctxs.append(c)
                if c > 32768:
                    raise RuntimeError("VRAM OOM")
                return "rolled back"
            ok_rb, prev_c, msg_rb = pllm.expand_portable_llm_context(
                Path(ctd), {"slot": 1, "name": "LocalLLM", "tier": "Local", "base_url": "http://127.0.0.1:8080/v1", "model": "qwen3"}, 38000,
                hw_override={"ram_total_gb": 64.0, "vram_total_gb": 16.0},
                meta_reader=lambda _p: (32768, 262144), starter=_fail_64k,
                stopper=lambda _r, **_kw: True, ready_checker=lambda _r, _p: True, wait_ready_sec=1.0,
            )
            assert ok_rb is False and prev_c == 32768 and rb_ctxs == [65536, 32768] and "rolled back" in msg_rb.lower()

        big_tool_dump = "match line: Archive/Pro_Edition_Deprecated/file.md\n" * 2800
        oversized_msgs = [
            {"role": "system", "content": "You are Cline."},
            {"role": "user", "content": "Review the folders and files in this project."},
            {"role": "assistant", "content": "<think>long reasoning " + ("x" * 6000) + "</think>Checking.", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "search_codebase", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": big_tool_dump},
            {"role": "assistant", "content": "Reading README.", "tool_calls": [{"id": "c2", "type": "function", "function": {"name": "read_files", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c2", "content": "README short."},
            {"role": "assistant", "content": "Reading Testing.md.", "tool_calls": [{"id": "c3", "type": "function", "function": {"name": "read_files", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c3", "content": "Testing.md short."},
        ]
        comp_body, comp_info = ar.compact_payload_for_context({"model": "auto-router", "messages": oversized_msgs}, 32768)
        assert comp_info["compacted"] is True and comp_info["before_tokens"] > 35000 and comp_info["after_tokens"] < 26000, comp_info
        assert comp_body["messages"][0]["content"] == "You are Cline." and comp_body["messages"][-1]["content"] == "Testing.md short."

        # Verify chunked KV-cache sticky compaction (preserves >=12 msgs, Act mode, edited files & stable prefix across turns)
        long_msgs = [
            {"role": "system", "content": "You are Cline."},
            {"role": "user", "content": "Read cline_request.md and present a plan in Plan mode."},
            {"role": "assistant", "content": "Here is the plan."},
            {"role": "user", "content": "<mode_notice>The user switched from plan mode to act mode before sending this message.</mode_notice>\nProceed."},
        ]
        for turn_i in range(36):
            cid = f"tc_{turn_i}"
            long_msgs.append({
                "role": "assistant",
                "content": f"Step {turn_i} editing bin/mod_{turn_i}.py " + ("detail " * 260),
                "tool_calls": [{"id": cid, "type": "function", "function": {"name": "editor", "arguments": json.dumps({"path": f"bin/mod_{turn_i}.py"})}}],
            })
            long_msgs.append({"role": "tool", "tool_call_id": cid, "content": f"Edited bin/mod_{turn_i}.py\n" + ("ok line " * 320)})
        anc_cache: dict = {}
        c1_body, c1_info = ar.compact_payload_for_context({"model": "auto-router", "messages": long_msgs}, 32768, anchor_cache=anc_cache)
        assert c1_info["compacted"] and c1_info["folded_turns"] > 0 and len(c1_body["messages"]) >= 14, (c1_info, len(c1_body["messages"]))
        fold_txt = str(c1_body["messages"][2].get("content") or "")
        assert "ACT MODE" in fold_txt and "bin/mod_0.py" in fold_txt, fold_txt
        # Next turn appends 2 messages: sticky anchor MUST reuse the exact same compacted prefix byte-for-byte!
        long_msgs_t2 = list(long_msgs) + [
            {"role": "assistant", "content": "Running tests."},
            {"role": "user", "content": "Continue."},
        ]
        c2_body, c2_info = ar.compact_payload_for_context({"model": "auto-router", "messages": long_msgs_t2}, 32768, anchor_cache=anc_cache)
        assert c2_info.get("reused_anchor") is True and c2_body["messages"][:3] == c1_body["messages"][:3], c2_info

        # Context-aware secret scanner: ignore regex definitions & fake_key fixtures, catch real Google API key
        assert ar._find_real_secret_matches('_SECRET_VALUE_RE = re.compile(r"(?:AIza|sk-)[0-9A-Za-z_-]{25,}")') == []
        assert ar._find_real_secret_matches('fake_key = "' + 'AIza' + 'SyA1B2C3D4E5F6G7H8I9J0K1L2M3N4O5"') == []
        assert len(ar._find_real_secret_matches('LIVE_KEY = "' + 'AIza' + 'SyQ9W8E7R6T5Y4U3I2O1P0A9S8D7F6G5"')) == 1

        # Local/LAN tool-schema pruning drops unused multi-agent tools while keeping core/MCP tools
        sample_tools = [
            {"type": "function", "function": {"name": "read_files", "parameters": {}}},
            {"type": "function", "function": {"name": "team_create", "parameters": {}}},
            {"type": "function", "function": {"name": "spawn_agent", "parameters": {}}},
            {"type": "function", "function": {"name": "ux_verifier", "parameters": {}}},
        ]
        pruned_b, n_pruned = ar.prune_unused_local_tools({"messages": [{"role": "user", "content": "Fix bug"}], "tools": sample_tools}, is_cloud=False)
        assert n_pruned == 3 and [t["function"]["name"] for t in pruned_b["tools"]] == ["read_files"]
        kept_b, n_kept = ar.prune_unused_local_tools({"messages": [{"role": "user", "content": "Use team_create"}], "tools": sample_tools}, is_cloud=False)
        assert n_kept == 0 and len(kept_b["tools"]) == 4

        # Zero active/online LLMs: build_failover_ladder MUST NOT route to red/amber offline slots, and AutoRouterServer responds cleanly!
        off_slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:1/v1", "model": "m1", "context_window": 32768, "enabled": 1},
            {"slot": 2, "name": "LAN", "tier": "LAN", "provider": "openai", "base_url": "http://127.0.0.1:2/v1", "model": "m2", "context_window": 32768, "enabled": 1},
        ]
        lad_off, why_off, _et_off, _is_off = ar.build_failover_ladder(
            {"messages": [{"role": "user", "content": "Hello"}]},
            off_slots,
            {1: ("red", "Offline (stopped)"), 2: ("amber", "Model unavailable")},
        )
        assert lad_off == [] and "no active (online)" in why_off.lower(), (lad_off, why_off)
        rtr_off = ar.AutoRouterServer(
            slots_provider=lambda: off_slots,
            states_provider=lambda: {1: ("red", "Offline (stopped)"), 2: ("amber", "Model unavailable")},
            show_thinking_provider=lambda: False,
        )
        rtr_off.start()
        try:
            req_off = urllib.request.Request(
                f"{rtr_off.base_url}/chat/completions",
                data=json.dumps({"model": "auto-router", "messages": [{"role": "user", "content": "Hello"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_off, timeout=5.0) as resp_off:
                doc_off = json.loads(resp_off.read().decode("utf-8"))
            reply_off = str(doc_off["choices"][0]["message"]["content"])
            assert "No active (online) LLM" in reply_off, doc_off
        finally:
            rtr_off.stop()

        for mode_exp, want_calls in ((True, 1), (False, 1)):
            exp_calls: list[int] = []
            rtr_ctx = ar.AutoRouterServer(
                slots_provider=lambda: [{"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "mock-m", "context_window": 32768, "enabled": 1}],
                states_provider=lambda: {1: ("green", "Ready")}, show_thinking_provider=lambda: False,
                local_ctx_expander=lambda s, req_t, ok=mode_exp: (exp_calls.append(req_t), (ok, 65536 if ok else 32768, "ok"))[1],
            )
            rtr_ctx.start()
            try:
                bk._LIVE_CTX_CACHE.pop(1, None)
                req_ctx = urllib.request.Request(
                    f"{rtr_ctx.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "messages": oversized_msgs, "tools": bad_tools}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req_ctx, timeout=5.0) as resp_ctx:
                    assert json.loads(resp_ctx.read().decode("utf-8"))["choices"][0]["message"]["content"] == "OK"
                assert len(exp_calls) == want_calls
            finally:
                rtr_ctx.stop()
                bk._LIVE_CTX_CACHE.pop(1, None)

        # 3) External Ollama /api/chat sticky num_ctx (32k->64k, cap 131k), OOM 500 fallback & live thought-loop breaker
        oll_ctxs: list[int] = []
        oll_oom = [False]
        class _MockOll(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _send(self, code, obj):
                b = json.dumps(obj).encode("utf-8")
                self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def do_GET(self):
                self._send(200, {"models": [{"name": "qwen3-lan", "context_length": 32768}]}) if self.path.startswith("/api/ps") else self._send(404, {})
            def do_POST(self):
                bo = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8") or "{}")
                if self.path.startswith("/api/show"):
                    return self._send(200, {"model_info": {"qwen3.context_length": 262144}})
                if self.path.startswith("/api/chat"):
                    nc = int((bo.get("options") or {}).get("num_ctx") or 0)
                    oll_ctxs.append(nc)
                    if oll_oom[0] and nc >= 65536:
                        return self._send(500, {"error": "out of memory"})
                    if bo.get("stream"):
                        self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.end_headers()
                        if any("LOOP_TEST" in str(m.get("content") or "") for m in (bo.get("messages") or [])):
                            try:
                                for _ in range(12):
                                    self.wfile.write((json.dumps({"message": {"role": "assistant", "thinking": "Wait let me double check the exact same directory structure again. "}, "done": False}) + "\n").encode("utf-8")); self.wfile.flush()
                            except OSError:
                                pass
                        else:
                            self.wfile.write((json.dumps({"message": {"role": "assistant", "thinking": "Checking..."}, "done": False}) + "\n" + json.dumps({"message": {"role": "assistant", "content": "OLLAMA_OK"}, "done": True, "done_reason": "stop"}) + "\n").encode("utf-8")); self.wfile.flush()
                        return
                    return self._send(200, {"message": {"role": "assistant", "content": "OLLAMA_OK"}, "done": True, "done_reason": "stop"})
                self._send(404, {})

        oll_srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockOll)
        threading.Thread(target=oll_srv.serve_forever, daemon=True).start()
        try:
            op = oll_srv.server_address[1]
            oll_slot = {"slot": 2, "name": "LAN Ollama", "tier": "LAN", "provider": "ollama", "base_url": f"http://127.0.0.1:{op}/v1", "model": "qwen3-lan", "context_window": 32768, "enabled": 1}
            assert bk.is_ollama_slot(oll_slot) is True and bk.get_ollama_model_ctx_meta(oll_slot["base_url"], "qwen3-lan") == (32768, 262144)
            rtr_oll = ar.AutoRouterServer(slots_provider=lambda: [oll_slot], states_provider=lambda: {2: ("green", "Ready")}, show_thinking_provider=lambda: True)
            rtr_oll.start()
            try:
                bk._LIVE_CTX_CACHE.pop(2, None)
                with urllib.request.urlopen(urllib.request.Request(f"{rtr_oll.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": oversized_msgs, "tools": bad_tools}).encode("utf-8"), headers={"Content-Type": "application/json"}), timeout=5.0) as ro:
                    assert "OLLAMA_OK" in ro.read().decode("utf-8") and oll_ctxs == [65536], oll_ctxs
                with urllib.request.urlopen(urllib.request.Request(f"{rtr_oll.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "LOOP_TEST"}]}).encode("utf-8"), headers={"Content-Type": "application/json"}), timeout=5.0) as rlp:
                    lp_txt = rlp.read().decode("utf-8")
                assert "stopped generation after loop detection" in lp_txt and "thought loop" in lp_txt, lp_txt[:300]
                oll_oom[0] = True
                oll_ctxs.clear()
                with urllib.request.urlopen(urllib.request.Request(f"{rtr_oll.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": False, "messages": oversized_msgs}).encode("utf-8"), headers={"Content-Type": "application/json"}), timeout=5.0) as room:
                    assert json.loads(room.read().decode("utf-8"))["choices"][0]["message"]["content"] == "OLLAMA_OK" and oll_ctxs == [65536, 32768], oll_ctxs
            finally:
                rtr_oll.stop(); bk._LIVE_CTX_CACHE.pop(2, None)
        finally:
            oll_srv.shutdown(); oll_srv.server_close()

        # 4) Repeated identical tool-call guard (3x steer; 4x Cloud local short-circuit) + Cloud spend hygiene
        stuck_msgs = [{"role": "user", "content": "Fix bug"}]
        for idx_r in range(4):
            stuck_msgs.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"tc_{idx_r}", "type": "function", "function": {"name": "read_files", "arguments": '{"path": "a.py"}'}}]})
            stuck_msgs.append({"role": "tool", "tool_call_id": f"tc_{idx_r}", "content": "same content"})
        assert ar.detect_stuck_tool_loop({"messages": stuck_msgs}) == (4, "read_files")
        rtr_cg = ar.AutoRouterServer(
            slots_provider=lambda: [{"slot": 3, "name": "Cloud Gemini", "tier": "Cloud", "provider": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "model": "gemini-4", "context_window": 1000000, "enabled": 1}],
            states_provider=lambda: {3: ("green", "Ready")},
        )
        rtr_cg.start()
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{rtr_cg.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "messages": stuck_msgs}).encode("utf-8"), headers={"Content-Type": "application/json"}), timeout=5.0) as rcg:
                assert rcg.headers.get("X-Auto-Router-Guard") == "loop-breaker"
                assert "Cost Guard" in json.loads(rcg.read().decode("utf-8"))["choices"][0]["message"]["content"]
        finally:
            rtr_cg.stop()
        # Timeout expiry alone must NEVER trip on genuine non-looping thinking; ONLY when actually looping!
        lg_prog = ar.StreamLoopGuard(is_cloud=False, max_think_sec=5.0)
        unique_think = "".join(f"analyzing_module_{i:05d}_distinct_logic " for i in range(1000))
        t_past = lg_prog._start_t + 400.0
        assert lg_prog.feed(thinking=unique_think, now=t_past)[0] is False, f"Genuine long thinking must NOT trip: {lg_prog.reason}"
        # Circular/recycled thinking past timeout expiry MUST trip & snooze cleanly if user says No!
        lg_circ = ar.StreamLoopGuard(is_cloud=False, max_think_sec=5.0)
        circ_chunk = "wait let me reconsider whether module alpha imports beta before checking gamma delta epsilon. " * 2
        lg_circ.feed(thinking=(circ_chunk * 2) + "now checking beta alpha gamma delta epsilon again. " * 2, now=lg_circ._start_t + 1.0)
        tripped_c, reason_c = lg_circ.feed(thinking=(circ_chunk * 2), now=lg_circ._start_t + 400.0)
        assert tripped_c is True and "loop" in reason_c.lower(), (tripped_c, reason_c)
        lg_circ.snooze(now=lg_circ._start_t + 401.0)
        assert lg_circ.tripped is False and lg_circ.feed(thinking="fresh distinct step after snooze", now=lg_circ._start_t + 402.0)[0] is False
        # Streaming loop prompt callback: user clicks No -> continues to final answer; user clicks Yes -> stops immediately!
        loop_cb_seen: list[dict] = []
        loop_stop_ans = [False]
        class _LoopStreamH(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                rep_line = "Let me check this exact same configuration parameter one more time. "
                for _i in range(5):
                    ch = {"id": "l1", "choices": [{"index": 0, "delta": {"reasoning_content": rep_line}, "finish_reason": None}]}
                    self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode()); self.wfile.flush()
                fin = {"id": "l1", "choices": [{"index": 0, "delta": {"content": "FINAL_AFTER_NO"}, "finish_reason": "stop"}]}
                self.wfile.write(f"data: {json.dumps(fin)}\n\ndata: [DONE]\n\n".encode()); self.wfile.flush()
        ls_srv = ThreadingHTTPServer(("127.0.0.1", 0), _LoopStreamH)
        threading.Thread(target=ls_srv.serve_forever, daemon=True).start()
        try:
            ls_port = ls_srv.server_address[1]
            rtr_ls = ar.AutoRouterServer(
                slots_provider=lambda: [{"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{ls_port}/v1", "model": "qwen-local", "context_window": 32768, "enabled": 1}],
                states_provider=lambda: {1: ("green", "Ready")}, show_thinking_provider=lambda: False,
                on_confirm_loop_stop=lambda info: (loop_cb_seen.append(info), loop_stop_ans[0])[1],
            )
            rtr_ls.start()
            try:
                loop_stop_ans[0] = False
                with urllib.request.urlopen(urllib.request.Request(f"{rtr_ls.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "Go"}]}).encode(), headers={"Content-Type": "application/json"}), timeout=5.0) as rno:
                    txt_no = rno.read().decode("utf-8", errors="replace")
                assert "FINAL_AFTER_NO" in txt_no and len(loop_cb_seen) >= 1, (txt_no, loop_cb_seen)
                loop_stop_ans[0] = True
                with urllib.request.urlopen(urllib.request.Request(f"{rtr_ls.base_url}/chat/completions", data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "Go"}]}).encode(), headers={"Content-Type": "application/json"}), timeout=5.0) as ryes:
                    txt_yes = ryes.read().decode("utf-8", errors="replace")
                assert "FINAL_AFTER_NO" not in txt_yes and "stopped generation after loop detection" in txt_yes, txt_yes
            finally:
                rtr_ls.stop()
        finally:
            ls_srv.shutdown(); ls_srv.server_close()
        # Cloud spend hygiene (>65k stale tool dump)
        hy_body, hy_note = ar.apply_cloud_spend_hygiene(
            {"model": "gemini-4", "max_tokens": 64000, "messages": oversized_msgs + [{"role": "tool", "tool_call_id": "c0", "content": big_tool_dump}]},
            est_tokens_fn=ar.estimate_payload_tokens, trim_fn=ar._trim_text_head_tail,
        )
        assert hy_body["max_tokens"] == 16384 and "trimmed" in hy_note, (hy_body.get("max_tokens"), hy_note)
        # 4) AutoSelect LLM switch permission: concise reason + Yes/No enforcement (failover & context recommendation)
        sw_hits: dict[int, int] = {1: 0, 2: 0}
        sw_fail_s1 = [True]

        class _SwH1(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                sw_hits[1] += 1
                if sw_fail_s1[0]:
                    b = b'{"error":{"message":"server overloaded"}}'
                    self.send_response(503); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
                else:
                    b = json.dumps({"id": "s1", "choices": [{"index": 0, "message": {"role": "assistant", "content": "FROM_S1"}, "finish_reason": "stop"}]}).encode()
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        class _SwH2(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                sw_hits[2] += 1
                b = json.dumps({"id": "s2", "choices": [{"index": 0, "message": {"role": "assistant", "content": "FROM_S2"}, "finish_reason": "stop"}]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        sw_srv1 = ThreadingHTTPServer(("127.0.0.1", 0), _SwH1)
        sw_srv2 = ThreadingHTTPServer(("127.0.0.1", 0), _SwH2)
        threading.Thread(target=sw_srv1.serve_forever, daemon=True).start()
        threading.Thread(target=sw_srv2.serve_forever, daemon=True).start()
        try:
            sw_p1, sw_p2 = sw_srv1.server_address[1], sw_srv2.server_address[1]
            sw_slots = [
                {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{sw_p1}/v1", "model": "qwen-local", "context_window": 8192, "enabled": 1},
                {"slot": 2, "name": "LAN Ollama", "tier": "LAN", "provider": "openai", "base_url": f"http://127.0.0.1:{sw_p2}/v1", "model": "qwen-lan", "context_window": 65536, "enabled": 1},
            ]
            prompts_seen: list[dict] = []
            allow_flag = [False]
            rtr_sw = ar.AutoRouterServer(
                slots_provider=lambda: sw_slots,
                states_provider=lambda: {1: ("green", "Ready"), 2: ("green", "Ready")},
                show_thinking_provider=lambda: False,
                on_confirm_switch=lambda info: (prompts_seen.append(info), allow_flag[0])[1],
                is_auto_select_provider=lambda: True,
            )
            rtr_sw.start()
            try:
                # Case A: Slot 1 fails (503) -> AutoSelect asks permission; User clicks NO -> HTTP 409, Slot 2 NEVER called!
                sw_fail_s1[0] = True
                allow_flag[0] = False
                req_no = urllib.request.Request(
                    f"{rtr_sw.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "messages": [{"role": "user", "content": "Hi"}]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                got_409 = False
                try:
                    urllib.request.urlopen(req_no, timeout=5.0)
                except urllib.error.HTTPError as he:
                    got_409 = (he.code == 409)
                assert got_409 and sw_hits[2] == 0 and len(prompts_seen) == 1, (got_409, sw_hits, prompts_seen)
                assert prompts_seen[0]["from_slot"] == 1 and prompts_seen[0]["to_slot"] == 2 and prompts_seen[0]["is_mandatory"] is True
                assert "failed" in prompts_seen[0]["reason"].lower() and "503" in prompts_seen[0]["reason"]

                # Case B: User clicks YES -> switches cleanly to Slot 2!
                rtr_sw.reset_cooldowns()
                allow_flag[0] = True
                req_yes = urllib.request.Request(
                    f"{rtr_sw.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "messages": [{"role": "user", "content": "Hi again"}]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req_yes, timeout=5.0) as r_yes:
                    assert json.loads(r_yes.read().decode())["choices"][0]["message"]["content"] == "FROM_S2"
                    assert r_yes.headers.get("X-Auto-Router-Slot") == "2"
                assert sw_hits[2] == 1

                # Case C: Slot 1 is online (8k ctx), big prompt (~10k tok) recommends Slot 2 (64k ctx);
                # User clicks NO -> stays on Slot 1 (compacts context to fit), Slot 2 NOT called!
                rtr_sw.reset_cooldowns()
                with rtr_sw._lock:
                    rtr_sw._last_route = {}
                sw_fail_s1[0] = False
                allow_flag[0] = False
                big_p_msgs = [
                    {"role": "system", "content": "Sys"},
                    {"role": "user", "content": "Check logs"},
                    {"role": "assistant", "content": "Reading", "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "read", "arguments": "{}"}}]},
                    {"role": "tool", "tool_call_id": "t1", "content": ("log entry line " * 3200)},
                    {"role": "assistant", "content": "Reading 2", "tool_calls": [{"id": "t2", "type": "function", "function": {"name": "read", "arguments": "{}"}}]},
                    {"role": "tool", "tool_call_id": "t2", "content": "tail ok"},
                ]
                req_stay = urllib.request.Request(
                    f"{rtr_sw.base_url}/chat/completions",
                    data=json.dumps({"model": "auto-router", "messages": big_p_msgs}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req_stay, timeout=5.0) as r_stay:
                    assert json.loads(r_stay.read().decode())["choices"][0]["message"]["content"] == "FROM_S1"
                    assert r_stay.headers.get("X-Auto-Router-Slot") == "1"
                assert sw_hits[2] == 1 and "context" in prompts_seen[-1]["reason"].lower() and prompts_seen[-1]["is_mandatory"] is False
            finally:
                rtr_sw.stop()
        finally:
            sw_srv1.shutdown(); sw_srv1.server_close()
            sw_srv2.shutdown(); sw_srv2.server_close()
    finally:
        srv.shutdown()
        srv.server_close()
    # 5) Subfolder & sharded LocalLLM discovery, models_preset.ini router generation & fetch_slot_models merge
    with tempfile.TemporaryDirectory(prefix="t10_submodels_") as td_m:
        mroot = Path(td_m)
        mdir = mroot / "LocalLLM" / "models"
        sub = mdir / "unsloth_Qwen4-35B-A3B-GGUF"
        sub.mkdir(parents=True)
        (mdir / "Qwen3.8-27B-Q4_K_M.gguf").write_bytes(b"a" * 2048)
        (sub / "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf").write_bytes(b"b" * 2048)
        (sub / "Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf").write_bytes(b"c" * 2048)
        (sub / "mmproj-F16.gguf").write_bytes(b"d" * 512)
        dl = pllm.list_downloaded_models(mroot)
        aliases = [m["alias"] for m in dl]
        assert aliases == ["Qwen3.8-27B-Q4_K_M", "Qwen4-35B-A3B-UD-Q4_K_XL"], aliases
        ini_p, ordered = pllm.write_models_preset_ini(
            mroot, active_alias="Qwen4-35B-A3B-UD-Q4_K_XL", ctx_size=65536,
            sup_flags={"--flash-attn", "--cache-type-k", "--cache-type-v", "--fit", "--no-reasoning-preserve", "--models-preset"},
            gpu_device="Vulkan1",
        )
        ini_txt = ini_p.read_text(encoding="utf-8")
        assert "[Qwen4-35B-A3B-UD-Q4_K_XL]" in ini_txt and "[Qwen3.8-27B-Q4_K_M]" in ini_txt
        assert "00001-of-00002.gguf" in ini_txt and "mmproj" not in ini_txt and "flash-attn = on" in ini_txt
        assert ordered[0]["alias"] == "Qwen4-35B-A3B-UD-Q4_K_XL"
        # fetch_slot_models merges disk subfolder models into LocalLLM dropdown even when server is offline
        orig_ide = bk.IDE_ROOT
        try:
            bk.IDE_ROOT = mroot
            merged = bk.fetch_slot_models({"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:19999/v1"})
            assert "Qwen3.8-27B-Q4_K_M" in merged and "Qwen4-35B-A3B-UD-Q4_K_XL" in merged, merged
        finally:
            bk.IDE_ROOT = orig_ide
        # get_last_llama_load_error surfaces exact pre-tokenizer/OOM cause from llama-server.log
        (mroot / "LocalLLM" / "llama-server.log").write_text(
            "[123] 0.00.506 E llama_model_load: error loading model vocabulary: unknown pre-tokenizer type: 'qwen4'\n",
            encoding="utf-8",
        )
        hint_q4 = pllm.get_last_llama_load_error(mroot)
        assert "qwen4" in hint_q4.lower() and "update" in hint_q4.lower(), hint_q4
    # 6) Model-change policy (localhost & Cloud allowed; LAN strictly locked) + localhost unload-before-load
    assert bk.is_slot_model_changeable({"tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:8080/v1"})[0] is True
    assert bk.is_slot_model_changeable({"tier": "Cloud", "provider": "gemini", "base_url": ""})[0] is True
    assert bk.is_slot_model_changeable({"tier": "Cloud", "provider": "openai", "base_url": "https://api.openai.com/v1"})[0] is True
    assert bk.is_slot_model_changeable({"tier": "LAN", "provider": "ollama", "base_url": "http://192.168.0.16:11434/v1"})[0] is False
    assert bk.is_slot_model_changeable({"tier": "Local", "provider": "openai", "base_url": "http://192.168.0.16:11434/v1"})[0] is False
    assert bk.is_slot_model_changeable({"tier": "LAN", "provider": "openai", "base_url": "http://server.local:8080/v1"})[0] is False
    # Verify localhost router unload-before-load sequence & strict refusal on LAN URLs
    m_states = {"ModelA": "loaded", "ModelB": "unloaded"}
    events_ul: list[tuple[str, str]] = []
    class _RouterSwitchH(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _send(self, code, obj):
            b = json.dumps(obj).encode("utf-8")
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            self._send(200, {"data": [{"id": k, "status": {"value": v}} for k, v in m_states.items()]})
        def do_POST(self):
            bo = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8") or "{}")
            mid = str(bo.get("model") or "")
            if self.path == "/models/unload":
                events_ul.append(("unload", mid))
                m_states[mid] = "unloaded"
                return self._send(200, {"success": True})
            if self.path == "/models/load":
                events_ul.append(("load", mid))
                assert all(v == "unloaded" for k, v in m_states.items() if k != mid), f"Loaded before unloading: {m_states}"
                m_states[mid] = "loaded"
                return self._send(200, {"success": True})
            self._send(404, {})
    rs_srv = ThreadingHTTPServer(("127.0.0.1", 0), _RouterSwitchH)
    threading.Thread(target=rs_srv.serve_forever, daemon=True).start()
    try:
        rsp = rs_srv.server_address[1]
        ul_list = pllm.unload_loaded_llama_models(rsp, exclude_model="ModelB", wait_sec=3.0)
        assert ul_list == ["ModelA"] and m_states["ModelA"] == "unloaded", (ul_list, m_states)
        ok_l, msg_l = pllm.load_llama_model(rsp, "ModelB", wait_sec=3.0)
        assert ok_l is True and m_states["ModelB"] == "loaded" and events_ul == [("unload", "ModelA"), ("load", "ModelB")], (ok_l, msg_l, events_ul)
        assert bk.unload_localhost_llm_models({"tier": "LAN", "base_url": "http://192.168.0.16:11434/v1"}) == []
    finally:
        rs_srv.shutdown(); rs_srv.server_close()

    # 7) Cold model load vs. thought-loop separation: load-state probe, generous cold-load budget & SSE keepalive heartbeats
    cold_phases: list[dict] = []
    class _ColdLoadH(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            if self.path.startswith("/api/ps"):
                b = json.dumps({"models": []}).encode()
            elif self.path.startswith("/api/tags"):
                b = json.dumps({"models": [{"name": "qwen3-70b:latest"}]}).encode()
            elif self.path.startswith("/v1/models"):
                b = json.dumps({"data": [{"id": "big-gguf", "status": {"value": "unloaded"}}]}).encode()
            else:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_POST(self):
            _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            time.sleep(0.55)  # Simulate cold weights load off disk before HTTP headers
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            time.sleep(0.35)  # Simulate prefill pause before token #1
            ch = {"id": "cmpl-cold", "object": "chat.completion.chunk", "created": 1, "model": "big-gguf", "choices": [{"index": 0, "delta": {"content": "COLD_LOAD_OK"}, "finish_reason": "stop"}]}
            self.wfile.write(f"data: {json.dumps(ch)}\n\ndata: [DONE]\n\n".encode()); self.wfile.flush()

    cl_srv = ThreadingHTTPServer(("127.0.0.1", 0), _ColdLoadH)
    threading.Thread(target=cl_srv.serve_forever, daemon=True).start()
    try:
        clp = cl_srv.server_address[1]
        st_oll = bk.get_model_load_state({"tier": "LAN", "provider": "ollama", "base_url": f"http://127.0.0.1:{clp}/v1"}, "qwen3-70b")
        assert st_oll["online"] is True and st_oll["available"] is True and st_oll["state"] == "unloaded", st_oll
        st_llama = bk.get_model_load_state({"tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{clp}/v1"}, "big-gguf")
        assert st_llama["online"] is True and st_llama["available"] is True and st_llama["state"] == "unloaded", st_llama
        st_cloud = bk.get_model_load_state({"tier": "Cloud", "provider": "gemini", "base_url": ""}, "gemini-2.5")
        assert st_cloud["state"] == "loaded", st_cloud
        cl_slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{clp}/v1", "model": "big-gguf", "context_window": 32768, "enabled": 1},
            {"slot": 2, "name": "Cloud", "tier": "Cloud", "provider": "openai", "base_url": "http://127.0.0.1:19998/v1", "model": "cloud-m", "context_window": 128000, "enabled": 1},
        ]
        rtr_cl = ar.AutoRouterServer(
            slots_provider=lambda: cl_slots,
            states_provider=lambda: {1: ("green", "Ready"), 2: ("green", "Ready")},
            on_thinking_progress=lambda info: cold_phases.append(dict(info)),
            upstream_timeout=300.0,
            model_load_timeout=480.0,
            sse_keepalive_sec=0.2,
        )
        # Confirmed cold load must NEVER be clamped to the 60s backup-failover timeout!
        bud_cold, flag_cold = rtr_cl._compute_slot_wait_budget(st_llama, is_cloud=False, has_backup=True)
        assert flag_cold is True and bud_cold == 480.0, (bud_cold, flag_cold)
        bud_cloud, flag_cloud = rtr_cl._compute_slot_wait_budget(st_cloud, is_cloud=True, has_backup=True)
        assert flag_cloud is False and bud_cloud == 60.0, (bud_cloud, flag_cloud)
        # Confirmed online/loaded LAN or Local slot must scale wait budget up to 300s for large prefills (~10.9k tok)
        st_lan_loaded = {"online": True, "available": True, "state": "loaded", "backend": "ollama"}
        bud_lan_sm, f_sm = rtr_cl._compute_slot_wait_budget(st_lan_loaded, is_cloud=False, has_backup=True, est_tokens=2000)
        bud_lan_lg, f_lg = rtr_cl._compute_slot_wait_budget(st_lan_loaded, is_cloud=False, has_backup=True, est_tokens=10878)
        assert f_sm is False and bud_lan_sm == 120.0, (bud_lan_sm, f_sm)
        assert f_lg is False and bud_lan_lg == 300.0, (bud_lan_lg, f_lg)
        # StreamLoopGuard enforces max_think_chars on runaway non-repetitive thinking without breaking 38k genuine thinking
        lg_cap = ar.StreamLoopGuard(is_cloud=False, max_think_chars=40000, max_think_sec=300.0)
        huge_think = "".join(f"exploring_branch_{i:05d}_unique_step " for i in range(1300))
        trip_cap, rsn_cap = lg_cap.feed(thinking=huge_think, now=lg_cap._start_t + 5.0)
        assert trip_cap is True and "excessive thinking" in rsn_cap, (trip_cap, rsn_cap)
        lg_cap.snooze()
        assert lg_cap.feed(thinking="continuing_after_snooze_step ", now=lg_cap._start_t + 10.0)[0] is False
        # StreamLoopGuard.start_clock resets reasoning checkpoint cleanly on token #1
        lg_cold = ar.StreamLoopGuard(is_cloud=False, max_think_sec=10.0)
        lg_cold.start_clock(now=1000.0)
        assert lg_cold._start_t == 1000.0 and lg_cold._next_check_t == 1010.0
        rtr_cl.start()
        try:
            req_cl = urllib.request.Request(
                f"{rtr_cl.base_url}/chat/completions",
                data=json.dumps({"model": "auto-router", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_cl, timeout=6.0) as resp_cl:
                sse_txt = resp_cl.read().decode("utf-8")
            assert ": loading model" in sse_txt and "COLD_LOAD_OK" in sse_txt, sse_txt[:300]
            assert any(p.get("phase") == "loading" for p in cold_phases), cold_phases
        finally:
            rtr_cl.stop()
    finally:
        cl_srv.shutdown(); cl_srv.server_close()

    # Dedicated HTTP/1.1 Keep-Alive & chunked SSE transport contract suite (Cline + Chat + Win32 ctypes + Child gate)
    import test_llm_transport as _tlt
    tp, tt, tres = _tlt.run_all(live_llm=False)
    assert tp == tt, [r for r in tres if not r[1]]

    return f"Auto-Router proxy, HTTP/1.1 SSE transport suite ({tp}/{tt}), AutoSelect switch confirm, LocalLLM router & LAN lock verified"


def _verify_live_cline_newline_and_stop(app: hub.DevSysAdminHubApp, ecl_mod) -> None:
    """Spawn real conhost.exe + cline.exe in a temp folder, verify WM_CHAR 0x0A inserts a newline & stop() leaves 0 orphans."""
    cline_bin = IDE_ROOT / "Software" / "Cline" / "node_modules" / "@cline" / "cli-windows-x64" / "bin" / "cline.exe"
    pyw_exe = Path(sys.executable).with_name("pythonw.exe")
    if not (cline_bin.is_file() and pyw_exe.is_file()):
        return
    live_td = tempfile.mkdtemp(prefix="t11_cline_nl_")
    live_host = ecl_mod.EmbeddedClineHost(
        app, command_builder=lambda _c, _i: [str(cline_bin)], headless=False, enter_inserts_newline=True,
    )
    try:
        before_hs = ecl_mod._list_console_hwnds()
        si_l = subprocess.STARTUPINFO()
        si_l.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si_l.wShowWindow = 0
        live_host._proc = subprocess.Popen(
            [r"C:\Windows\System32\conhost.exe", str(cline_bin)],
            cwd=live_td,
            env=hp.clean_subprocess_env({"CLINE_DIR": str(hp.ensure_portable_cline_home())}),
            startupinfo=si_l,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
        hwnd_l = 0
        for _ in range(50):
            hwnd_l = ecl_mod._find_window_for_pids({int(live_host._proc.pid)})
            if not hwnd_l:
                diff_h = ecl_mod._list_console_hwnds() - before_hs
                if diff_h:
                    hwnd_l = next(iter(diff_h))
            if hwnd_l:
                break
            time.sleep(0.08)
        assert hwnd_l != 0, "Failed to locate live conhost.exe window for Cline newline test"
        live_host._child_hwnd = hwnd_l
        cap_out = Path(live_td) / "screen.txt"
        composer_ready = False
        for _w in range(18):
            time.sleep(0.4)
            subprocess.run(
                [
                    str(pyw_exe), "-c",
                    f"import sys; sys.path.insert(0, {str(BIN_DIR)!r}); import cline as e; "
                    f"from pathlib import Path; t = e.capture_console_visible_tail({int(live_host._proc.pid)}, {hwnd_l}); "
                    f"Path({str(cap_out)!r}).write_text(t or '', encoding='utf-8')",
                ],
                stdin=subprocess.DEVNULL, timeout=5,
            )
            cur_tail = cap_out.read_text(encoding="utf-8", errors="ignore") if cap_out.is_file() else ""
            if ecl_mod.is_cline_in_instruction_composer(cur_tail):
                composer_ready = True
                break
        assert composer_ready, f"Live Cline TUI did not enter instruction composer: {cur_tail!r}"
        u_l = ecl_mod._u32()
        for ch_l in "ALPHA1":
            u_l.PostMessageW(hwnd_l, ecl_mod.WM_CHAR, ord(ch_l), 0x00000001)
            time.sleep(0.03)
        time.sleep(0.2)
        u_l.PostMessageW(hwnd_l, ecl_mod.WM_CHAR, 0x0A, 0x00000001)
        time.sleep(0.2)
        for ch_l in "BETA2":
            u_l.PostMessageW(hwnd_l, ecl_mod.WM_CHAR, ord(ch_l), 0x00000001)
            time.sleep(0.03)
        time.sleep(0.4)
        subprocess.run(
            [
                str(pyw_exe), "-c",
                f"import sys; sys.path.insert(0, {str(BIN_DIR)!r}); import cline as e; "
                f"from pathlib import Path; Path({str(cap_out)!r}).write_text(e.capture_console_screen_text({int(live_host._proc.pid)}, {hwnd_l}), encoding='utf-8')",
            ],
            stdin=subprocess.DEVNULL, timeout=5,
        )
        scr_lines = [ln.strip() for ln in (cap_out.read_text(encoding="utf-8", errors="ignore").splitlines() if cap_out.is_file() else []) if ln.strip()]
        idx_a = next((i for i, ln in enumerate(scr_lines) if "ALPHA1" in ln), -1)
        idx_b = next((i for i, ln in enumerate(scr_lines) if "BETA2" in ln), -1)
        assert idx_a >= 0 and idx_b > idx_a, f"Cline did not insert newline between ALPHA1 and BETA2: {scr_lines[-12:]}"
        root_pid_l = int(live_host._proc.pid)
        live_host.stop()
        time.sleep(0.3)
        assert not ecl_mod._find_descendant_pids(root_pid_l), "Orphaned cline.exe child process remained after stop()"
    finally:
        import shutil as _shutil
        live_host.stop()
        live_host.destroy()
        _shutil.rmtree(live_td, ignore_errors=True)



def test_11_core_single_window_ui_zero_flicker_and_sliders(app: hub.DevSysAdminHubApp) -> str:
    assert app.title() == "AI Primer Agent", app.title()
    assert app.nb is None and not hasattr(app, "enhancements_tab")
    assert not hasattr(app, "pro_mode_switch") and hasattr(app, "new_project_btn") and not hasattr(app, "close_project_btn")
    c_labels = [b.cget("text") for b in app.console_toolbar_btns]
    assert c_labels == ["New Project", "Open Project", "Project Explorer", "New Task"], c_labels
    assert app.clear_history_btn.master is app.split_ctrl_bar and app.clear_history_btn.cget("text") == "Clear Cline"
    assert app.chat_ui_panel.clear_btn.cget("text") == "Clear Chat"
    assert getattr(app, "_cline_gate_frame", None) is None and bool(app.cline_embed.winfo_manager())
    assert app.toggle_panels_btn.master is app.ctx_foot_bar and app.toggle_panels_btn.cget("text") == "\u25b2"
    lc_kids = list(app.show_thinking_switch.master.winfo_children())
    assert lc_kids.index(app.cline_mode_plan_lbl) == lc_kids.index(app.show_thinking_switch) + 1
    assert lc_kids.index(app.cline_mode_switch) == lc_kids.index(app.cline_mode_plan_lbl) + 1
    assert lc_kids.index(app.cline_mode_act_lbl) == lc_kids.index(app.cline_mode_switch) + 1

    # Regression #1: Active LLM header must update immediately when llm_slots_probe reports LLM 1 & LLM 3 Active!
    orig_slots = list(app._llm_slots)
    orig_states = dict(app._llm_slot_states)
    try:
        app._llm_slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:11438/v1", "model": "qwen3-local", "enabled": 1},
            {"slot": 2, "name": "LAN Server", "tier": "LAN", "provider": "openai", "base_url": "http://192.168.0.16:11434/v1", "model": "qwen3-lan", "enabled": 1},
            {"slot": 3, "name": "Cloud Gemini", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-2.5", "enabled": 1},
        ]
        app._llm_slot_states = {1: ("red", "Offline"), 2: ("red", "Offline"), 3: ("red", "Offline")}
        app._refresh_ctx_header_summary()
        assert "None (Offline)" in app.ctx_active_llm_var.get()
        app._q.put(("llm_slots_probe", (app._llm_probe_gen, {1: ("green", "Ready"), 2: ("red", "Offline"), 3: ("green", "Ready")})))
        app._poll_queue()
        hdr_llm = app.ctx_active_llm_var.get()
        assert "None (Offline)" not in hdr_llm and "LLM 1" in hdr_llm and "qwen3-local" in hdr_llm, f"Stale Active LLM state: {hdr_llm}"
        # Active Project header must NOT include LLM label (LLMs are displayed in the pane below!)
        assert not hasattr(app, "ctx_active_llm_lbl"), "LLM label must not be rendered in Active Project header"
        assert str(app.ctx_hdr.cget("text")) == "Active Project"
        # Periodic 30-second health poll: unchanged probe MUST perform 0 UI updates & 0 row rebuilds (zero flicker)
        assert app.LLM_HEALTH_POLL_MS == 30_000 and callable(app._poll_llm_health)
        u0 = app._llm_ui_update_count
        rb_p0 = app._ctx_row_rebuilds
        app._q.put(("llm_slots_probe", (app._llm_probe_gen, {1: ("green", "Ready"), 2: ("red", "Offline"), 3: ("green", "Ready")})))
        app._poll_queue()
        assert app._llm_ui_update_count == u0 and app._ctx_row_rebuilds == rb_p0, "Unchanged periodic LLM poll must perform 0 UI repaints"
        # Transition when LLM 1 goes offline -> seamlessly updates in-place to LLM 3 with 0 row rebuilds!
        app._q.put(("llm_slots_probe", (app._llm_probe_gen, {1: ("red", "Offline"), 2: ("red", "Offline"), 3: ("green", "Ready")})))
        app._poll_queue()
        assert app._llm_ui_update_count == u0 + 1 and app._ctx_row_rebuilds == rb_p0
        assert "LLM 3" in app.ctx_active_llm_var.get() and "gemini-2.5" in app.ctx_active_llm_var.get(), app.ctx_active_llm_var.get()
    finally:
        app._llm_slots = orig_slots
        app._llm_slot_states = orig_states
        app._refresh_context_strip()
    with tempfile.TemporaryDirectory(prefix="t11_mode_") as td:
        assert bk.get_show_thinking_enabled(db_path=Path(td) / "fresh.db") is True
        assert bk.get_cline_mode(db_path=Path(td) / "fresh.db") == "Plan"
        assert app.web_var.get() is True and app.mode_var.get() == "Plan" and app.cline_mode_act_var.get() is False
        fcd = Path(td) / "cline_data"
        (fcd / "settings").mkdir(parents=True)
        (fcd / "settings" / "global-settings.json").write_text(json.dumps({"planActMode": "act"}), encoding="utf-8")
        (fcd / "settings" / "cline_mcp_settings.json").write_text(
            json.dumps({"mcpServers": {"web-search": {"command": "python", "args": [], "disabled": True}}}),
            encoding="utf-8",
        )
        orig_m = app.mode_var.get()
        orig_dm, _ = bk.read_cline_global_mode()
        orig_web = bool(app.web_var.get())
        hits: list[int] = []
        orig_sk = app.cline_embed.send_toggle_mode_key
        app.cline_embed.send_toggle_mode_key = lambda: (hits.append(1), True)[1]
        try:
            # Startup defaults MUST enforce Web Search ON and Plan Mode ON cleanly
            app._apply_startup_defaults(data_dir=fcd)
            assert app.web_var.get() is True and bk.get_web_search_enabled(data_dir=fcd) is True
            assert app.mode_var.get() == "Plan" and bk.get_cline_mode(data_dir=fcd) == "Plan"
            assert app.cline_mode_switch.cget("pill_color") == "#1e7a46" and app.cline_mode_plan_lbl.cget("fg") == "#1e7a46"
            assert "-p" in (app._build_embedded_cline_cmd(td) or [])
            # Web Search toggle must work cleanly without crashing when toggling OFF and back ON
            app.web_var.set(False)
            assert app._toggle_web_search(data_dir=fcd) is False and bk.get_web_search_enabled(data_dir=fcd) is False
            app.web_var.set(True)
            assert app._toggle_web_search(data_dir=fcd) is True and bk.get_web_search_enabled(data_dir=fcd) is True
            # LocalLLM startup auto-start helper verifies readiness, on_spawned & stop_event cleanly
            started_flag = [False]
            spawned_cb_hit = [False]
            stop_ev = threading.Event()
            code_l, _msg_l = pllm.ensure_portable_llm_running_on_startup(
                [{"slot": 1, "name": "LocalLLM", "base_url": "http://127.0.0.1:11438/v1", "model": "qwen3"}],
                Path(td),
                starter=lambda _r: (started_flag.__setitem__(0, True), "Started mock LocalLLM")[1],
                running_checker=lambda _r: started_flag[0],
                wait_ready_sec=1.0,
                on_spawned=lambda: spawned_cb_hit.__setitem__(0, True),
                stop_event=stop_ev,
            )
            assert code_l == "started" and started_flag[0] is True and spawned_cb_hit[0] is True
            # Verify on_spawned fires immediately while loading & stop_event exits wait immediately
            stop_ev.set()
            early_cb = [False]
            code_early, msg_early = pllm.ensure_portable_llm_running_on_startup(
                [{"slot": 1, "name": "LocalLLM", "base_url": "http://127.0.0.1:11438/v1", "model": "qwen3"}],
                Path(td),
                starter=lambda _r: "Started loading mock LocalLLM",
                running_checker=lambda _r: False,
                wait_ready_sec=30.0,
                on_spawned=lambda: early_cb.__setitem__(0, True),
                stop_event=stop_ev,
            )
            assert code_early == "started" and early_cb[0] is True and "closing" in msg_early
            # Verify 100% portable data/log/state paths resolve inside APP_ROOT
            assert str(proj._hub_state_path()).lower().startswith(str(IDE_ROOT / "Data").lower()), proj._hub_state_path()
            assert str(bk.hlog.default_log_dir()).lower().startswith(str(IDE_ROOT / "Logs").lower()), bk.hlog.default_log_dir()
            # Verify LocalLLM shutdown prompt on close WITH a real LocalLLM slot (tuple unpack regression), loading-PID check & already-running managed LocalLLM regression
            orig_st_flag = app._started_portable_llm
            orig_slots_snap = list(app._llm_slots)
            orig_is_run = pllm.is_portable_llm_running
            orig_is_alive = pllm.is_portable_llm_process_alive
            orig_is_managed = pllm.is_managed_portable_llm_running
            orig_stop_fn = pllm.stop_portable_llm
            try:
                app._llm_slots = [
                    {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:8080/v1", "model": "Qwen3.8-27B-Q4_K_M", "enabled": 1},
                ]
                stopped_calls: list[int] = []
                asked_prompts: list[tuple[str, str]] = []
                pllm.is_managed_portable_llm_running = lambda _r, port=None: False
                app._started_portable_llm = False
                assert app._prompt_local_llm_shutdown_on_close(ask_fn=lambda t, b: (asked_prompts.append((t, b)), True)[1]) == "not_started_by_app"
                assert len(asked_prompts) == 0
                # Case A: TCP not listening yet, but process PID is alive (model still loading) -> MUST still prompt!
                pllm.is_portable_llm_running = lambda _r, port=0: False
                pllm.is_portable_llm_process_alive = lambda _r: True
                pllm.stop_portable_llm = lambda _r, port=0: (stopped_calls.append(int(port)), True)[1]
                app._started_portable_llm = True
                res_no = app._prompt_local_llm_shutdown_on_close(ask_fn=lambda t, b: (asked_prompts.append((t, b)), False)[1])
                assert res_no == "kept_running" and len(stopped_calls) == 0 and app._started_portable_llm is True
                assert "8080" in asked_prompts[0][1] and "Qwen3.8-27B-Q4_K_M" in asked_prompts[0][1]
                # Case B: TCP running -> Yes stops on exact slot port 8080
                pllm.is_portable_llm_running = lambda _r, port=0: True
                pllm.is_portable_llm_process_alive = lambda _r: False
                res_yes = app._prompt_local_llm_shutdown_on_close(ask_fn=lambda t, b: (asked_prompts.append((t, b)), True)[1])
                assert res_yes == "stopped" and stopped_calls == [8080] and app._started_portable_llm is False
                assert len(asked_prompts) == 2 and "LocalLLM" in asked_prompts[0][1]
                # Case C (Regression): Managed LocalLLM was ALREADY running before this session (_started_portable_llm=False) -> MUST still prompt!
                app._started_portable_llm = False
                pllm.is_managed_portable_llm_running = lambda _r, port=None: True
                pllm.is_portable_llm_running = lambda _r, port=0: True
                pllm.is_portable_llm_process_alive = lambda _r: False
                res_already_no = app._prompt_local_llm_shutdown_on_close(ask_fn=lambda t, b: (asked_prompts.append((t, b)), False)[1])
                assert res_already_no == "kept_running" and stopped_calls == [8080] and len(asked_prompts) == 3
                assert "currently running" in asked_prompts[2][1] and "8080" in asked_prompts[2][1]
                res_already_yes = app._prompt_local_llm_shutdown_on_close(ask_fn=lambda t, b: (asked_prompts.append((t, b)), True)[1])
                assert res_already_yes == "stopped" and stopped_calls == [8080, 8080] and len(asked_prompts) == 4
            finally:
                app._llm_slots = orig_slots_snap
                pllm.is_portable_llm_running = orig_is_run
                pllm.is_portable_llm_process_alive = orig_is_alive
                pllm.is_managed_portable_llm_running = orig_is_managed
                pllm.stop_portable_llm = orig_stop_fn
                app._started_portable_llm = orig_st_flag
            # Verify WM_DELETE_WINDOW ('X' button) _on_close() ALWAYS invokes prompt, cleans temp files & destroys window cleanly
            close_app = hub.DevSysAdminHubApp(initial_topic="IT Services", start_hidden=True, db_path=Path(td) / "close_hub.db")
            close_app._start_hidden = False
            close_app._confirm_discard_dirty_task = lambda _action="": True
            close_app._started_portable_llm = True
            prompt_called = [0]
            close_app._prompt_local_llm_shutdown_on_close = lambda: (prompt_called.__setitem__(0, prompt_called[0] + 1), "stopped")[1]
            tmp_mark = Path(td) / "close_session_marker.tmp"
            tmp_mark.write_text("bye", encoding="utf-8")
            hp.register_temp_path(tmp_mark)
            close_app._on_close()
            assert prompt_called[0] == 1 and close_app._closing is True and close_app._closing_event.is_set()
            try:
                still_alive = bool(close_app.winfo_exists())
            except hub.tk.TclError:
                still_alive = False
            assert (not tmp_mark.exists()) and (not still_alive)
            app._set_cline_mode("Plan", send_key=True, data_dir=fcd)
            assert len(hits) == 0
            app._set_cline_mode("Act", send_key=True, data_dir=fcd)
            assert app.cline_mode_switch.cget("pill_color") == "#d97706" and app.cline_mode_act_lbl.cget("fg") == hub.BRAG_STATUS_FG["amber"]
            assert len(hits) == 1 and "-p" not in (app._build_embedded_cline_cmd(td) or [])
        finally:
            app.cline_embed.send_toggle_mode_key = orig_sk
            app.web_var.set(orig_web)
            if orig_dm in ("Plan", "Act"):
                bk.write_cline_global_mode(orig_dm)
            app._set_cline_mode(orig_dm or orig_m, send_key=False)
    # Active Project header (Project Name [Type] + Service:Port or URL, NO LLM) + reinstated Project title & root folder row (+ Browse) above LLMs
    # Also verify clickable Chat UI links on Active Project LLM rows AND 'Chat URL:' above 'API URL:' in Change LLM form
    assert bk.resolve_llm_chat_url({"name": "Local llama.cpp (:8080)", "provider": "openai", "base_url": "http://127.0.0.1:8080/v1"}) == "http://127.0.0.1:8080/"
    assert bk.resolve_llm_chat_url({"name": "Cloud Gemini", "provider": "gemini", "base_url": ""}) == "https://gemini.google.com/"
    assert bk.resolve_llm_chat_url({"name": "OpenAI", "provider": "openai", "base_url": "https://api.openai.com/v1"}) == "https://chatgpt.com/"
    assert bk.resolve_llm_chat_url({"name": "Anthropic", "provider": "anthropic", "base_url": ""}) == "https://claude.ai/"
    assert bk.resolve_llm_chat_url({"name": "API Only", "provider": "openai", "base_url": "http://127.0.0.1:1234/v1"}) == ""
    orig_chat_slots = list(app._llm_slots)
    try:
        app._llm_slots = [
            {"slot": 1, "name": "Local llama.cpp (:8080)", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:8080/v1", "model": "qwen4", "enabled": 1},
            {"slot": 2, "name": "API Only Local", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:1234/v1", "model": "lm", "enabled": 1},
            {"slot": 3, "name": "Cloud (Google Gemini)", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-4", "enabled": 1},
        ]
        app._llm_slot_states[1] = ("green", "Ready")
        app._llm_slot_states[2] = ("green", "Ready")
        app._llm_slot_states[3] = ("green", "Ready")
        app._refresh_context_strip()
        cl_map = getattr(app, "_console_llm_chat_links", {})
        assert 1 in cl_map and bool(cl_map[1].winfo_manager()) and getattr(cl_map[1], "_chat_url", "") == "http://127.0.0.1:8080/"
        assert 2 in cl_map and bool(cl_map[2].winfo_manager()) and getattr(cl_map[2], "_chat_url", "") == "" and cl_map[2].cget("text") == "Chat UI"
        assert 3 in cl_map and bool(cl_map[3].winfo_manager()) and getattr(cl_map[3], "_chat_url", "") == "https://gemini.google.com/"
        # Clicking 'Chat UI' toggles instantaneously between Embedded Cline UI and Native CustomTkinter Chat UI (zero Edge)!
        assert app.toggle_simple_chat_ui(1) is True
        assert app._simple_chat_active is True and app._simple_chat_slot == 1
        assert cl_map[1].cget("text") == "Cline UI" and cl_map[1].cget("bg") == "#1d4ed8"
        assert cl_map[2].cget("text") == "Chat UI" and cl_map[2].cget("bg") == "#e8f0fe"
        assert bool(app.chat_ui_panel.winfo_manager()) and (not bool(app.console_split.winfo_manager()))
        assert app.chat_ui_panel.active_slot_num == 1 and bool(app.chat_ui_panel.web_btn.winfo_manager())
        assert app.chat_ui_panel._fs(16) >= 16 and app.chat_ui_panel._fs(14) >= 14
        # Clicking '← Cline UI' button inside Chat UI toggles cleanly back to Embedded Cline UI
        app.chat_ui_panel.cline_btn.invoke()
        assert app._simple_chat_active is False and app._simple_chat_slot is None
        assert cl_map[1].cget("text") == "Chat UI" and bool(app.console_split.winfo_manager()) and (not bool(app.chat_ui_panel.winfo_manager()))
        # Live end-to-end test: toggle to Slot 2, type message, click Send, stream SSE tokens + thinking + code block, test /clear & /exit via Enter!
        sc_chunks: list[tuple[str, bool]] = []
        class _SimpleChatH(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                if self.path.startswith("/v1/models"):
                    b = json.dumps({"data": [{"id": "local-model", "status": {"value": "loaded"}}]}).encode()
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
                else:
                    self.send_response(404); self.end_headers()
            def do_POST(self):
                req_d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8"))
                assert req_d.get("stream") is True and req_d["messages"][-1]["content"] == "Say hello"
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                for delta in (
                    {"reasoning_content": "thinking..."},
                    {"content": "Hello World!\n```python\nprint('hi')\n```"},
                ):
                    ch = {"id": "sc1", "object": "chat.completion.chunk", "created": 1, "model": "local-model", "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
                    self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode()); self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()
        sc_srv = ThreadingHTTPServer(("127.0.0.1", 0), _SimpleChatH)
        threading.Thread(target=sc_srv.serve_forever, daemon=True).start()
        try:
            scp = sc_srv.server_address[1]
            app._llm_slots[1]["base_url"] = f"http://127.0.0.1:{scp}/v1"
            app._llm_slots[1]["model"] = "local-model"
            # Toggle to Slot 2 Chat UI (API-only -> no external Web UI button)
            assert app.toggle_simple_chat_ui(2) is True
            assert app._simple_chat_slot == 2 and cl_map[2].cget("text") == "Cline UI" and (not bool(app.chat_ui_panel.web_btn.winfo_manager()))
            # Type message into input_box and press Send button
            app.chat_ui_panel.input_box.delete("1.0", "end")
            app.chat_ui_panel.input_box.insert("1.0", "Say hello")
            app.chat_ui_panel._on_action_btn()
            t_wait = time.time() + 5.0
            while time.time() < t_wait and (app.chat_ui_panel.is_busy or len(app.chat_ui_panel.messages) < 2):
                app.update()
                time.sleep(0.02)
            assert len(app.chat_ui_panel.messages) == 2, app.chat_ui_panel.messages
            assert app.chat_ui_panel.messages[0] == {"role": "user", "content": "Say hello"}
            assert "Hello World!" in app.chat_ui_panel.messages[1]["content"]
            rendered = app.chat_ui_panel.get_transcript_text()
            assert "Say hello" in rendered and "thinking..." in rendered and "Hello World!" in rendered and "print('hi')" in rendered, rendered
            # Enter submits in Chat UI (matching Send button); Shift+Enter inserts a newline!
            class _FakeEvt:
                state = 0
            class _FakeShiftEvt:
                state = 0x0001
            assert app.chat_ui_panel._on_return_key(_FakeShiftEvt()) is None
            assert app.chat_ui_panel._on_return_key(_FakeEvt()) == "break"
            for seq in ("<Return>", "<KP_Enter>"):
                assert bool(app.chat_ui_panel.input_box._textbox.bind(seq)), f"Chat UI must bind {seq} to send!"
            assert "Shift+Enter: new line" in app.chat_ui_panel._default_hint
            # Embedded Cline UI must NOT mount an extra composer bar underneath and must allow native Enter input
            assert not hasattr(app, "cline_composer"), "Cline UI must remain clean without an extra composer box underneath!"
            assert not getattr(app.cline_embed, "_block_enter_submit", False)
            # Click Send with '/clear' -> clears history & cards
            app.chat_ui_panel.input_box.insert("1.0", "/clear")
            app.chat_ui_panel._on_action_btn()
            assert app.chat_ui_panel.messages == [] and "Conversation history cleared" in app.chat_ui_panel.get_transcript_text()
            # Click Send with '/exit' -> toggles cleanly back to Embedded Cline UI!
            app.chat_ui_panel.input_box.insert("1.0", "/exit")
            app.chat_ui_panel._on_action_btn()
            assert app._simple_chat_active is False and app._simple_chat_slot is None
            assert cl_map[2].cget("text") == "Chat UI" and bool(app.console_split.winfo_manager()) and (not bool(app.chat_ui_panel.winfo_manager()))
            # Also verify backend stream_simple_chat_turn directly
            ok_sc, rep_sc, _m_sc = bk.stream_simple_chat_turn(
                app._llm_slots[1], [{"role": "user", "content": "Say hello"}],
                show_thinking=True, on_chunk=lambda tok, is_th: sc_chunks.append((tok, is_th)),
            )
            assert ok_sc is True and "Hello World!" in rep_sc and ("thinking...", True) in sc_chunks, (ok_sc, rep_sc, sc_chunks)
        finally:
            sc_srv.shutdown(); sc_srv.server_close()
        # Turning OFF LocalLLM (stopped / offline / disabled) MUST hide the Chat UI pill immediately, and show it again when online!
        orig_states_cu = dict(app._llm_slot_states)
        try:
            app._llm_slot_states[1] = ("red", "Offline (stopped)")
            app._refresh_context_strip()
            assert not bool(cl_map[1].winfo_manager()), "Chat UI pill remained visible after LocalLLM was stopped!"
            app._llm_slot_states[1] = ("green", "Ready")
            app._refresh_context_strip()
            assert bool(cl_map[1].winfo_manager()), "Chat UI pill did not reappear when LocalLLM came back online!"
            app._llm_slots[2]["enabled"] = 0
            app._refresh_context_strip()
            assert not bool(cl_map[3].winfo_manager()), "Chat UI pill remained visible for a disabled LLM slot!"
            app._llm_slots[2]["enabled"] = 1
            app._refresh_context_strip()
            assert bool(cl_map[3].winfo_manager())
            # Deactivating LocalLLM via toggle switch MUST persist enabled=0 + local_llm_user_stopped='1' (never flipping back on)
            app._llm_slot_states[1] = ("green", "Ready")
            app._llm_slots[0]["enabled"] = 1
            app._toggle_console_local_llm_server(
                1,
                stopper=lambda _r: True,
                running_checker=lambda _r: False,
                synchronous=True,
            )
            assert app._slot_is_enabled(1) is False, "LocalLLM remained enabled=1 after toggle OFF!"
            assert bk.get_app_kv("local_llm_user_stopped", "0", db_path=app._db_path) == "1"
            assert not bool(cl_map[1].winfo_manager()), "Chat UI pill remained visible after LocalLLM toggle OFF!"
            # Toggle back ON clears user-stopped flag and persists enabled=1
            app._toggle_console_local_llm_server(
                1,
                starter=lambda _r: "Started mock LocalLLM",
                running_checker=lambda _r: True,
                synchronous=True,
            )
            assert app._slot_is_enabled(1) is True
            assert bk.get_app_kv("local_llm_user_stopped", "0", db_path=app._db_path) == "0"
            assert app._local_llm_toggle_busy == "verifying" and app._llm_slot_states[1][0] == "amber"
            app._local_llm_toggle_busy = ""
            app._update_thinking_progress({"phase": "done"})
            # Auto Select dropdown MUST only list active (enabled + online) LLM servers/models, and handle 0 active cleanly!
            app._llm_slot_states[1] = ("green", "Ready")
            app._llm_slot_states[2] = ("red", "Offline")
            app._llm_slot_states[3] = ("amber", "Model unavailable")
            app._refresh_context_strip()
            app._refresh_llm_dropdown()
            assert app.get_selected_llm_slots() == [1], app.get_selected_llm_slots()
            assert set(app._llm_choice_map.values()) == {None, 1}, app._llm_choice_map
            assert app.llm_choice_var.get() == "Auto Select"
            # When ALL LLMs are offline/disabled -> 0 active LLMs handled cleanly
            app._llm_slot_states[1] = ("red", "Offline (stopped)")
            app._refresh_context_strip()
            app._refresh_llm_dropdown()
            assert app.get_selected_llm_slots() == []
            assert app._has_any_online_llm() is False
            assert app.llm_choice_var.get() == "No Active LLMs"
            assert app._llm_choice_map == {}
            # Restoring Slot 1 online repopulates Auto Select automatically
            app._llm_slot_states[1] = ("green", "Ready")
            app._refresh_context_strip()
            app._refresh_llm_dropdown()
            assert app.get_selected_llm_slots() == [1] and app.llm_choice_var.get() == "Auto Select"
            # Manual selection (Auto Select OFF) MUST stay pinned even when chosen slot goes offline (never silently switches!)
            app._llm_slot_states[2] = ("green", "Ready")
            app._refresh_llm_dropdown()
            app.set_selected_llm_slots([2])
            assert app._llm_auto_var.get() is False and app.get_selected_llm_slots() == [2]
            app._llm_slot_states[2] = ("red", "Offline")
            app._refresh_llm_dropdown()
            assert app._llm_auto_var.get() is False and app.get_selected_llm_slots() == [2], (
                app._llm_auto_var.get(), app.get_selected_llm_slots(), app.llm_choice_var.get(),
            )
            assert "[Offline]" in app.llm_choice_var.get(), app.llm_choice_var.get()
            app.set_selected_llm_slots(None)
            assert app._llm_auto_var.get() is True and app.llm_choice_var.get() == "Auto Select"
            # Verify Plan (LLM *) button: visible ONLY on Cline UI form (hidden on Project Explorer), exact same uniform size as New Project/Open Project,
            # picks best online Cloud first, falls back to largest online LAN model, and disables cleanly when neither Cloud nor LAN is available (or in Act mode)
            assert bool(app._verify_plan_wrap.winfo_manager()), "Verify Plan must be visible on Cline UI form"
            app.show_console_setup_form()
            assert not bool(app._verify_plan_wrap.winfo_manager()), "Verify Plan must be hidden on Project Explorer form"
            app._sync_console_view_mode(launch_cline=False)
            assert bool(app._verify_plan_wrap.winfo_manager()), "Verify Plan must reappear when returning to Cline UI form"
            assert int(app._verify_plan_wrap.cget("width")) == int(app._new_project_wrap.cget("width"))
            assert int(app._verify_plan_wrap.cget("height")) == int(app._new_project_wrap.cget("height"))
            orig_vp_slots = list(app._llm_slots)
            orig_vp_turns = list(app._chat_turns)
            orig_vp_hashes = dict(app._verified_plan_hashes)
            orig_vp_cid = app._conv_id
            try:
                app._conv_id = "sess_verify_plan_test"
                app._verified_plan_hashes.clear()
                app._llm_slots = [
                    {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:11438/v1", "model": "Qwen4-35B-A3B", "enabled": 1},
                    {"slot": 2, "name": "LAN Small", "tier": "LAN", "provider": "openai", "base_url": "http://192.168.0.16:11434/v1", "model": "qwen3-14b:q4_K_M", "enabled": 1},
                    {"slot": 3, "name": "Cloud Gemini", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-4-neon", "enabled": 1},
                ]
                app._llm_slot_states = {1: ("green", "Ready"), 2: ("green", "Ready"), 3: ("green", "Ready")}
                app.mode_var.set("Plan")
                # 1) No plan outline yet -> MUST stay disabled even when online Cloud LLM is ready
                app._chat_turns = []
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "disabled", "Verify Plan must stay disabled when no plan exists yet"
                assert str(app.verify_plan_cloud_btn.cget("text")) == "Verify Plan (LLM 3)", app.verify_plan_cloud_btn.cget("text")
                # 2) Unverified plan outline appears -> enables with best Cloud LLM caption
                plan_v1 = "Plan Step 1: Inspect database schema.\nPlan Step 2: Add migration script and unit tests."
                app._chat_turns = [("user", "Design safe DB migration"), ("assistant", plan_v1)]
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "normal"
                assert str(app.verify_plan_cloud_btn.cget("text")) == "Verify Plan (LLM 3)", app.verify_plan_cloud_btn.cget("text")
                # 3) Once verified, button disables until plan changes
                app._show_cloud_plan_review_card({
                    "ok": True, "verdict": "APPROVE", "critique": "Looks solid.",
                    "cloud_slot": 3, "cloud_model": "gemini-4-neon",
                    "scope_key": app._plan_verify_scope_key(),
                    "plan_hash": pllm.compute_plan_fingerprint(plan_v1),
                    "elapsed_ms": 250,
                })
                assert str(app.verify_plan_cloud_btn.cget("state")) == "disabled", "Verify Plan must disable once current plan is verified"
                # 4) Updating/changing the plan outline re-enables the button
                plan_v2 = plan_v1 + "\nPlan Step 3: Add rollback script and smoke check."
                app._chat_turns.append(("assistant", plan_v2))
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "normal", "Verify Plan must re-enable when plan changes"
                # In Act mode, disabled while keeping the resolved LLM caption
                app.mode_var.set("Act")
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "disabled"
                # When Cloud is offline, falls back to largest online LAN model
                app.mode_var.set("Plan")
                app._llm_slot_states[3] = ("red", "Offline")
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "normal"
                assert str(app.verify_plan_cloud_btn.cget("text")) == "Verify Plan (LLM 2)", app.verify_plan_cloud_btn.cget("text")
                # With two online LAN models (14B vs 70B), picks the largest LAN model (70B)
                app._llm_slots = [
                    {"slot": 1, "name": "LAN 14B", "tier": "LAN", "provider": "openai", "base_url": "http://192.168.0.15:11434/v1", "model": "qwen3-14b:q8_0", "enabled": 1},
                    {"slot": 2, "name": "LAN 70B", "tier": "LAN", "provider": "openai", "base_url": "http://192.168.0.16:11434/v1", "model": "llama3.3-70b:q4_K_M", "enabled": 1},
                    {"slot": 3, "name": "Cloud", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-2.5-flash", "enabled": 1},
                ]
                app._llm_slot_states = {1: ("green", "Ready"), 2: ("green", "Ready"), 3: ("red", "Offline")}
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "normal"
                assert str(app.verify_plan_cloud_btn.cget("text")) == "Verify Plan (LLM 2)", app.verify_plan_cloud_btn.cget("text")
                # With two online Cloud models (flash vs pro), picks the best Cloud model (pro)
                app._llm_slots = [
                    {"slot": 1, "name": "Cloud Flash", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-2.5-flash", "enabled": 1},
                    {"slot": 2, "name": "Cloud Pro", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-2.5-pro", "enabled": 1},
                ]
                app._llm_slot_states = {1: ("green", "Ready"), 2: ("green", "Ready")}
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "normal"
                assert str(app.verify_plan_cloud_btn.cget("text")) == "Verify Plan (LLM 2)", app.verify_plan_cloud_btn.cget("text")
                # When ONLY Local LLM is online (no Cloud, no LAN), button MUST disable cleanly
                app._llm_slots = [
                    {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:11438/v1", "model": "Qwen4-35B-A3B", "enabled": 1},
                    {"slot": 2, "name": "LAN", "tier": "LAN", "provider": "openai", "base_url": "http://192.168.0.16:11434/v1", "model": "qwen3-32b", "enabled": 1},
                    {"slot": 3, "name": "Cloud", "tier": "Cloud", "provider": "gemini", "base_url": "", "model": "gemini-4-neon", "enabled": 1},
                ]
                app._llm_slot_states = {1: ("green", "Ready"), 2: ("red", "Offline"), 3: ("red", "Offline")}
                app._sync_verify_plan_btn()
                assert str(app.verify_plan_cloud_btn.cget("state")) == "disabled"
                assert str(app.verify_plan_cloud_btn.cget("text")) == "Verify Plan", app.verify_plan_cloud_btn.cget("text")
            finally:
                app._llm_slots = orig_vp_slots
                app._chat_turns = orig_vp_turns
                app._verified_plan_hashes = orig_vp_hashes
                app._conv_id = orig_vp_cid
                app._sync_verify_plan_btn()
            # Zero-restart live hot-switch: switching LLMs while Auto-Router is active MUST NOT restart Embedded Cline
            restarts: list[bool] = []
            orig_sh, orig_rtr_f, orig_ce_start = app._start_hidden, app._cline_started_with_router, app.cline_embed.start
            orig_is_run = type(app.cline_embed).is_running
            had_rtr = getattr(app, "_auto_router", None) is not None and getattr(app._auto_router, "is_running", False)
            try:
                if not had_rtr:
                    app._ensure_auto_router()
                app._start_hidden = False
                app._cline_started_with_router = True
                app.cline_embed.start = lambda *a, **kw: restarts.append(bool(kw.get("force_restart")))  # type: ignore[method-assign]
                type(app.cline_embed).is_running = property(lambda _s: True)  # type: ignore[assignment]
                app._sync_embedded_cline_llm(restart_if_running=True)
                assert restarts == [], f"Auto-Router hot-switch must not restart Embedded Cline: {restarts}"
            finally:
                app._start_hidden, app._cline_started_with_router, app.cline_embed.start = orig_sh, orig_rtr_f, orig_ce_start
                type(app.cline_embed).is_running = orig_is_run  # type: ignore[assignment]
                if not had_rtr:
                    bk.stop_auto_router()
                    app._auto_router = None
        finally:
            app._llm_slot_states = orig_states_cu
        # Open Change LLM form for Slot 1 and verify 'Chat URL:' sits directly above 'API URL:' (no 'Base URL:')
        app._change_console_llm_slot(1)
        dlg_c = app._console_active_inline
        assert dlg_c is not None and getattr(dlg_c, "_chat_link_lbl", None) is not None
        assert str(dlg_c._chat_link_lbl.cget("text")).startswith("http://127.0.0.1:8080/")
        assert dlg_c._chat_link_lbl.cget("bg") == "#e8f0fe" and cl_map[1].cget("bg") == "#e8f0fe"
        frm_c = [w for w in dlg_c.winfo_children() if isinstance(w, hub.ttk.Frame)][0]
        lbl_rows = {
            str(w.cget("text")): int(w.grid_info().get("row", -1))
            for w in frm_c.winfo_children()
            if isinstance(w, hub.ttk.Label) and str(w.cget("text")).strip()
        }
        assert "Base URL:" not in lbl_rows and "Chat URL:" in lbl_rows and "API URL:" in lbl_rows and "Context / Load:" in lbl_rows, lbl_rows
        assert lbl_rows["Chat URL:"] < lbl_rows["API URL:"], lbl_rows
        assert str(dlg_c._ctx_cb.get()) == "Auto (Recommended)" and str(dlg_c._load_mode_cb.get()) == "Auto (Recommended)"
        assert getattr(dlg_c, "_local_model_picker", None) is not None and hasattr(dlg_c._local_model_picker, "gpu_cb")
        # Verify detect_all_gpus() merges OS-detected AMD GPU even if llama-server only listed an NVIDIA GPU
        import llm as _pllm_g
        _orig_l, _orig_o = _pllm_g._detect_gpus_from_llama_server, _pllm_g._detect_gpus_from_os
        try:
            _pllm_g._detect_gpus_from_llama_server = lambda _r=None: [
                {"device_id": "Vulkan0", "name": "Quadro P2000", "vendor": "NVIDIA", "vram_total_gb": 5.1, "vram_free_gb": 4.4, "source": "llama-server"}
            ]
            _pllm_g._detect_gpus_from_os = lambda: [
                {"device_id": "Vulkan0", "name": "AMD Radeon RX 9060 XT", "vendor": "AMD", "vram_total_gb": 15.9, "vram_free_gb": 15.9, "source": "windows-reg"},
                {"device_id": "Vulkan1", "name": "NVIDIA Quadro P2000", "vendor": "NVIDIA", "vram_total_gb": 5.0, "vram_free_gb": 3.8, "source": "nvidia-smi"},
            ]
            hw_m = _pllm_g.detect_host_hardware(None)
            assert hw_m["gpu_name"] == "AMD Radeon RX 9060 XT" and hw_m["vram_total_gb"] == 15.9 and len(hw_m["gpus"]) == 2, hw_m
        finally:
            _pllm_g._detect_gpus_from_llama_server, _pllm_g._detect_gpus_from_os = _orig_l, _orig_o
        # Verify pick_default_gpu prefers most available VRAM + headless (not connected to a display)
        g_disp_16 = {"device_id": "Vulkan0", "name": "GPU Display 16G", "vram_total_gb": 16.0, "vram_free_gb": 14.8, "has_display": True}
        g_head_16 = {"device_id": "Vulkan1", "name": "GPU Headless 16G", "vram_total_gb": 16.0, "vram_free_gb": 14.0, "has_display": False}
        assert _pllm_g.pick_default_gpu([g_disp_16, g_head_16])["device_id"] == "Vulkan1"
        g_disp_24 = {"device_id": "Vulkan0", "name": "GPU Display 24G", "vram_total_gb": 24.0, "vram_free_gb": 22.0, "has_display": True}
        g_head_4 = {"device_id": "Vulkan1", "name": "GPU Headless 4G", "vram_total_gb": 4.0, "vram_free_gb": 3.9, "has_display": False}
        assert _pllm_g.pick_default_gpu([g_disp_24, g_head_4])["device_id"] == "Vulkan0"
        # Verify Go and Rust are supported Software Application languages
        import workspace as _hp_gr
        sw_caps = {c["id"]: c for c in _hp_gr.list_capability_choices_for_type("Software Application")}
        assert "go" in sw_caps and "rust" in sw_caps, list(sw_caps.keys())
        assert "Go" in _hp_gr.PROJECT_TAXONOMY["Software Application"] and "Rust" in _hp_gr.PROJECT_TAXONOMY["Software Application"]
        assert "Git Bash" not in app._get_available_right_pane_modes()
        # Verify deduplication of downloaded + live HF recommended models (same model family must never appear twice!)
        import ui_views as _hsu_dd
        dd_opts, dd_map = _hsu_dd.build_deduped_model_dropdown_items(
            [
                {"repo": "unsloth/Qwen4-35B-A3B-GGUF", "name": "unsloth/Qwen4-35B-A3B-GGUF [UD-Q4_K_M, 2 shards]", "size_gb": 32.8, "fit_label": "Hybrid GPU+RAM", "best_match": True},
                {"repo": "unsloth/gemma-4-26B-A4B-it-GGUF", "name": "unsloth/gemma-4-26B-A4B-it-GGUF [UD-Q4_K_M]", "size_gb": 15.8, "fit_label": "Hybrid GPU+RAM"},
            ],
            [
                {"filename": "unsloth_Qwen4-35B-A3B-GGUF/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "size_gb": 34.1},
                {"filename": "other-local-model-q4_k_m.gguf", "size_gb": 4.2},
            ],
        )
        q4_hits = [o for o in dd_opts if "qwen4-35b-a3b" in o.lower()]
        assert len(q4_hits) == 1 and "[Downloaded]" in q4_hits[0] and dd_map[q4_hits[0]].get("_downloaded") is True, dd_opts
        assert len(dd_opts) == 3, dd_opts
        assert str(app._console_llm_change_btns[1].cget("text")) == "Setup"
        assert app._parse_optional_ctx_choice("Auto (Recommended)") == 0 and app._parse_optional_ctx_choice("65536") == 65536
        assert app._parse_optional_load_mode("Fast Hybrid (no-mmap)") == "none" and app._parse_optional_load_mode("Auto (Recommended)") == "auto"
        app._close_console_inline_panel()
        # Verify real live inference verification before Active/Green + OOM detection (timeouts NEVER trigger OOM!)
        assert bk.is_model_load_memory_error("HTTP 500: failed to load model - out of memory") is True
        assert bk.is_model_load_memory_error("Model will not load") is True
        assert bk.is_model_load_memory_error("Ready") is False
        assert bk.is_model_load_memory_error("Model failed to load: timed out") is False
        assert bk.is_model_load_memory_error("Model failed to load: The read operation timed out") is False
        assert bk.is_model_load_memory_error("Loading model (warming up)...") is False
        probe_hits = {"post": 0, "fail": True, "status": "loading"}
        class _ProbeVerifyH(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                if self.path.startswith("/v1/models"):
                    b = json.dumps({"data": [{"id": "test-gguf", "status": {"value": probe_hits["status"]}}]}).encode()
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
                else:
                    self.send_response(404); self.end_headers()
            def do_POST(self):
                probe_hits["post"] += 1
                _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if probe_hits["fail"]:
                    b = json.dumps({"error": {"message": "Model will not load: out of memory"}}).encode()
                    self.send_response(500); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
                else:
                    b = json.dumps({"id": "ok1", "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}}]}).encode()
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        pv_srv = ThreadingHTTPServer(("127.0.0.1", 0), _ProbeVerifyH)
        threading.Thread(target=pv_srv.serve_forever, daemon=True).start()
        try:
            pvp = pv_srv.server_address[1]
            pv_slot = {"slot": 99, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{pvp}/v1", "model": "test-gguf", "enabled": 1}
            with tempfile.TemporaryDirectory(prefix="pv_cdata_") as pv_td:
                bk.invalidate_slot_inference_cache(99)
                # While router reports status=loading -> MUST stay Amber 'Loading model...' (0 POSTs, never Red/OOM!)
                c_ld, m_ld = bk.probe_llm_slot(pv_slot, False, data_dir=Path(pv_td))
                assert c_ld == "amber" and "loading" in m_ld.lower() and probe_hits["post"] == 0, (c_ld, m_ld, probe_hits)
                # Once loaded but returning genuine OOM HTTP 500 -> Red + OOM detected
                probe_hits["status"] = "loaded"
                c_fail, m_fail = bk.probe_llm_slot(pv_slot, False, data_dir=Path(pv_td))
                assert c_fail == "red" and "failed to load" in m_fail.lower(), (c_fail, m_fail)
                assert bk.is_model_load_memory_error(m_fail) is True
                # Now server recovers; invalidate cache and verify 200 completion turns green AND caches subsequent polls!
                probe_hits["fail"] = False
                bk.invalidate_slot_inference_cache(99)
                c_ok, m_ok = bk.probe_llm_slot(pv_slot, False, data_dir=Path(pv_td))
                assert c_ok == "green", (c_ok, m_ok)
                posts_after_ok = probe_hits["post"]
                c_ok2, _m_ok2 = bk.probe_llm_slot(pv_slot, False, data_dir=Path(pv_td))
                assert c_ok2 == "green" and probe_hits["post"] == posts_after_ok, "Verified inference must be cached on steady polls"
        finally:
            pv_srv.shutdown(); pv_srv.server_close()
            bk.invalidate_slot_inference_cache(99)
        # Verify bottom Embedded Cline Send bar (zero duplicate text box) + always-visible 'Send' label + dedicated hook thread!
        import cline as _ecl_t
        assert hasattr(app, "cline_footer_bar") and bool(app.cline_footer_bar.winfo_manager())
        assert app.cline_footer_bar.pack_info().get("side") == "bottom", app.cline_footer_bar.pack_info()
        assert not any(w.winfo_class() in ("Text", "Entry", "TEntry") for w in app.cline_footer_bar.winfo_children())
        assert hasattr(app, "cline_send_btn") and app.cline_send_btn.master is app.cline_footer_bar and bool(app.cline_send_btn.winfo_manager())
        assert app.cline_embed._enter_inserts_newline is True and app.workspace_embed._enter_inserts_newline is False
        assert app.cline_embed.submit_current_input() is True
        assert isinstance(app.cline_send_btn, hub.chat_ui.ctk.CTkButton)
        assert app.cline_send_btn.cget("corner_radius") == 8
        app._local_llm_toggle_busy = "verifying"
        app._sync_composer_llm_readiness()
        assert str(app.cline_send_btn.cget("state")) == "disabled"
        assert str(app.cline_send_btn.cget("text")) == "Send \u27a4"
        assert app.cline_send_btn.cget("fg_color") == hub.chat_ui.BG_BTN_DIS
        assert "loading" in str(app.cline_footer_hint_lbl.cget("text")).lower() or "starting" in str(app.cline_footer_hint_lbl.cget("text")).lower()
        app._local_llm_toggle_busy = ""
        app._llm_slot_states[1] = ("green", "Ready")
        app._sync_composer_llm_readiness()
        assert str(app.cline_send_btn.cget("state")) == "normal" and str(app.cline_send_btn.cget("text")) == "Send \u27a4"
        assert app.cline_send_btn.cget("fg_color") == hub.chat_ui.BG_BTN_PRI
        assert app.toggle_simple_chat_ui(1) is True and (not bool(app.cline_footer_bar.winfo_manager()))
        assert app.toggle_simple_chat_ui(None) is False and bool(app.cline_footer_bar.winfo_manager())
        # Pure key-routing matrix (Shift+Enter=newline ONLY in Cline's instruction composer; plain Enter passes through to send/confirm!)
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_RETURN, _ecl_t.WM_KEYDOWN, shift=True, enter_inserts_newline=True, in_instruction_composer=True) == "newline"
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_RETURN, _ecl_t.WM_KEYUP, shift=True, enter_inserts_newline=True, in_instruction_composer=True) == "swallow"
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_RETURN, _ecl_t.WM_KEYDOWN, shift=True, enter_inserts_newline=True, in_instruction_composer=False) is None
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_RETURN, _ecl_t.WM_KEYUP, shift=True, enter_inserts_newline=True, in_instruction_composer=False) is None
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_RETURN, _ecl_t.WM_KEYDOWN, enter_inserts_newline=True, in_instruction_composer=True) is None
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_RETURN, _ecl_t.WM_KEYUP, enter_inserts_newline=True, in_instruction_composer=True) is None
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_RETURN, _ecl_t.WM_KEYDOWN, shift=True, enter_inserts_newline=False) is None
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_C, _ecl_t.WM_KEYDOWN, ctrl=True, enter_inserts_newline=True, in_instruction_composer=False) == "copy"
        assert _ecl_t.decide_embedded_key_action(_ecl_t.VK_V, _ecl_t.WM_KEYDOWN, ctrl=True, enter_inserts_newline=True, in_instruction_composer=False) == "paste"
        # Screen-state classification: Enter MUST NOT be overridden on folder trust, approvals, questions, menus, or startup
        _trust_scr = (
            "T  C:\\Development\\IT Infrastructure\n|\n"
            "|  Cline automatically loads rules, skills, hooks, and plugins from this\n"
            "|  folder, and can read, edit, and run its files.\n|\n"
            "*  Do you trust the files in this folder?\n"
            "|  > Yes, I trust this folder\n"
            "|    No, exit\n"
            "|  ↑/↓ to navigate • Enter: confirm\n"
        )
        assert _ecl_t.is_cline_awaiting_enter_response(_trust_scr) is True
        assert _ecl_t.is_cline_in_instruction_composer(_trust_scr) is False
        assert _ecl_t.is_cline_in_instruction_composer("") is False
        _approval_scr = (
            "Allow tool execution?\n"
            "> Approve\n  Reject\n"
            "↑/↓ navigate, Enter to confirm, Esc to cancel\n"
            " auto-router (148) $0.00   ● Plan ○ Act (Tab)\n"
        )
        assert _ecl_t.is_cline_awaiting_enter_response(_approval_scr) is True
        assert _ecl_t.is_cline_in_instruction_composer(_approval_scr) is False
        _ask_q_scr = (
            "Which database should we target?\n"
            "> SQLite\n  PostgreSQL\n"
            "↑/↓ navigate, Enter to select, Esc to cancel\n"
        )
        assert _ecl_t.is_cline_in_instruction_composer(_ask_q_scr) is False
        _upd_scr = "New version available!\nPress Enter to update now, Esc to keep the Hub running\n"
        assert _ecl_t.is_cline_in_instruction_composer(_upd_scr) is False
        # Normal Plan/Act instruction composer (even if older conversation above divider mentions 'Enter to confirm') -> True!
        _composer_scr = (
            " * Earlier reply: When prompted by git, press Enter to confirm.\n"
            "────────────────────────────────────────────────────────────────────\n"
            "❯ Write a clean PowerShell script\n"
            "────────────────────────────────────────────────────────────────────\n"
            " auto-router (148) $0.00                        ● Plan ○ Act (Tab)\n"
            " C:\\Development\\AI\\AI Agents\\AI Primer Agent\n"
            " ⏵⏵ Auto-approve all enabled (Shift+Tab)\n"
        )
        assert _ecl_t.is_cline_awaiting_enter_response(_composer_scr) is False
        assert _ecl_t.is_cline_in_instruction_composer(_composer_scr) is True
        assert app.cline_embed._cline_in_instruction_composer is False, "Must default safely to False until composer is observed"
        if sys.platform == "win32":
            import ctypes as _ct_hk
            main_tid = int(_ct_hk.windll.kernel32.GetCurrentThreadId())
            hk_host = _ecl_t.EmbeddedClineHost(app, command_builder=lambda _c, _i: None, headless=False, enter_inserts_newline=True)
            try:
                hk_host._install_clipboard_key_hook()
                assert hk_host._kbd_hook_handle != 0 and hk_host._kbd_hook_tid not in (0, main_tid)
                hk_host._uninstall_clipboard_key_hook()
                assert hk_host._kbd_hook_handle == 0 and hk_host._kbd_hook_tid == 0
            finally:
                hk_host._uninstall_clipboard_key_hook()
                hk_host.destroy()
            _verify_live_cline_newline_and_stop(app, _ecl_t)
        # Verify zero runtime production modules import pyinstrument or hub_test_profiler (zero EXE/user bloat)
        import hub_test_profiler as _htp
        for pyf in BIN_DIR.glob("*.py"):
            if pyf.name in ("test_dev_hub.py", "hub_test_profiler.py"):
                continue
            src_txt = pyf.read_text(encoding="utf-8", errors="ignore")
            assert "import pyinstrument" not in src_txt and "hub_test_profiler" not in src_txt, f"Runtime module {pyf.name} must not import test profiler!"
        with _htp.ProfileSession("self_check", budget_ms=2000.0) as _ps_chk:
            _ = sum(range(1000))
        _ps_chk.assert_within_budget()
        assert _ps_chk.backend in ("pyinstrument", "cprofile")
        # Verify centered dialog geometry helper positions a dialog cleanly within screen bounds & over parent
        import ui_views as _hcui_t
        assert hub.messagebox is _hcui_t.centered_messagebox
        tdlg = hub.tk.Toplevel(app)
        try:
            tdlg.withdraw()
            cx, cy = _hcui_t.center_window_over_parent(tdlg, app)
            assert cx >= 16 and cy >= 16, (cx, cy)
        finally:
            tdlg.destroy()
    finally:
        app._llm_slots = orig_chat_slots
        app._refresh_context_strip()
    led_keys = list(app._led_rows.keys())
    assert "local" not in led_keys, f"'Project:' item must NOT be listed in ctx_list_frame: {led_keys}"
    # LLMs/Tasks toggle withdrawn: panel lists LLMs only; LLMs, Tasks, Show Closed & right-side Browse removed
    assert not hasattr(app, "_ctx_mode_llms_btn"), "LLMs toggle button must be removed"
    assert not hasattr(app, "_ctx_mode_tasks_btn"), "Tasks toggle button must be removed"
    assert not hasattr(app, "_ctx_show_closed_chk"), "Show Closed checkbox must be removed"
    assert not hasattr(app, "set_context_list_mode"), "set_context_list_mode must be withdrawn"
    # Browse button moved inline next to Project Folder text and BEFORE the '|' Hostname splitter
    assert getattr(app, "_project_browse_btn", None) is not None and str(app._project_browse_btn.cget("text")) == "Browse"
    assert app._project_browse_btn.master == app.ctx_info_bar, "Browse button must live inline in ctx_info_bar (not ctx_hdr_r)"
    info_pack = list(app.ctx_info_bar.pack_slaves())
    assert info_pack.index(app.ctx_proj_info_lbl) + 1 == info_pack.index(app._project_browse_btn)
    assert info_pack.index(app._project_browse_btn) + 1 == info_pack.index(app.ctx_host_info_lbl)
    assert app.ctx_host_info_var.get().lstrip().startswith("|"), app.ctx_host_info_var.get()
    assert hasattr(app, "_add_llm_btn") and app._add_llm_btn.master == app.ctx_foot_bar and str(app._add_llm_btn.cget("text")) == "+ Add LLM"
    foot_pack = list(app.ctx_foot_bar.pack_slaves())
    assert foot_pack.index(app.toggle_panels_btn) == 0 and foot_pack.index(app._add_llm_btn) == 1, foot_pack
    assert str(app.toggle_panels_btn.pack_info().get("side")) == "right" and str(app._add_llm_btn.pack_info().get("side")) == "right"
    assert hasattr(app, "ctx_ws_info_var") and "Active LLM" not in app.ctx_ws_info_var.get()

    # Verify '+ Add LLM' button, strict max-3 limit, and automatic vertical height sizing for 1, 2, and 3 displayed LLMs
    orig_add_slots = [dict(s) for s in app._llm_slots]
    orig_add_states = dict(app._llm_slot_states)
    orig_add_hidden = set(app._console_hidden_llm_slots)
    try:
        app._console_hidden_llm_slots.clear()
        app._llm_slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:11438/v1", "model": "qwen-test-1", "context_window": 32768, "max_tokens": 8192, "enabled": 1},
        ]
        app._llm_slot_states = {1: ("green", "Ready")}
        app._ctx_structure_sig = None
        app._refresh_context_strip()
        assert len(app._get_listed_llm_slots()) == 1
        assert bool(app._add_llm_btn.winfo_manager()) and str(app._add_llm_btn.cget("state")) == "normal"
        h_1 = int(app._saved_top_heights[1])
        c_1 = int(app.ctx_canvas.cget("height"))

        # Add LLM 2 via '+ Add LLM' button handler
        assert app._add_console_llm_slot() is True
        dlg_add2 = app._console_active_inline
        assert dlg_add2 is not None and getattr(dlg_add2, "_is_new", False) is True and getattr(dlg_add2, "_slot_num", 0) == 2
        # Blank model must be rejected cleanly
        dlg_add2._mdl_v.set("")
        dlg_add2._apply_fn()
        assert len(app._get_listed_llm_slots()) == 1 and app._console_active_inline is dlg_add2
        dlg_add2._name_v.set("LAN Test")
        dlg_add2._tier_v.set("LAN")
        dlg_add2._prov_v.set("openai")
        dlg_add2._url_v.set("http://192.168.0.99:11434/v1")
        dlg_add2._mdl_v.set("lan-test-2")
        dlg_add2._apply_fn()
        assert [int(s["slot"]) for s in app._get_listed_llm_slots()] == [1, 2]
        assert str(app._add_llm_btn.cget("state")) == "normal"
        h_2 = int(app._saved_top_heights[1])
        c_2 = int(app.ctx_canvas.cget("height"))
        assert h_2 > h_1 and c_2 > c_1, f"Panel height must grow for 2 LLMs vs 1 LLM: h=({h_1},{h_2}) c=({c_1},{c_2})"

        # Add LLM 3 via '+ Add LLM' -> hits maximum of 3 listed & disables button
        assert app._add_console_llm_slot() is True
        dlg_add3 = app._console_active_inline
        assert dlg_add3 is not None and getattr(dlg_add3, "_is_new", False) is True and getattr(dlg_add3, "_slot_num", 0) == 3
        dlg_add3._name_v.set("Cloud Gemini")
        dlg_add3._tier_v.set("Cloud")
        dlg_add3._prov_v.set("gemini")
        dlg_add3._url_v.set("")
        dlg_add3._mdl_v.set("gemini-2.5-flash")
        dlg_add3._apply_fn()
        assert [int(s["slot"]) for s in app._get_listed_llm_slots()] == [1, 2, 3]
        assert str(app._add_llm_btn.cget("state")) == "disabled", "+ Add LLM must disable once 3 LLMs are listed"
        assert app._add_console_llm_slot() is False, "Must refuse adding a 4th LLM when 3 are already listed"
        h_3 = int(app._saved_top_heights[1])
        c_3 = int(app.ctx_canvas.cget("height"))
        assert h_3 > h_2 > h_1 and c_3 > c_2 > c_1, f"Heights must increase strictly 1<2<3: h=({h_1},{h_2},{h_3}) c=({c_1},{c_2},{c_3})"

        # Removing slot 3 shrinks height back to 2-row height and re-enables '+ Add LLM'
        assert app._remove_console_llm_slot(3) is True
        assert [int(s["slot"]) for s in app._get_listed_llm_slots()] == [1, 2]
        assert str(app._add_llm_btn.cget("state")) == "normal"
        h_2b = int(app._saved_top_heights[1])
        c_2b = int(app.ctx_canvas.cget("height"))
        assert h_2b == h_2 and c_2b == c_2 and h_2b < h_3, (h_2b, h_2, h_3, c_2b, c_2)
        assert bool(app._add_llm_btn.winfo_manager()), "+ Add LLM must stay visible in LLMs-only Active Project panel"

        # Verify GitHub auto-update UI badge, notification banner, Skip persistence & Update Dialog
        import workspace as _hupd_ui
        assert hasattr(app, "app_update_badge_lbl") and f"v{_hupd_ui.APP_VERSION}" in str(app.app_update_badge_lbl.cget("text"))
        assert not app._update_banner_bar.winfo_manager(), "Update banner must stay hidden when up to date"
        fake_upd = {
            "ok": True, "update_available": True, "source": "release",
            "current_version": _hupd_ui.APP_VERSION, "latest_version": "2.9.0",
            "update_id": "release:v2.9.0:999", "download_url": "https://example.invalid/AI_Primer_Agent.exe",
            "release_url": _hupd_ui.GITHUB_REPO_URL, "published_at": "2027-01-05T12:00:00Z",
            "summary": "Test Update Release", "notes": "Automated test release notes.",
        }
        app._apply_app_update_result(fake_upd, manual=False)
        assert bool(app._update_banner_bar.winfo_manager()), "Update banner must appear when newer release is detected"
        assert "Update Available" in str(app.app_update_badge_lbl.cget("text")) and str(app.app_update_badge_lbl.cget("fg")) == "#1d4ed8"
        upd_dlg = app.open_app_update_dialog(fake_upd)
        assert upd_dlg is not None and str(upd_dlg.upgrade_btn.cget("state")) == "normal"
        upd_dlg._close_clean()
        app._skip_app_update("release:v2.9.0:999")
        assert not app._update_banner_bar.winfo_manager()
        app._apply_app_update_result({"ok": True, "update_available": False, "summary": "Up to date"}, manual=False)
        assert str(app.app_update_badge_lbl.cget("text")) == f"v{_hupd_ui.APP_VERSION}"
        if app._db_path is not None:
            bk.set_app_kv("app_update_skipped_id", "", db_path=app._db_path)
    finally:
        app._llm_slots = orig_add_slots
        app._llm_slot_states = orig_add_states
        app._console_hidden_llm_slots = orig_add_hidden
        if app._db_path is not None:
            for _s in orig_add_slots:
                bk.save_llm_slot(
                    int(_s["slot"]), str(_s.get("name") or ""), str(_s.get("tier") or "Local"),
                    str(_s.get("provider") or "openai"), str(_s.get("base_url") or ""),
                    str(_s.get("model") or ""), int(_s.get("context_window") or 32768),
                    int(_s.get("max_tokens") or 16384), bool(_s.get("enabled", 1)),
                    db_path=app._db_path,
                )
        app._ctx_structure_sig = None
        app._refresh_context_strip()
    with tempfile.TemporaryDirectory(prefix="t11_ws_hdr_") as wtd:
        wpdir = Path(wtd) / "WebProj"
        pydir = Path(wtd) / "PyProj"
        wpdir.mkdir(parents=True)
        pydir.mkdir(parents=True)
        root_logs_tmp = Path(wtd) / "RootLogs"
        wpr = bk.upsert_project_db(str(wpdir), title="WebProj", platform="WordPress & Websites", db_path=app._db_path)
        ppr = bk.upsert_project_db(str(pydir), title="PyProj", platform="Python", db_path=app._db_path)
        loc_ws = next((w for w in bk.list_targets_db(db_path=app._db_path) if w.get("target_type") == "computer"), None)
        assert loc_ws is not None
        # Attach WordPress URL child specifically to WebProj (must NEVER leak onto PyProj!)
        wp_child = bk.upsert_child_service_db(
            int(loc_ws["id"]), "WebProj Site", target_type="url", protocol="http",
            service_app="WordPress", uri_or_path="http://localhost/", db_path=app._db_path,
        )
        bk.attach_target_to_project_db(int(wpr["id"]), int(wp_child["id"]), role="service", db_path=app._db_path)
        py_svc = bk.upsert_child_service_db(
            int(loc_ws["id"]), "Py API", target_type="service", protocol="tcp",
            service_app="FastAPI", port=8000, db_path=app._db_path,
        )
        bk.attach_target_to_project_db(int(ppr["id"]), int(py_svc["id"]), role="service", db_path=app._db_path)
        ws_rec = bk.upsert_target_db(
            name="prod-web", target_type="computer", host="192.168.0.50", port=443,
            protocol="https", service_app="WordPress", uri_or_path="https://site.local",
            project_id=int(wpr["id"]), db_path=app._db_path,
        )
        orig_td = app.topic_dir_var.get()
        orig_pf_t11 = app.platform_var.get()
        orig_pn_t11 = app._project_name
        orig_rlp = app.cline_embed._root_logs_dir_provider
        app.cline_embed._root_logs_dir_provider = lambda: root_logs_tmp
        try:
            # Non-WordPress Python project: full Project details in Active Project header (Name [Type] | Folder [Browse] | Hostname (IP) | Service:Port; NO WordPress/URL/LLM!)
            app._active_task_record = None
            app._project_name = "PyProj"
            app.platform_var.set("Python")
            app.topic_dir_var.set(str(pydir))
            app._refresh_ctx_header_summary()
            py_hdr = app.ctx_ws_info_var.get()
            assert "PyProj [Python]" in py_hdr and str(pydir) in py_hdr and "FastAPI:8000" in py_hdr, py_hdr
            assert "WordPress" not in py_hdr and "http://localhost/" not in py_hdr and "LLM" not in py_hdr, py_hdr
            assert not app.ctx_url_lbl.winfo_manager() and not app._project_url_browse_btn.winfo_manager(), "Website URL & Browse button must stay hidden on non-website projects"

            # Verify hidden-task exclusion in _list_active_project_tasks & per-Task Cline Session save/hydrate/resume + Right Pane Task/Issue inline editor!
            t_a_dir, t_b_dir, t_c_dir = pydir / "Tasks" / "TaskAlpha", pydir / "Tasks" / "TaskBeta", pydir / "Tasks" / "TaskClosed"
            t_h1_dir, t_h2_dir, t_hsub_dir = pydir / "Tasks" / "TaskHiddenDB", pydir / "Tasks" / "TaskHiddenKV", pydir / "Tasks" / "TaskHiddenChild"
            for td_i in (t_a_dir, t_b_dir, t_c_dir, t_h1_dir, t_h2_dir, t_hsub_dir):
                td_i.mkdir(parents=True, exist_ok=True)
            t_alpha = bk.upsert_task_db(str(pydir), str(t_a_dir), "TaskAlpha", "Python", status="Open", description="Initial alpha details", db_path=app._db_path)
            t_beta = bk.upsert_task_db(str(pydir), str(t_b_dir), "TaskBeta", "Python", item_type="Issue", status="In Progress", description="Beta issue details", db_path=app._db_path)
            bk.upsert_task_db(str(pydir), str(t_c_dir), "TaskClosed", "Python", status="Closed", db_path=app._db_path)
            t_hid_db = bk.upsert_task_db(str(pydir), str(t_h1_dir), "TaskHiddenDB", "Python", status="Open", db_path=app._db_path)
            bk.soft_delete_entity("task", int(t_hid_db["id"]), db_path=app._db_path)
            t_hid_kv = bk.upsert_task_db(str(pydir), str(t_h2_dir), "TaskHiddenKV", "Python", status="Open", db_path=app._db_path)
            bk.upsert_task_db(str(pydir), str(t_hsub_dir), "TaskHiddenChild", "Python", status="Open", parent_task_id=int(t_hid_kv["id"]), db_path=app._db_path)
            orig_hid_kv = bk.get_app_kv("project_setup_hidden_items", "[]", db_path=app._db_path)
            bk.set_app_kv("project_setup_hidden_items", json.dumps([{"kind": "task", "db_id": int(t_hid_kv["id"]), "label": "TaskHiddenKV"}]), db_path=app._db_path)
            try:
                open_titles = [str(t.get("title") or "") for t in app._list_active_project_tasks(include_closed=False)]
                assert "TaskAlpha" in open_titles and "TaskBeta" in open_titles and "TaskClosed" not in open_titles, open_titles
                all_titles = [str(t.get("title") or "") for t in app._list_active_project_tasks(include_closed=True)]
                assert "TaskClosed" in all_titles, all_titles
                for h_nm in ("TaskHiddenDB", "TaskHiddenKV", "TaskHiddenChild"):
                    assert h_nm not in all_titles, f"Hidden task {h_nm} leaked into active project tasks: {all_titles}"
                # Active Project panel must remain strictly LLMs-only (never rendering task rows)
                assert all(not k.startswith("task_") for k in app._led_rows.keys()), list(app._led_rows.keys())
            finally:
                bk.set_app_kv("project_setup_hidden_items", orig_hid_kv, db_path=app._db_path)

            import shutil
            fake_cd = Path(wtd) / "fake_cline_data"
            (fake_cd / "db").mkdir(parents=True, exist_ok=True)
            con_s = sqlite3.connect(str(fake_cd / "db" / "sessions.db"))
            try:
                con_s.execute(
                    "CREATE TABLE sessions (session_id TEXT PRIMARY KEY, source TEXT, pid INTEGER, started_at TEXT, "
                    "status TEXT, interactive INTEGER, provider TEXT, model TEXT, cwd TEXT, workspace_root TEXT, "
                    "enable_tools INTEGER, enable_spawn INTEGER, enable_teams INTEGER, is_subagent INTEGER DEFAULT 0, "
                    "transcript_path TEXT, hook_path TEXT, messages_path TEXT, updated_at TEXT)"
                )

                def _seed_s(sid: str, msgs: list[dict], upd: str) -> None:
                    sdir = fake_cd / "sessions" / sid
                    sdir.mkdir(parents=True, exist_ok=True)
                    tp, mp = sdir / f"{sid}.json", sdir / f"{sid}.messages.json"
                    tp.write_text(json.dumps({"session_id": sid, "messages": msgs}), encoding="utf-8")
                    mp.write_text(json.dumps(msgs), encoding="utf-8")
                    con_s.execute(
                        "INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (sid, "tui", 1234, upd, "active", 1, "openai", "demo", str(pydir), str(pydir), 1, 0, 0, 0, str(tp), "", str(mp), upd),
                    )
                    con_s.commit()

                r_a1 = app.activate_task_in_cline(t_alpha, confirm_if_busy=False, data_dir=fake_cd)
                assert r_a1["ok"] and r_a1["session_id"] == "" and "Task: TaskAlpha" in app.ctx_ws_info_var.get()
                _seed_s("sess_alpha_001", [{"role": "user", "content": "A1"}, {"role": "assistant", "content": "A2"}], "2026-12-19T12:00:00")
                app._conv_id = "sess_alpha_001"
                r_b1 = app.activate_task_in_cline(t_beta, confirm_if_busy=False, data_dir=fake_cd)
                assert r_b1["ok"] and (t_a_dir / "cline_session" / "sess_alpha_001.messages.json").is_file()
                _seed_s("sess_beta_002", [{"role": "user", "content": "B1"}, {"role": "assistant", "content": "B2"}, {"role": "user", "content": "B3"}], "2026-12-19T12:05:00")
                app._conv_id = "sess_beta_002"
                shutil.rmtree(fake_cd / "sessions" / "sess_alpha_001")
                con_s.execute("DELETE FROM sessions WHERE session_id='sess_alpha_001'")
                con_s.commit()
            finally:
                con_s.close()
            # Also delete the disk mirror under <task_dir>\cline_session to prove restoration comes directly from SQLite tasks.cline_session_blob!
            if (t_a_dir / "cline_session").is_dir():
                shutil.rmtree(t_a_dir / "cline_session")
            r_a2 = app.activate_task_in_cline(t_alpha, confirm_if_busy=False, data_dir=fake_cd)
            assert r_a2["ok"] and r_a2["session_id"] == "sess_alpha_001" and r_a2["loaded"]["hydrated"] is True, r_a2
            assert r_a2["loaded"].get("source") == "db", f"Expected DB-first session hydration, got {r_a2['loaded']}"
            assert app._conv_id == "sess_alpha_001" and app.cline_embed._conv_id == "sess_alpha_001"
            assert any("A2" in txt for _r, txt in app._chat_turns), app._chat_turns
            assert (fake_cd / "sessions" / "sess_alpha_001" / "sess_alpha_001.messages.json").is_file()
            assert bk.load_task_cline_session_blob_db(task_id=int(t_beta["id"]), db_path=app._db_path) is not None
            assert (t_b_dir / "cline_session" / "sess_beta_002.messages.json").is_file()
            gh_chk = Path(wtd) / "gh_sess_chk"
            sync_s = bk.sync_workspace_to_github_folder(pydir, gh_chk, app_root=IDE_ROOT)
            assert sync_s["ok"] and not (gh_chk / "Tasks" / "TaskAlpha" / "cline_session").exists()
            # Verify Cline UI Right Pane 'Task / Issue' inline editor loads active Task/Issue, edits & persists cleanly
            assert app._open_task_in_right_pane() == "split"
            assert app.split_ws_mode_var.get() == "Task / Issue" and str(app.task_pane) in [str(p) for p in app.console_split.panes()]
            assert app.task_pane.title_var.get() == "TaskAlpha"
            app.task_pane.priority_var.set("High")
            app.task_pane.status_var.set("In Progress")
            app.task_pane.desc_txt.delete("1.0", "end")
            app.task_pane.desc_txt.insert("1.0", "Updated inline from Right Pane")
            app.task_pane.check_txt.delete("1.0", "end")
            app.task_pane.check_txt.insert("1.0", "Run pytest to verify")
            assert app.task_pane.save_current() is True
            saved_tj = json.loads((t_a_dir / "task.json").read_text(encoding="utf-8"))
            assert saved_tj["priority"] == "High" and saved_tj["status"] == "In Progress" and "Updated inline" in saved_tj["description"], saved_tj
            db_t_after = next((t for t in app._list_active_project_tasks(include_closed=True) if t.get("title") == "TaskAlpha"), None)
            assert db_t_after is not None and db_t_after.get("priority") == "High" and db_t_after.get("status") == "In Progress", db_t_after
            assert app.task_pane.toggle_closed() is True and app.task_pane.status_var.get() == "Closed"

            # Verify full Cline session user settings persist & restore across application restarts
            orig_pref_kv = bk.get_app_kv(app._SESSION_PREFS_KV_KEY, "", db_path=app._db_path)
            orig_mode_p = app.mode_var.get()
            orig_think_p = bool(app.show_thinking_var.get())
            try:
                app.set_selected_llm_slots([2])
                app._open_task_in_right_pane()
                if not app._top_panels_hidden:
                    app._toggle_console_top_panels()
                app._set_cline_mode("Act", send_key=False)
                app.show_thinking_var.set(False)
                app._verified_plan_hashes["sess_persist_chk"] = "deadbeef1234567890abcdef"
                saved_snap = app.save_cline_session_prefs()
                assert saved_snap.get("llm_auto") is False and saved_snap.get("llm_selected_slots") == [2], saved_snap
                assert saved_snap.get("cline_mode") == "Act" and saved_snap.get("show_thinking") is False, saved_snap
                assert saved_snap.get("right_pane_layout") == "split" and saved_snap.get("right_pane_mode") == "Task / Issue", saved_snap
                assert saved_snap.get("top_panel_collapsed") is True, saved_snap
                assert app._norm_path(str(pydir)) in (saved_snap.get("active_task_by_project") or {}), saved_snap

                # Simulate fresh startup state reset
                app.set_selected_llm_slots(None)
                app._active_task_record = None
                app.set_console_split_mode("cline_only", launch_workspace=False)
                if app._top_panels_hidden:
                    app._toggle_console_top_panels()
                app._set_cline_mode("Plan", send_key=False)
                app.show_thinking_var.set(True)
                app._verified_plan_hashes.clear()
                # Restore the exact snapshot written by save_cline_session_prefs() before the simulated reset
                bk.set_app_kv(app._SESSION_PREFS_KV_KEY, json.dumps(saved_snap), db_path=app._db_path)
                app.restore_cline_session_prefs(restore_layout=True, data_dir=fake_cd)
                assert app._llm_auto_var.get() is False and app.get_selected_llm_slots() == [2], (app._llm_auto_var.get(), app.get_selected_llm_slots())
                assert app._active_task_record is not None and app._active_task_record.get("title") == "TaskAlpha", app._active_task_record
                assert app._console_split_mode == "split" and app.split_ws_mode_var.get() == "Task / Issue"
                assert app._top_panels_hidden is True
                assert app.show_thinking_var.get() is False
                assert app._verified_plan_hashes.get("sess_persist_chk") == "deadbeef1234567890abcdef"
            finally:
                if app._top_panels_hidden:
                    app._toggle_console_top_panels()
                app.set_console_split_mode("cline_only", launch_workspace=False)
                app.set_selected_llm_slots(None)
                app._set_cline_mode(orig_mode_p, send_key=False)
                app.show_thinking_var.set(orig_think_p)
                bk.set_app_kv(app._SESSION_PREFS_KV_KEY, orig_pref_kv, db_path=app._db_path)

            app.set_console_split_mode("cline_only", launch_workspace=False)
            app._active_task_record = None

            # WordPress & Websites project: shows Project Name [WordPress & Websites] | Folder [Browse] | Hostname (IP) | URL [Browse] (NO LLM!)
            app._project_name = "WebProj"
            app.platform_var.set("WordPress & Websites")
            app.topic_dir_var.set(str(wpdir))
            app._refresh_ctx_header_summary()
            wp_hdr = app.ctx_ws_info_var.get()
            assert "WebProj [WordPress & Websites]" in wp_hdr and str(wpdir) in wp_hdr and "192.168.0.50:443" in wp_hdr and "https://site.local" in wp_hdr and "LLM" not in wp_hdr, wp_hdr
            assert "192.168.0.50:443" in app.ctx_host_info_var.get() and app.ctx_url_var.get() == "https://site.local"
            assert bool(app.ctx_url_lbl.winfo_manager()) and bool(app._project_url_browse_btn.winfo_manager())
            wp_slaves = list(app.ctx_info_bar.pack_slaves())
            assert wp_slaves.index(app.ctx_host_info_lbl) < wp_slaves.index(app.ctx_url_lbl) < wp_slaves.index(app._project_url_browse_btn)
            opened_urls: list[str] = []
            orig_wb_open = hub.webbrowser.open
            hub.webbrowser.open = lambda u, *_a, **_kw: (opened_urls.append(str(u)), True)[1]
            try:
                assert app._browse_project_website_url() is True and opened_urls == ["https://site.local"], opened_urls
            finally:
                hub.webbrowser.open = orig_wb_open
            ws_sum = app._format_active_workspace_summary()
            assert "192.168.0.50:443" in ws_sum and "WordPress" in ws_sum and "https://site.local" in ws_sum, ws_sum
            fake_sk = "sk-live-" + "secret9999999999999"
            fake_gem = "AIza" + "SySecret123456789012345678901234"
            log_p = app.cline_embed.trigger_capture_session(
                reason="enter", fallback_text="Cline output test token=" + fake_sk,
            )
            # Complete Cline <-> LLM exchange & HTTP 400 error payload logging (secret-redacted) mirrored to BOTH Logs folders!
            app.cline_embed.record_llm_exchange({
                "ts": "2026-12-13T17:00:00", "slot": 3, "name": "Cloud Gemini", "model": "gemini-2.5",
                "provider": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "reason": "context-escalated task", "status": 400, "ok": False, "elapsed_ms": 420,
                "error_body": "Invalid JSON field stream_options (key=" + fake_gem + ")",
                "request": {"message_count": 4, "roles": {"user": 2, "assistant": 2}, "tool_count": 1, "est_tokens": 34000, "top_keys": ["messages", "model"], "non_message_params": {"model": "gemini-2.5"}, "tool_names": ["run_commands"]},
            })
            assert log_p is not None and log_p.is_file() and log_p.parent.name == "Logs"
            assert log_p.name.startswith("cline_") and log_p.suffix == ".log"
            mirror_p = root_logs_tmp / log_p.name
            assert mirror_p.is_file(), f"Missing root Logs mirror: {mirror_p}"
            ltxt = log_p.read_text(encoding="utf-8")
            mtxt = mirror_p.read_text(encoding="utf-8")
            assert ltxt == mtxt and "Cline Screen Capture Log" in ltxt and fake_sk not in ltxt
            assert "Cline <-> LLM Exchange & Debug Log" in ltxt and "HTTP 400" in ltxt and "ERROR BODY:" in ltxt
            assert "REQUEST PAYLOAD DIAGNOSTIC" in ltxt and fake_gem not in ltxt
        finally:
            app._active_task_record = None
            app.cline_embed._root_logs_dir_provider = orig_rlp
            app._project_name = orig_pn_t11
            app.platform_var.set(orig_pf_t11)
            app.topic_dir_var.set(orig_td)
            bk.delete_project_db(int(wpr["id"]), db_path=app._db_path)
            bk.delete_project_db(int(ppr["id"]), db_path=app._db_path)
        assert ws_rec["id"]
        # Regression: hub_portable_llm._win32_find_pids_by_exe and hub_embedded_cline._find_descendant_pids
        # must isolate kernel32 ctypes handles so Process32FirstW argtypes never collide across modules.
        if sys.platform == "win32":
            import llm as _pllm_iso
            assert isinstance(_pllm_iso._win32_find_pids_by_exe(Path(sys.executable)), list)
            assert isinstance(hub.ecl._find_descendant_pids(os.getpid()), list)
        # Live real Windows conhost.exe screen-buffer capture via pythonw.exe (GetConsoleWindow()==0) + Ctrl+C/V hook API
        assert hub.ecl.CONHOST_CMD_COPY == 0xFFF2 and hub.ecl.CONHOST_CMD_PASTE == 0xFFF1
        assert callable(app.cline_embed.copy_selection) and callable(app.cline_embed.paste_clipboard)
        pyw = Path(hp.find_portable_python(IDE_ROOT)).with_name("pythonw.exe")
        if pyw.is_file():
            cap_out = Path(wtd) / "real_cap.txt"
            cap_scr = Path(wtd) / "real_cap.py"
            cap_scr.write_text(
                f"import subprocess, sys, time\nfrom pathlib import Path\n"
                f"sys.path.insert(0, r'{BIN_DIR}')\nimport cline as ecl\n"
                f"si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW; si.wShowWindow = 0\n"
                f"p = subprocess.Popen([r'C:\\Windows\\System32\\conhost.exe', r'{hp.find_portable_python(IDE_ROOT)}', '-c', "
                f"'import time; print(\"LIVE_CLINE_CAPTURE_MARKER_777\"); time.sleep(5)'], startupinfo=si, creationflags=0x10)\n"
                f"time.sleep(1.2)\ntxt = ecl.capture_console_screen_text(p.pid)\np.terminate()\n"
                f"Path(r'{cap_out}').write_text(txt, encoding='utf-8')\n",
                encoding="utf-8",
            )
            subprocess.run([str(pyw), str(cap_scr)], timeout=12, creationflags=_NO_WIN)
            assert cap_out.is_file() and "LIVE_CLINE_CAPTURE_MARKER_777" in cap_out.read_text(encoding="utf-8"), "Real conhost.exe screen capture failed!"
    # Verify optional side-by-side Cline | Workspace split pane, slider, arrows & minimum autoscale partial-clipping
    g_auto = hub.ecl.compute_overlay_geometry(520, 400, 420)
    assert g_auto["visible"] and g_auto["win_w"] == 520 and not g_auto["clipped"], g_auto
    g_clip = hub.ecl.compute_overlay_geometry(240, 400, 420)
    assert g_clip["visible"] and g_clip["win_w"] == 420 and g_clip["clipped"] and g_clip["clip_w"] == 240, g_clip
    g_hide = hub.ecl.compute_overlay_geometry(4, 400, 420)
    assert not g_hide["visible"], g_hide
    # Verify unified right-side split controls (zero clumsy left arrows, Cline Only option, live Folder & CLI panes)
    assert not hasattr(app, "split_left_arrow_btn"), "Clumsy left-side split arrow should be removed"
    assert app._console_split_mode == "cline_only" and len(app.console_split.panes()) == 1
    assert app.split_ws_mode_var.get() == "Cline Only"
    assert not hasattr(app, "split_cline_lbl"), "'Cline' label left of 'Clear Cline' should be removed"
    assert hasattr(app, "split_task_lbl") and "Task:" in app.split_task_var.get()
    assert "9" in str(app.clear_history_btn.cget("font")) and "9" in str(app.split_task_lbl.cget("font"))
    _orig_task_rec = getattr(app, "_active_task_record", None)
    try:
        app._active_task_record = {"title": "Deploy Nginx SSL", "item_type": "Task"}
        app._refresh_split_bar_state()
        assert "Deploy Nginx SSL" in app.split_task_var.get(), app.split_task_var.get()
    finally:
        app._active_task_record = _orig_task_rec
        app._refresh_split_bar_state()
    assert app.cline_embed._min_autoscale_width >= 420 and app.workspace_embed._min_autoscale_width >= 380
    avail_py = app._get_available_right_pane_modes()
    assert avail_py[0] == "Cline Only" and "Task / Issue" in avail_py and "Project Folder" in avail_py and "PowerShell" in avail_py, avail_py
    assert "XAMPP Shell" not in avail_py, f"XAMPP Shell must not appear on non-WordPress project: {avail_py}"
    app.split_ws_mode_var.set("Project Folder")
    app._on_workspace_mode_changed()
    assert app._console_split_mode == "split" and len(app.console_split.panes()) == 2
    assert len(app.folder_pane.tree.get_children()) > 0, "Project Folder pane must populate live files/folders"
    app._on_split_toggle_expand()
    assert app._console_split_mode == "workspace_only" and len(app.console_split.panes()) == 1
    app._on_split_toggle_expand()
    assert app._console_split_mode == "split" and len(app.console_split.panes()) == 2
    app.split_ws_mode_var.set("Cline Only")
    app._on_workspace_mode_changed()
    assert app._console_split_mode == "cline_only" and len(app.console_split.panes()) == 1
    # Thinking status/timer larger 10pt font & high-contrast darker navy/royal-blue palette
    assert "10" in str(app.thinking_progress_lbl.cget("font"))
    # LocalLLM Starting banner uses exact same font & colors as Warming context, and stays Amber 'Starting...' until Active (Green) — never flashing Red 'Offline'
    app._update_thinking_progress({"phase": "local_llm_starting", "message": "LocalLLM Starting..."})
    assert app.thinking_progress_var.get() == "LocalLLM Starting..."
    start_bg, start_fg = str(app.thinking_progress_lbl.cget("bg")), str(app.thinking_progress_lbl.cget("fg"))
    app._update_thinking_progress({"phase": "warming", "pct": 35, "est_rem_s": 9})
    assert "Warming context... 35%" in app.thinking_progress_var.get()
    assert str(app.thinking_progress_lbl.cget("bg")) == start_bg == "#e0f2fe"
    assert str(app.thinking_progress_lbl.cget("fg")) == start_fg == "#075985"
    # Verify portable_llm_startup ('started') keeps Amber 'Starting...' (never Red Offline) until green probe resolves directly to Active (Green)
    _loc_s = next((int(s["slot"]) for s in (app._llm_slots or []) if app._is_local_llm_slot(int(s["slot"]))), None)
    if _loc_s is not None:
        _orig_busy = app._local_llm_toggle_busy
        _orig_st_s = dict(app._llm_slot_states)
        try:
            stale_startup_gen = app._llm_probe_gen
            app._local_llm_toggle_busy = "starting"
            app._q.put(("portable_llm_startup", (_loc_s, "started", "Started on :11438")))
            app._poll_queue()
            assert app._local_llm_toggle_busy == "verifying", app._local_llm_toggle_busy
            assert app._llm_probe_gen > stale_startup_gen, "portable_llm_startup must bump _llm_probe_gen to discard stale pre-launch Offline probes!"
            assert app._llm_slot_states[_loc_s][0] == "amber", app._llm_slot_states[_loc_s]
            assert app._llm_slot_health_mode(_loc_s) == "loading", "Must report 'loading' (NEVER 'server_offline') during verification!"
            assert app.thinking_progress_var.get() == "LocalLLM Starting..."
            # Stale t=0 probe returning 'Offline... unreachable' MUST be discarded — never flashing Offline before Active!
            app._q.put(("llm_slots_probe", (stale_startup_gen, {_loc_s: ("red", "Offline: LocalLLM (127.0.0.1:11438) unreachable")})))
            app._poll_queue()
            assert app._local_llm_toggle_busy == "verifying", "Stale pre-launch probe must NOT clear verifying state!"
            assert app._llm_slot_states[_loc_s] == ("amber", "Starting LocalLLM..."), app._llm_slot_states[_loc_s]
            assert app.thinking_progress_var.get() == "LocalLLM Starting..."
            sw_loc = app._console_llm_toggle_switches.get(_loc_s)
            if sw_loc is not None and sw_loc.caption_lbl is not None:
                assert sw_loc.caption_lbl.cget("text") == "Starting...", sw_loc.caption_lbl.cget("text")
            # Green probe resolves directly from Starting (Amber) -> Active (Green) and clears LocalLLM Starting banner
            app._q.put(("llm_slots_probe", (app._llm_probe_gen, {_loc_s: ("green", "Online & ready")})))
            app._poll_queue()
            assert app._local_llm_toggle_busy == "" and app._llm_slot_states[_loc_s][0] == "green"
            assert app.thinking_progress_var.get() == ""
            if sw_loc is not None and sw_loc.caption_lbl is not None:
                assert sw_loc.caption_lbl.cget("text") == "Active", sw_loc.caption_lbl.cget("text")
            # Genuine startup error transitions cleanly to Offline (Red) and clears banner
            app._local_llm_toggle_busy = "starting"
            app._update_thinking_progress({"phase": "local_llm_starting", "message": "LocalLLM Starting..."})
            app._q.put(("portable_llm_startup", (_loc_s, "error", "VRAM allocation failed")))
            app._poll_queue()
            assert app._local_llm_toggle_busy == "" and app._llm_slot_states[_loc_s][0] == "red"
            assert app.thinking_progress_var.get() == ""
        finally:
            app._local_llm_toggle_busy = _orig_busy
            app._llm_slot_states = _orig_st_s
            app._style_llm_toggle(_loc_s)
    app._update_thinking_progress({"phase": "warm_ready"})
    assert "Context ready" in app.thinking_progress_var.get()
    # Verify non-LocalLLM local servers (LM Studio :1234, Strata, Ollama) are NEVER mislabeled as 'LocalLLM' in status messages!
    import llm as _pllm_nm
    assert not _pllm_nm.is_portable_llm_slot({"slot": 1, "name": "Local LLM (:1234)", "base_url": "http://127.0.0.1:1234/v1"})
    assert not _pllm_nm.is_portable_llm_slot({"slot": 1, "name": "LM Studio", "base_url": "http://127.0.0.1:1234/v1"})
    assert not _pllm_nm.is_portable_llm_slot({"slot": 1, "name": "Strata", "base_url": "http://127.0.0.1:8080/v1"})
    assert _pllm_nm.is_portable_llm_slot({"slot": 1, "name": "LocalLLM (llama-server :11438)", "base_url": "http://127.0.0.1:11438/v1"})
    _orig_nm_slots = [dict(s) for s in app._llm_slots]
    _orig_nm_states = dict(app._llm_slot_states)
    try:
        app._llm_slots = [{"slot": 1, "name": "LM Studio", "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:1234/v1", "model": "qwen/qwen3.8-27b", "enabled": 1}]
        app._llm_slot_states = {1: ("red", "Connection refused")}
        app._update_thinking_progress({"phase": "warm_ready", "slot": 1})
        assert app.thinking_progress_var.get() == "Context ready (LM Studio)", app.thinking_progress_var.get()
        app._update_thinking_progress({"phase": "done"})
        ok_lm, _b_lm, hint_lm1 = app._evaluate_llm_readiness(slot_num=1)
        ok_all, _b_all, hint_lma = app._evaluate_llm_readiness(slot_num=None)
        assert (not ok_lm) and "LM Studio" in hint_lm1 and "LocalLLM" not in hint_lm1, hint_lm1
        assert (not ok_all) and "LM Studio" in hint_lma and "LocalLLM" not in hint_lma, hint_lma
        import llm as _ar_nm
        _lad, _rsn, _et, _sn = _ar_nm.build_failover_ladder({"messages": [{"role": "user", "content": "hi"}]}, app._llm_slots, app._llm_slot_states)
        assert (not _lad) and "LM Studio" in _rsn and "LocalLLM" not in _rsn, _rsn

        # Verify Regression #2: loading model stays Amber 'Loading...' (NEVER 'Offline' or 'unreachable')!
        app._llm_slot_states = {1: ("amber", "Loading model...")}
        assert app._llm_slot_health_mode(1) == "loading"
        d_ld = app._compute_llm_slot_display(app._llm_slots[0], selected_nums={1}, is_manual=False, in_use_slot=None)
        assert d_ld["col"] == "amber" and d_ld["hmode"] == "loading" and "Loading model" in d_ld["row_txt"] and "OFFLINE" not in d_ld["tip_txt"], d_ld
        class _LoadMockH(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                b = json.dumps({"error": {"message": "Loading model"}}).encode()
                self.send_response(503); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        ld_srv = ThreadingHTTPServer(("127.0.0.1", 0), _LoadMockH)
        threading.Thread(target=ld_srv.serve_forever, daemon=True).start()
        try:
            ld_slot = {"slot": 98, "name": "LM Studio", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{ld_srv.server_address[1]}/v1", "model": "qwen-loading", "enabled": 1}
            c_ldm, m_ldm = bk.probe_llm_slot(ld_slot, False)
            assert c_ldm == "amber" and "loading" in m_ldm.lower() and "offline" not in m_ldm.lower() and "unreachable" not in m_ldm.lower(), (c_ldm, m_ldm)
        finally:
            ld_srv.shutdown(); ld_srv.server_close()

        # Verify Regression #3: _probe_gemini_live passes stdin=DEVNULL (no WinError 6) & falls back cleanly on OSError!
        _orig_run_g, _orig_curl_g = bk.subprocess.run, bk._curl_json_request
        _seen_stdin = []
        try:
            def _fake_run_oserr(*a, **kw):
                _seen_stdin.append(kw.get("stdin"))
                raise OSError(6, "The handle is invalid")
            bk.subprocess.run = _fake_run_oserr
            bk._curl_json_request = lambda u, **kw: (200, '{"name":"models/gemini-2.5-flash"}')
            ok_g_fb, msg_g_fb = bk._probe_gemini_live("gemini-2.5-flash", "AIzaFakeTestKey12345")
            assert ok_g_fb is True and "online" in msg_g_fb.lower(), (ok_g_fb, msg_g_fb)
            if _seen_stdin:
                assert _seen_stdin[0] == bk.subprocess.DEVNULL, f"_probe_gemini_live must pass stdin=DEVNULL, got {_seen_stdin}"
        finally:
            bk.subprocess.run, bk._curl_json_request = _orig_run_g, _orig_curl_g

        # Verify Error #1: LAN LLM Server NEVER receives /chat/completions for non-running model & asks user to switch to running model(s)!
        lan_posts = [0]
        class _LanMockH(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                if self.path.startswith("/api/ps"):
                    b = json.dumps({"models": [{"name": "lan-running-a"}, {"name": "lan-running-b"}]}).encode()
                elif self.path.startswith("/api/tags"):
                    b = json.dumps({"models": [{"name": "lan-running-a"}, {"name": "lan-running-b"}, {"name": "lan-unloaded-x"}]}).encode()
                else:
                    b = json.dumps({"data": [{"id": "lan-running-a"}, {"id": "lan-running-b"}, {"id": "lan-unloaded-x"}]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def do_POST(self):
                lan_posts[0] += 1
                self.send_response(500); self.end_headers()
        lan_srv = ThreadingHTTPServer(("127.0.0.1", 0), _LanMockH)
        threading.Thread(target=lan_srv.serve_forever, daemon=True).start()
        try:
            lan_slot = {"slot": 2, "name": "LAN Ollama", "tier": "LAN", "provider": "ollama", "base_url": f"http://127.0.0.1:{lan_srv.server_address[1]}/v1", "model": "lan-unloaded-x", "enabled": 1}
            _orig_is_chg = bk.is_slot_model_changeable
            try:
                bk.is_slot_model_changeable = lambda sl: (False, "LAN locked") if str((sl or {}).get("tier") or "").lower() == "lan" else _orig_is_chg(sl)
                rm_lan = bk.get_running_models_on_server(lan_slot)
                assert rm_lan["running"] == ["lan-running-a", "lan-running-b"], rm_lan
                c_lan, m_lan = bk.probe_llm_slot(lan_slot, False)
                assert c_lan == "amber" and "lan running:" in m_lan.lower() and lan_posts[0] == 0, (c_lan, m_lan, lan_posts)
                app._llm_slots = [app._llm_slots[0], dict(lan_slot)]
                app._offered_lan_model_switches = set()
                app._apply_console_llm_change(2, "LAN Ollama", "LAN", "ollama", lan_slot["base_url"], "lan-unloaded-y", allowed_lan_running=["lan-running-a", "lan-running-b"])
                assert next(x for x in app._llm_slots if int(x["slot"]) == 2)["model"] == "lan-unloaded-x"
                picked_lan = app._maybe_offer_lan_running_model_switch(
                    2, ["lan-running-a", "lan-running-b"], chooser_fn=lambda _n, _s, _c, run: run[1],
                )
                assert picked_lan == "lan-running-b"
                assert next(x for x in app._llm_slots if int(x["slot"]) == 2)["model"] == "lan-running-b"
            finally:
                bk.is_slot_model_changeable = _orig_is_chg
        finally:
            lan_srv.shutdown(); lan_srv.server_close()

        # Verify LLM * server statuses are logged into Logs\cline_*.log (deduplicated + in capture header)
        with tempfile.TemporaryDirectory(prefix="t11_llm_log_") as llog_td:
            llog_dir = Path(llog_td) / "Logs"
            _orig_ld_app = app._log_dir
            _orig_sig_app = getattr(app, "_last_logged_llm_status_sig", None)
            try:
                app._log_dir = llog_dir
                app._last_logged_llm_status_sig = None
                app._llm_slot_states = {1: ("amber", "Loading model...")}
                det1 = app._log_llm_statuses("test_probe")
                assert det1 is not None and det1["slots"][0]["health"] == "loading", det1
                # Identical consecutive status must be deduplicated (zero steady-state poll spam)
                assert app._log_llm_statuses("test_probe_dup") is None
                # Status transition logs cleanly with 'changed' list
                prev_m = dict(app._llm_slot_states)
                app._llm_slot_states = {1: ("green", "Ready (openai/qwen)")}
                det2 = app._log_llm_statuses("test_probe_ready", prev_states=prev_m)
                assert det2 is not None and det2.get("changed"), det2
                lp_u = bk.hlog.events_log_path(llog_dir)
                assert lp_u.name.startswith("cline_") and not list(llog_dir.glob("*.jsonl"))
                raw_u = lp_u.read_text(encoding="utf-8")
                assert '"action": "llm_status"' in raw_u and "Loading model..." in raw_u and "Ready (openai/qwen)" in raw_u
                hdr_ctx = app._get_cline_capture_context()
                assert "LLM 1" in hdr_ctx.get("llm_statuses", "") and "GREEN/online" in hdr_ctx.get("llm_statuses", ""), hdr_ctx
            finally:
                app._log_dir = _orig_ld_app
                app._last_logged_llm_status_sig = _orig_sig_app

        # Verify unchecked LLMs at startup show 'Checking, please wait...' (NEVER 'Offline') before first probe completes
        _orig_sh_chk = app._start_hidden
        try:
            app._start_hidden = False
            app._llm_slot_states = {}
            assert app._llm_slot_health_mode(1) == "checking", app._llm_slot_health_mode(1)
            d_chk = app._compute_llm_slot_display(app._llm_slots[0], selected_nums={1}, is_manual=False, in_use_slot=None)
            assert d_chk["hmode"] == "checking" and d_chk["col"] == "gray", d_chk
            assert "Checking, please wait..." in d_chk["row_txt"] and "Offline" not in d_chk["row_txt"], d_chk
            _can_s_chk, _bdg_chk, _hint_chk = app._evaluate_llm_readiness(slot_num=None)
            assert (not _can_s_chk) and _bdg_chk == "Checking..." and "Checking, please wait..." in _hint_chk, (_can_s_chk, _bdg_chk, _hint_chk)
            assert "Checking, please wait..." in app._format_active_llm_summary()
            assert "Checking, please wait..." in app._format_llm_statuses_summary()
            con_sw1 = app._console_llm_toggle_switches.get(1)
            if con_sw1 is not None:
                app._style_llm_toggle_widget(con_sw1, 1, True, offline=True, health_mode="checking")
                assert getattr(con_sw1, "_text", "") == "Checking..." and getattr(con_sw1, "_text", "") != "Offline"
            # Verify Cline UI Send button & footer hint caption font sizes are enlarged & DPI-scaled
            _sf = app.cline_send_btn.cget("font")
            _sf_sz = int(_sf[1]) if isinstance(_sf, (tuple, list)) else int(getattr(_sf, "cget", lambda _k: 0)("size"))
            assert _sf_sz >= max(15, app._px(16)), f"Expected larger Cline Send font, got {_sf!r}"
            _hf = app.cline_footer_hint_lbl.cget("font")
            _hf_sz = int(_hf[1]) if isinstance(_hf, (tuple, list)) else int(getattr(_hf, "cget", lambda _k: 0)("size"))
            assert _hf_sz >= max(14, app._px(14)), f"Expected larger Cline footer hint font, got {_hf!r}"
            _chf = app.chat_ui_panel.hint_lbl.cget("font")
            _chf_sz = int(_chf[1]) if isinstance(_chf, (tuple, list)) else int(getattr(_chf, "cget", lambda _k: 0)("size"))
            assert _chf_sz >= app.chat_ui_panel._fs(14), f"Expected larger Chat UI footer hint font, got {_chf!r}"

            # Verify LLM * Setup form: LocalLLM-only Folder/Browse row & 4 structured LLM Server dropdown modes (i-iv)
            app._change_console_llm_slot(1)
            dlg_s1 = app._console_active_inline
            assert dlg_s1 is not None
            srv_opts = list(dlg_s1._srv_cb.cget("values") or ())
            for req_opt in hub.LLM_SRV_SPECIAL_OPTS:
                assert req_opt in srv_opts, f"Missing required LLM Server option {req_opt!r} in {srv_opts!r}"
            # (i) Deploy LocalLLM -> shows LocalLLM Folder + Browse + Deploy + Model Picker
            dlg_s1._srv_choice_v.set(hub.LLM_SRV_OPT_DEPLOY_LOCAL)
            dlg_s1._srv_pick_fn()
            assert bool(dlg_s1._local_dir_lbl.winfo_manager()) and bool(dlg_s1._browse_local_btn.winfo_manager())
            assert bool(dlg_s1._deploy_local_btn.winfo_manager()) and bool(dlg_s1._local_model_picker.winfo_manager())
            assert not bool(dlg_s1._cloud_sub_cb.winfo_manager()) and not bool(dlg_s1._manual_name_ent.winfo_manager())
            # Browsing a custom LocalLLM folder updates the displayed path & discovers existing llama-server + GGUF
            import llm as _pllm_f
            with tempfile.TemporaryDirectory(prefix="t11_localllm_dir_") as _lfd:
                _fake_ll = Path(_lfd) / "MyLocalLLM"
                (_fake_ll / "llama").mkdir(parents=True, exist_ok=True)
                (_fake_ll / "models").mkdir(parents=True, exist_ok=True)
                (_fake_ll / "llama" / "llama-server.exe").write_bytes(b"MZ")
                (_fake_ll / "models" / "demo-q4.gguf").write_bytes(b"GGUF" + b"\x00" * 64)
                _orig_pdir = app.port_dir_v.get()
                with tempfile.TemporaryDirectory(prefix="t11_proot_") as _prd:
                    try:
                        app.port_dir_v.set(_prd)
                        app._close_console_inline_panel()
                        app._change_console_llm_slot(1)
                        dlg_s1 = app._console_active_inline
                        res_bf = dlg_s1._apply_local_llm_folder_fn(_fake_ll)
                        assert res_bf.get("ok") and str(_fake_ll.resolve()) == str(Path(dlg_s1._local_llm_dir_v.get()).resolve()), res_bf
                        assert dlg_s1._mdl_v.get() == "demo-q4", dlg_s1._mdl_v.get()
                    finally:
                        app.port_dir_v.set(_orig_pdir)
            # (ii) Manual Local / LAN LLM Server -> hides LocalLLM Folder & Major Provider, shows Server Name, auto-detects LAN URL
            dlg_s1._srv_choice_v.set(hub.LLM_SRV_OPT_MANUAL_LOCAL_LAN)
            dlg_s1._srv_pick_fn()
            assert not bool(dlg_s1._local_dir_lbl.winfo_manager()), "LocalLLM Folder must be hidden for non-LocalLLM!"
            assert not bool(dlg_s1._cloud_sub_cb.winfo_manager()) and bool(dlg_s1._manual_name_ent.winfo_manager())
            assert dlg_s1._tier_v.get() == "Local"
            dlg_s1._url_v.set("http://192.168.1.50:1234/v1")
            assert dlg_s1._tier_v.get() == "LAN", f"Expected auto-LAN tier, got {dlg_s1._tier_v.get()!r}"
            # (iii) Internet Hosted LLM Provider (Major Providers) -> shows curated Major Provider sub-list, hides LocalLLM Folder
            dlg_s1._srv_choice_v.set(hub.LLM_SRV_OPT_MAJOR_CLOUD)
            dlg_s1._srv_pick_fn()
            assert not bool(dlg_s1._local_dir_lbl.winfo_manager()) and bool(dlg_s1._cloud_sub_cb.winfo_manager())
            maj_list = list(dlg_s1._cloud_sub_cb.cget("values") or ())
            assert 5 <= len(maj_list) <= 10 and "OpenAI" in maj_list and "Anthropic (Claude)" in maj_list and "Google Gemini" in maj_list, maj_list
            dlg_s1._cloud_sub_v.set("Anthropic (Claude)")
            dlg_s1._cloud_pick_fn()
            assert dlg_s1._tier_v.get() == "Cloud" and dlg_s1._prov_v.get() == "anthropic" and "anthropic.com" in dlg_s1._url_v.get()
            assert "Credentials" in str(dlg_s1._api_key_lbl.cget("text"))
            # (iv) Manual Internet Hosted LLM Provider (Custom) -> shows Server Name + Credentials label, hides LocalLLM Folder & Major sub-list
            dlg_s1._srv_choice_v.set(hub.LLM_SRV_OPT_MANUAL_CLOUD)
            dlg_s1._srv_pick_fn()
            assert not bool(dlg_s1._local_dir_lbl.winfo_manager()) and not bool(dlg_s1._cloud_sub_cb.winfo_manager())
            assert bool(dlg_s1._manual_name_ent.winfo_manager()) and dlg_s1._tier_v.get() == "Cloud"
            assert "Credentials" in str(dlg_s1._api_key_lbl.cget("text"))
            app._close_console_inline_panel()

            # Verify Windows .lnk shortcut launch resolves working folder to shortcut's directory while keeping exe APP_ROOT
            import storage as _hp_sc
            with tempfile.TemporaryDirectory(prefix="t11_shortcut_wd_") as _sc_td:
                _sc_sub = Path(_sc_td) / "ClientProject"
                _sc_sub.mkdir()
                _lnk_fake = _sc_sub / "AI_Primer_Agent.lnk"
                assert _hp_sc.resolve_shortcut_dir_from_startup(_hp_sc.STARTF_TITLEISLINKNAME | 0x1, str(_lnk_fake)) == _sc_sub.resolve()
                assert _hp_sc.resolve_shortcut_dir_from_startup(0x1, str(_lnk_fake)) is None
                assert _hp_sc.resolve_shortcut_dir_from_startup(_hp_sc.STARTF_TITLEISLINKNAME, str(_sc_sub / "app.exe")) is None
                _orig_env_sc = os.environ.get("AI_PRIMER_SHORTCUT_DIR")
                try:
                    os.environ["AI_PRIMER_SHORTCUT_DIR"] = str(_sc_sub)
                    assert _hp_sc.get_launch_shortcut_dir(refresh=True) == _sc_sub.resolve()
                finally:
                    if _orig_env_sc is None:
                        os.environ.pop("AI_PRIMER_SHORTCUT_DIR", None)
                    else:
                        os.environ["AI_PRIMER_SHORTCUT_DIR"] = _orig_env_sc
                # Verify open_project_dir(..., exact_dir=True) keeps shortcut folder even if parent has Project.md
                _sc_parent = Path(_sc_td) / "ParentWithProj"
                _sc_child = _sc_parent / "ShortcutSubfolder"
                _sc_child.mkdir(parents=True)
                (_sc_parent / "Project.md").write_text("# Parent\n", encoding="utf-8")
                _orig_pdir_sc, _orig_pnm_sc = app.topic_dir_var.get(), app._project_name
                app._start_hidden = _orig_sh_chk
                try:
                    app.open_project_dir(str(_sc_child), prompt_init=False, exact_dir=True)
                    assert Path(app.topic_dir_var.get()).resolve() == _sc_child.resolve(), app.topic_dir_var.get()
                    assert app.port_dir_v.get() == str(hub.IDE_ROOT), "Portable Software/Data root must stay at exe folder!"
                finally:
                    app.topic_dir_var.set(_orig_pdir_sc)
                    app._project_name = _orig_pnm_sc
                # Verify ensure_app_launch_shortcut() creates a copyable 'AI_Primer_Agent.lnk' alongside AI_Primer_Agent.exe
                _sc_app_dir = Path(_sc_td) / "FakeInstall"
                _sc_app_dir.mkdir()
                (_sc_app_dir / "AI_Primer_Agent.exe").write_bytes(b"MZ")
                _created_lnk = _hp_sc.ensure_app_launch_shortcut(_sc_app_dir)
                assert _created_lnk is not None and _created_lnk.is_file() and _created_lnk.name == "AI_Primer_Agent.lnk", _created_lnk
                # Verify two-root resolution: WORK_ROOT owns Data\hub.db & Cline data while Software/LocalLLM fall back to EXE_ROOT,
                # and LocalLLM*.lnk resolves cleanly without requiring an NTFS Junction
                _lnk_tgt_llm = Path(_sc_td) / "SharedLocalLLM"
                (_lnk_tgt_llm / "llama").mkdir(parents=True)
                (_lnk_tgt_llm / "llama" / "llama-server.exe").write_bytes(b"MZ")
                _lnk_proj = Path(_sc_td) / "ProjWithLnk"
                _lnk_proj.mkdir()
                _ps_mk_lnk = (
                    "$w=New-Object -ComObject WScript.Shell;"
                    f"$s=$w.CreateShortcut('{_lnk_proj / 'LocalLLM - Shortcut.lnk'}');"
                    f"$s.TargetPath='{_lnk_tgt_llm}';$s.Save()"
                )
                subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", _ps_mk_lnk],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=15, check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                assert _pllm_f.portable_llm_dir(_lnk_proj).resolve() == _lnk_tgt_llm.resolve(), _pllm_f.portable_llm_dir(_lnk_proj)
                _wp_existing = Path(_sc_td) / "ExistingProj"
                (_wp_existing / "Software" / "Cline" / "data").mkdir(parents=True)
                (_wp_existing / "Data").mkdir(parents=True)
                _orig_env_sc2 = os.environ.get("AI_PRIMER_SHORTCUT_DIR")
                try:
                    os.environ["AI_PRIMER_SHORTCUT_DIR"] = str(_wp_existing)
                    assert _hp_sc.get_app_root().resolve() == _wp_existing.resolve()
                    assert _hp_sc.get_install_root().resolve() == hub.IDE_ROOT.resolve()
                    assert _hp_sc.get_portable_cline_data_dir().resolve() == (_wp_existing / "Software" / "Cline" / "data").resolve()
                    assert _hp_sc.resolve_software_path(Path("Thonny") / "python.exe").is_file()
                    assert _pllm_f.portable_llm_dir(_wp_existing).resolve() == _pllm_f.portable_llm_dir(hub.IDE_ROOT).resolve()
                    # Brand-new project folder (no Software\Cline\data yet) uses Data\cline_data & seeds LLMs from install root
                    _wp_brandnew = Path(_sc_td) / "BrandNewProj"
                    _wp_brandnew.mkdir()
                    os.environ["AI_PRIMER_SHORTCUT_DIR"] = str(_wp_brandnew)
                    assert _hp_sc.get_portable_cline_data_dir().resolve() == (_wp_brandnew / "Data" / "cline_data").resolve()
                    import ui_views as _hsu_sc
                    assert _hsu_sc.needs_first_run_setup(_wp_brandnew) is False
                    assert (_wp_brandnew / "Data" / "hub.db").is_file()
                finally:
                    if _orig_env_sc2 is None:
                        os.environ.pop("AI_PRIMER_SHORTCUT_DIR", None)
                    else:
                        os.environ["AI_PRIMER_SHORTCUT_DIR"] = _orig_env_sc2

            # Verify automatic 'Issue' creation (Task template) on errors / failed tasks, logging, and SysAdmin cross-project aggregation
            with tempfile.TemporaryDirectory(prefix="t11_auto_issue_") as _ai_td:
                _ai_proj = Path(_ai_td) / "ClientWP"
                _ai_admin = Path(_ai_td) / "AdminInstall"
                (_ai_proj / "Data").mkdir(parents=True)
                (_ai_admin / "Data").mkdir(parents=True)
                (_ai_admin / ".portable_install").write_text("1", encoding="utf-8")
                _ai_proj_db = _ai_proj / "Data" / "hub.db"
                _ai_admin_db = _ai_admin / "Data" / "hub.db"
                bk.init_db(_ai_proj_db)
                bk.init_db(_ai_admin_db)
                _res_iss = bk.record_auto_issue(
                    project_dir=_ai_proj,
                    error_message="WP-CLI failed with exit 1 while running secret=sk-test1234567890abcdef",
                    source="task_failed",
                    project_name="ClientWP",
                    project_type="WordPress & Websites",
                    trigger_task_title="Prints Heading Edit",
                    trigger_task_id=None,
                    trigger_task_dir=str(_ai_proj / "Tasks" / "Prints Heading Edit"),
                    db_path=_ai_proj_db,
                    log_dir=_ai_proj / "Logs",
                    install_root=_ai_admin,
                    mirror_to_admin_root=True,
                )
                assert _res_iss["ok"] and _res_iss["admin_mirrored"] is True, _res_iss
                _iss_md = Path(_res_iss["md_path"]).read_text(encoding="utf-8")
                _iss_js = json.loads(Path(_res_iss["json_path"]).read_text(encoding="utf-8"))
                assert "ClientWP" in _iss_md and "Prints Heading Edit" in _iss_md and "sk-test1234567890abcdef" not in _iss_md
                assert _iss_js["item_type"] == "Issue" and _iss_js["trigger_project_name"] == "ClientWP" and _iss_js["trigger_task_title"] == "Prints Heading Edit"
                assert Path(_res_iss["issue_dir"]).parent == (_ai_proj / "Tasks").resolve()
                # Verify recorded in BOTH project Logs\cline_*.log and master admin Logs\cline_*.log
                _proj_log = bk.hlog.events_log_path(_ai_proj / "Logs").read_text(encoding="utf-8")
                _adm_log = bk.hlog.events_log_path(_ai_admin / "Logs").read_text(encoding="utf-8")
                assert '"action": "auto_issue_created"' in _proj_log and "Prints Heading Edit" in _proj_log
                assert '"action": "auto_issue_created"' in _adm_log and "ClientWP" in _adm_log
                # Verify SysAdmin running AI_Primer_Agent.exe from install root sees mirrored Issue in admin DB
                _adm_projs = bk.query_projects_db(db_path=_ai_admin_db)
                _adm_issues = [t for pr in _adm_projs for t in (pr.get("tasks") or []) if t.get("item_type") == "Issue"]
                assert len(_adm_issues) == 1 and "ClientWP" in _adm_issues[0]["title"] and "Prints Heading Edit" in _adm_issues[0]["title"], _adm_issues
                # Verify tolerant deduplication: slightly different wording on open Issue updates existing Issue instead of creating duplicate
                _res_iss_dup = bk.record_auto_issue(
                    project_dir=_ai_proj,
                    error_message="WP-CLI command failed (exit 1) while running task at 2027-01-01T15:00:00Z",
                    source="task_failed",
                    project_name="ClientWP",
                    project_type="WordPress & Websites",
                    trigger_task_title="Prints Heading Edit",
                    trigger_task_id=None,
                    trigger_task_dir=str(_ai_proj / "Tasks" / "Prints Heading Edit"),
                    db_path=_ai_proj_db,
                    log_dir=_ai_proj / "Logs",
                    install_root=_ai_admin,
                    mirror_to_admin_root=False,
                )
                assert _res_iss_dup["ok"] and _res_iss_dup["is_duplicate"] is True and _res_iss_dup["issue_id"] == _res_iss["issue_id"] and _res_iss_dup["occurrence_count"] == 2, _res_iss_dup
                # Verify _pro_verify_task_cb auto-creates an Issue when a Task is saved with status='Failed'
                _orig_db_i, _orig_ld_i, _orig_pd_i = app._db_path, app._log_dir, app.topic_dir_var.get()
                try:
                    app._db_path = _ai_proj_db
                    app._log_dir = _ai_proj / "Logs"
                    app.topic_dir_var.set(str(_ai_proj))
                    app._project_name = "ClientWP"
                    app._auto_issue_dedup = {}
                    ok_ft, _msg_ft, meta_ft = app._pro_verify_task_cb({
                        "title": "Deploy SSL Cert", "item_type": "Task", "status": "Failed",
                        "description": "Cert renewal timed out", "project_folder": str(_ai_proj), "project_type": "WordPress & Websites",
                    })
                    assert ok_ft and isinstance(meta_ft.get("auto_issue"), dict) and meta_ft["auto_issue"]["task_title"] == "Deploy SSL Cert", meta_ft
                    assert Path(meta_ft["auto_issue"]["md_path"]).is_file()
                    # Verify Embedded Cline TUI '* Error: ...' screen capture triggers on_console_error -> auto-creates Issue
                    _cap_errs: list[tuple[str, str]] = []
                    _orig_ce_cb = app.cline_embed._on_console_error
                    try:
                        app.cline_embed._console_error_counts.clear()
                        app.cline_embed._console_error_baseline_done = True
                        app.cline_embed._on_console_error = lambda m, lp: (_cap_errs.append((m, lp)), app._on_embedded_cline_console_error(m, lp))
                        _tui_sample = (
                            " \u276f Can you start the xampp MySQL and apache Servers?\n\n"
                            " * Error: model 'auto-router' not found\n"
                            + ("\u2500" * 30) + "\n\u276f Ask anything...\n"
                        )
                        _det = app.cline_embed._scan_console_errors(_tui_sample, log_path=str(_ai_proj / "Logs" / "cline_test.log"))
                        assert _det == ["Error: model 'auto-router' not found"], _det
                        assert len(_cap_errs) == 1
                        app._poll_queue()
                        _tui_iss_dirs = list((_ai_proj / "Tasks").glob("*Issue*cline_console_error*"))
                        assert len(_tui_iss_dirs) >= 1, list((_ai_proj / "Tasks").iterdir())
                        assert "model 'auto-router' not found" in (_tui_iss_dirs[0] / "task.md").read_text(encoding="utf-8")
                    finally:
                        app.cline_embed._on_console_error = _orig_ce_cb
                    # Verify activate_auto_router_for_cline writes baseUrl + auto-router strictly to active shortcut WORK_ROOT providers.json
                    _sc_cline_d = _ai_proj / "Software" / "Cline" / "data"
                    bk.activate_auto_router_for_cline("http://127.0.0.1:59123/v1", data_dir=_sc_cline_d)
                    _prov_j = json.loads((_sc_cline_d / "settings" / "providers.json").read_text(encoding="utf-8"))
                    _oai_s = _prov_j["providers"]["openai-compatible"]["settings"]
                    assert _oai_s["model"] == bk.AUTO_ROUTER_MODEL_ID and _oai_s["baseUrl"] == "http://127.0.0.1:59123/v1", _oai_s
                    # Verify HTTP 409 (user-declined LLM switch) does NOT create a duplicate auto_route_failure Issue
                    _pre_409_n = len(list((_ai_proj / "Tasks").glob("*Issue*")))
                    app._q.put(("auto_route_exchange", {
                        "ok": False, "status": 409, "slot": 3, "name": "Cloud (Google Gemini)",
                        "model": "gemini-4-neon", "reason": "user declined switch",
                        "error_body": "LLM switch declined by user [choice=cancel]",
                    }))
                    app._poll_queue()
                    _post_409_n = len(list((_ai_proj / "Tasks").glob("*Issue*")))
                    assert _post_409_n == _pre_409_n, (_pre_409_n, _post_409_n)
                    # Verify _confirm_auto_router_switch runs safely from a worker thread, auto-closes on timeout, and leaves 0 orphaned grab/modals
                    _sw_res: list = []
                    _sw_req = {
                        "from_slot": 2, "from_name": "LAN Server (Dell-XEON)", "from_model": "qwen3.8-flash-next:q8_0",
                        "to_slot": 3, "to_name": "Cloud (Google Gemini)", "to_model": "gemini-4-neon",
                        "reason": "LAN Server timed out", "is_mandatory": True, "can_compact": False,
                        "est_tokens": 10878, "from_ctx": 262144, "to_ctx": 1000000,
                    }
                    app._start_hidden = False
                    try:
                        _sw_th = threading.Thread(
                            target=lambda: _sw_res.append(app._confirm_auto_router_switch(_sw_req, timeout_sec=0.25)),
                            daemon=True,
                        )
                        _sw_th.start()
                        _dl_sw = time.monotonic() + 3.0
                        while _sw_th.is_alive() and time.monotonic() < _dl_sw:
                            app._poll_queue()
                            app.update()
                            time.sleep(0.03)
                        _sw_th.join(timeout=1.0)
                        app._poll_queue()
                        app.update()
                    finally:
                        app._start_hidden = True
                    assert _sw_res == ["cancel"], _sw_res
                    assert not (getattr(app, "_active_modal_dialogs", None) or {}), getattr(app, "_active_modal_dialogs", None)
                    assert app.grab_current() is None, app.grab_current()
                finally:
                    app._db_path, app._log_dir = _orig_db_i, _orig_ld_i
                    app.topic_dir_var.set(_orig_pd_i)
        finally:
            app._start_hidden = _orig_sh_chk
    finally:
        app._llm_slots = _orig_nm_slots
        app._llm_slot_states = _orig_nm_states
        app._update_thinking_progress({"phase": "done"})
    # Verify prewarm_local_context() caps oversized startup prefixes (>1200 tokens) to a fast compact warm-up (never grinding 3+ mins)
    import llm as _ar_pw
    pw_seen: list[dict] = []
    class _PwMockH(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or 0)
            pw_seen.append(json.loads(self.rfile.read(ln).decode("utf-8")))
            body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    pw_srv = ThreadingHTTPServer(("127.0.0.1", 0), _PwMockH)
    threading.Thread(target=pw_srv.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="pw_fast_") as ptd:
            pdir_pw = Path(ptd)
            (pdir_pw / ".kv_prefix_cache.json").write_text(json.dumps({"plan": {"system": {"role": "system", "content": "X " * 8000}, "tools": []}}), encoding="utf-8")
            pw_rtr = _ar_pw.AutoRouterServer(lambda: [], lambda: {})
            ok_pw = pw_rtr.prewarm_local_context(
                {"slot": 1, "tier": "Local", "base_url": f"http://127.0.0.1:{pw_srv.server_address[1]}/v1", "model": "qwen4"},
                None, pdir_pw, mode="plan", max_tokens_budget=1200, timeout_sec=5.0,
            )
            assert ok_pw is True
            t_pw = time.time() + 4.0
            while time.time() < t_pw and not pw_seen:
                time.sleep(0.05)
            assert pw_seen and _ar_pw.estimate_payload_tokens(pw_seen[0]) <= 1200, pw_seen
            pw_rtr.stop()
    finally:
        pw_srv.shutdown(); pw_srv.server_close()
    app._update_thinking_progress({"phase": "prefill", "pct": 42, "est_rem_s": 14, "tps": 160.2})
    assert "Reading context... 42%" in app.thinking_progress_var.get() and "160 tok/s" in app.thinking_progress_var.get()
    app._update_thinking_progress({"phase": "thinking", "pct": 42, "est_rem_s": 5})
    assert "Thinking... 42%" in app.thinking_progress_var.get()
    assert str(app.thinking_progress_lbl.cget("fg")) in ("#0c2d57", "#1e40af")
    assert str(app.thinking_progress_lbl.cget("bg")) == "#dbeafe"
    app._update_thinking_progress({"phase": "done"})
    assert app.thinking_progress_var.get() == "" and str(app.thinking_progress_lbl.cget("bg")) == hub.UI_BG
    # Verify clean full-height Embedded Cline UI (no extra ClineComposerBar) + NativeChatUIFrame readiness Send-gating
    assert not hasattr(app, "cline_composer")
    _orig_st, _orig_sl, _orig_cs = dict(app._llm_slot_states), list(app._llm_slots), app._simple_chat_slot
    try:
        app._llm_slots = [
            {"slot": 1, "name": "LocalLLM", "tier": "local", "model": "qwen.gguf", "enabled": 1},
            {"slot": 2, "name": "Cloud", "tier": "cloud", "model": "gemini-2.5", "enabled": 1},
        ]
        app._simple_chat_slot = 1
        app._llm_slot_states = {1: ("gray", "Starting LocalLLM..."), 2: ("green", "Ready")}
        app._sync_composer_llm_readiness()
        assert str(app.chat_ui_panel.action_btn.cget("state")) == "disabled" and app.chat_ui_panel.action_btn.cget("fg_color") == hub.chat_ui.BG_BTN_DIS
        app.chat_ui_panel.input_box.delete("1.0", "end")
        app.chat_ui_panel.input_box.insert("1.0", "Chat draft kept")
        assert app.chat_ui_panel.send_message() is False and "Chat draft kept" in app.chat_ui_panel.input_box.get("1.0", "end")
        app._llm_slot_states = {1: ("green", "Ready (local)"), 2: ("green", "Ready")}
        app._update_thinking_progress({"phase": "warm_ready"})
        assert str(app.chat_ui_panel.action_btn.cget("state")) == "normal" and app.chat_ui_panel.action_btn.cget("fg_color") == hub.chat_ui.BG_BTN_PRI
        app._llm_slot_states = {1: ("red", "Offline (stopped)"), 2: ("amber", "Model unavailable: missing Gemini API key")}
        app._sync_composer_llm_readiness()
        assert str(app.chat_ui_panel.action_btn.cget("state")) == "disabled" and app.chat_ui_panel.action_btn.cget("fg_color") == hub.chat_ui.BG_BTN_DIS
        app._llm_slot_states = {1: ("green", "Ready (local)"), 2: ("green", "Ready")}
        app._closing = True
        app._sync_composer_llm_readiness()
        assert str(app.chat_ui_panel.action_btn.cget("state")) == "disabled" and app.chat_ui_panel.action_btn.cget("fg_color") == hub.chat_ui.BG_BTN_DIS
        app._closing = False
        app._update_thinking_progress({"phase": "done"})
        app.chat_ui_panel.input_box.delete("1.0", "end")
    finally:
        app._llm_slots, app._llm_slot_states, app._simple_chat_slot = _orig_sl, _orig_st, _orig_cs
        app._update_thinking_progress({"phase": "done"})
        app._sync_composer_llm_readiness()

    # End-to-end user-input simulation through AutoRouterServer (Turn 1 greeting + Turn 2 coding + frozen flag check)
    import http.server
    import inspect
    import llm as _ar
    import llm as _pllm
    assert "stdin=subprocess.DEVNULL" in inspect.getsource(_pllm._detect_llama_server_flags)
    _seen_reqs: list[dict] = []

    class _SimLocalHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": "local-fast-qwen", "status": {"value": "loaded"}}]}).encode("utf-8"))

        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or "0")
            _seen_reqs.append(json.loads(self.rfile.read(ln).decode("utf-8")))
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            c1 = {"id": "c1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": "Ready to help!"}, "finish_reason": None}]}
            c2 = {"id": "c1", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            self.wfile.write(f"data: {json.dumps(c1)}\n\ndata: {json.dumps(c2)}\n\ndata: [DONE]\n\n".encode("utf-8"))

        def log_message(self, *args):
            pass

    sim_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _SimLocalHandler)
    sim_port = int(sim_srv.server_address[1])
    threading.Thread(target=sim_srv.serve_forever, daemon=True).start()
    sim_slot = {"slot": 1, "name": "LocalLLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{sim_port}/v1", "model": "local-fast-qwen", "enabled": 1, "context_window": 32768}
    sim_rtr = _ar.AutoRouterServer(slots_provider=lambda: [sim_slot], states_provider=lambda: {1: ("green", "Ready")})
    try:
        rtr_url = sim_rtr.start()
        big_sys = "You are Cline. " + ("Detailed workspace rules and conventions. " * 380)
        verbose_tools = [
            {
                "type": "function",
                "function": {
                    "name": f"tool_{i}",
                    "description": f"Tool {i} handles workspace work. " + ("Very long multi-paragraph documentation prose and usage examples. " * 12),
                    "parameters": {
                        "type": "object",
                        "properties": {"path": {"type": "string", "description": "Absolute target path. " + ("Extra redundant guidance text. " * 6)}},
                        "required": ["path"],
                    },
                },
            }
            for i in range(7)
        ]
        # Turn 1: Typical greeting ("hi") -> fast local path (<350 tok, 0 tools, cache_prompt=True, <2.0s)
        t_g0 = time.perf_counter()
        g_payload = {
            "model": "auto-router", "stream": True,
            "messages": [{"role": "system", "content": big_sys}, {"role": "user", "content": "<user_input mode=\"plan\">hi</user_input>"}],
            "tools": verbose_tools,
        }
        with urllib.request.urlopen(urllib.request.Request(f"{rtr_url}/chat/completions", data=json.dumps(g_payload).encode("utf-8"), headers={"Content-Type": "application/json"}), timeout=5.0) as r1:
            txt1 = r1.read().decode("utf-8", errors="ignore")
        assert (time.perf_counter() - t_g0) < 2.0 and "Ready to help!" in txt1 and len(_seen_reqs) == 1
        assert not _seen_reqs[0].get("tools") and _seen_reqs[0].get("cache_prompt") is True
        assert _ar.estimate_payload_tokens(_seen_reqs[0]) < 350
        # Turn 2: Actionable coding prompt -> keeps all 7 tools/schemas intact while trimming verbose prose >40%
        a_payload = {
            "model": "auto-router", "stream": True,
            "messages": [{"role": "system", "content": big_sys}, {"role": "user", "content": "<user_input mode=\"plan\">Inspect bin/dev_hub.py and check startup latency</user_input>"}],
            "tools": verbose_tools,
        }
        with urllib.request.urlopen(urllib.request.Request(f"{rtr_url}/chat/completions", data=json.dumps(a_payload).encode("utf-8"), headers={"Content-Type": "application/json"}), timeout=5.0) as r2:
            txt2 = r2.read().decode("utf-8", errors="ignore")
        assert "Ready to help!" in txt2 and len(_seen_reqs) == 2 and _seen_reqs[1].get("cache_prompt") is True
        fwd_tools = _seen_reqs[1].get("tools") or []
        assert len(fwd_tools) == 7 and all(t["function"]["parameters"]["required"] == ["path"] for t in fwd_tools)
        assert len(json.dumps(fwd_tools)) < int(len(json.dumps(verbose_tools)) * 0.60)
    finally:
        sim_rtr.stop()
        sim_srv.shutdown(); sim_srv.server_close()
    return "2-tab Core UI, clean Cline UI, Show Thinking, Plan/Act, fast LocalLLM Turn-1/Turn-2 & Cline Logs verified"


def test_12_open_project_wizard_setup_and_multi_type_task(app: hub.DevSysAdminHubApp) -> str:
    orig_dir, orig_pf = app.topic_dir_var.get(), app.platform_var.get()
    orig_ext = list(getattr(app, "_extra_platforms", []) or [])
    try:
        with tempfile.TemporaryDirectory(prefix="t12_proj_") as td:
            pdir = Path(td) / "NewITApp"
            pdir.mkdir(parents=True)
            # Seed pre-existing non-code distractions & stale folder to verify pre-flight hygiene & triple-ignore sync
            (pdir / "Cline_History.txt").write_text("old transcript", encoding="utf-8")
            (pdir / "reference_notes.txt").write_text("background notes", encoding="utf-8")
            (pdir / "SpecDeck.docx").write_bytes(b"PK\x03\x04dummy")
            (pdir / "gui--").mkdir()
            r_form = app.open_or_init_project_folder(str(pdir))
            assert r_form and r_form["action"] == "form" and isinstance(r_form["panel"], hub.wiz_ui.InlineOpenCreateProjectForm)
            frm = r_form["panel"]
            assert {"Cline_History.txt", "reference_notes.txt", "SpecDeck.docx", "gui--/"} <= set(frm._spurious_vars.keys()), frm._spurious_vars
            frm.name_var.set("NewITApp")
            frm.platform_var.set("Python")
            frm.desc_txt.insert("1.0", "Clean Python automation project")
            frm.move_refs_var.set(True)
            frm._submit()
            app.update_idletasks()
            assert (pdir / "Project.md").is_file() and (pdir / ".clinerules").is_file() and (pdir / ".clineignore").is_file()
            assert (pdir / ".gitignore").is_file() and (pdir / ".ignore").is_file()
            assert (pdir / "docs" / "reference" / "reference_notes.txt").is_file() and (pdir / "docs" / "reference" / "SpecDeck.docx").is_file()
            for ign_name in (".clineignore", ".gitignore", ".ignore"):
                ign_txt = (pdir / ign_name).read_text(encoding="utf-8")
                assert "Cline_History*.txt" in ign_txt and "gui--/" in ign_txt and "docs/reference/" in ign_txt, (ign_name, ign_txt)
            rules_txt = (pdir / ".clinerules").read_text(encoding="utf-8")
            assert "Quick State" in rules_txt and "SQLite audit" not in rules_txt and "docs_wordpress" not in rules_txt, rules_txt
            pmd_txt = (pdir / "Project.md").read_text(encoding="utf-8")
            assert "## Quick State" in pmd_txt and "Ai Agent Assistant" not in pmd_txt, pmd_txt
            assert (pdir / ".cline" / "skills" / "cross-os-target-admin" / "SKILL.md").is_file()
            r_load = app.open_or_init_project_folder(str(pdir))
            assert r_load and r_load["action"] == "loaded"
            # Before any Task exists, Project Explorer key Project & Workspace identity fields MUST be editable (unlocked)
            sf_pre = app.show_console_setup_form()
            app.update_idletasks()
            assert sf_pre.has_active_tasks() is False and sf_pre.is_key_fields_locked("project") is False and sf_pre.is_key_fields_locked("workspace") is False
            assert str(sf_pre.proj_name_ent.cget("state")) == "normal" and str(sf_pre.proj_type_cb.cget("state")) == "readonly"
            assert str(sf_pre.proj_dir_ent.cget("state")) == "normal" and str(sf_pre.proj_browse_btn.cget("state")) == "normal"
            assert str(sf_pre.ptpl_cb.cget("state")) == "readonly" and str(sf_pre.ws_name_ent.cget("state")) == "normal"
            app._sync_console_view_mode(launch_cline=False)

            app.open_playbook_form(entity_type="task", host="console")
            pb = app._console_active_inline
            assert isinstance(pb, hub.pb_ui.InlinePlaybookPanel)
            # Verify Hybrid New Task Form: context-driven visibility (Task vs Error Report) + per-task Skills & Tools verification
            assert pb.app_area_cb.winfo_manager() == "" and pb._sched_row.winfo_manager() == "grid"
            pb.item_type_var.set("Error Report")
            pb._on_task_type_change()
            assert pb.app_area_cb.winfo_manager() == "grid" and pb._sched_row.winfo_manager() == ""
            pb.item_type_var.set("Task")
            pb._on_task_type_change()
            pb.extra_platform_vars["WordPress & Websites"].set(True)
            pb._on_platform_or_service_change()
            assert "wp-project-triage" in pb.get_selected_skills() and len(pb.get_selected_tools()) >= 1
            comp = pb.compile_current()
            assert "wp-project-triage" in comp.get("active_skills", [])
            assert "wp-project-triage" in comp.get("selected_skills", [])
            app._on_playbook_submitted(comp, False, app._close_console_inline_panel)
            assert (pdir / ".cline" / "skills" / "wp-project-triage" / "SKILL.md").is_file()
            app._refresh_context_strip()
            rb0 = app._ctx_row_rebuilds
            app._refresh_context_strip()
            assert app._ctx_row_rebuilds == rb0, f"In-place refresh rebuilt rows: {rb0} -> {app._ctx_row_rebuilds}"

            # Project Explorer header (max 3 words, no 'Setup'), no 'Project Structure' pane, uniform buttons & profiled fast open (<2.5s)
            import hub_test_profiler as _htp_pe
            with _htp_pe.ProfileSession("Project Explorer open", budget_ms=2500.0) as _pe_prof:
                sf = app.show_console_setup_form()
                app.update_idletasks()
            _pe_prof.assert_within_budget()
            hdr_txt = str(sf.explorer_hdr_lbl.cget("text"))
            assert hdr_txt == "Project Explorer" and "setup" not in hdr_txt.lower() and len(hdr_txt.split()) <= 3
            assert sf._left_pane.winfo_class() != "TLabelframe"
            assert "(" not in str(sf.tree_hidden_btn.cget("text")) and sf.tree_hidden_btn.cget("text") == "Show Removed"
            btn_dims = {(b.winfo_reqwidth(), b.winfo_reqheight()) for b in sf.tree_toolbar_btns}
            assert len(btn_dims) == 1, f"Left pane buttons must be identical sizes, got {btn_dims}"
            assert sf.hierarchy_tree.cget("style") == "ProjectSetup.Treeview"
            assert set(sf._tree_icons.keys()) >= {"project", "workspace", "service", "folder", "task", "hidden"}
            assert bool(sf.hierarchy_tree.item("project", "image"))

            # Verify / Save validation feedback on Project Details must report missing fields & NOT get overwritten!
            orig_pn = sf.pn_v.get()
            sf.pn_v.set("")
            assert sf._verify_save_project() is False
            err_txt = str(sf._badge_lbls["project"].cget("text"))
            assert "Project Name" in err_txt and "Cannot save" in err_txt, f"Missing validation error: {err_txt}"
            assert str(sf._badge_lbls["project"].cget("fg")) == hub.setup_ui.BRAG_HEX["red"]
            sf.pn_v.set(orig_pn or "NewITApp")
            for k_f, (fmeta, _w) in sf._proj_field_widgets.items():
                if fmeta.get("required"):
                    sf.set_template_field_value("project", k_f, "Validated value")
            assert sf._verify_save_project() is True
            assert str(sf._badge_lbls["project"].cget("fg")) == hub.setup_ui.BRAG_HEX["green"]

            # Project Details: user-friendly word-wrapped captions, alphabetical read-only pick-lists, optional Application Description (height=4) & uniform 120x30 buttons!
            sf.pt_v.set("Python")
            sf._on_project_type_change()
            app.update_idletasks()
            assert "runtime" in sf._proj_field_widgets and "test_gate" in sf._proj_field_widgets
            obj_meta, obj_w = sf._proj_field_widgets["objective"]
            assert obj_meta["caption"] == "Application Description" and (not obj_meta.get("required")), obj_meta
            assert sf._proj_field_widgets["runtime"][0]["caption"] == "Software / Tools Used"
            assert sf._proj_field_widgets["test_gate"][0]["caption"] == "How to Check / Test"
            assert isinstance(obj_w, hub.tk.Text) and int(obj_w.cget("height")) == 5
            obj_w.delete("1.0", "end")
            assert sf._verify_save_project() is True, "Project Details must save cleanly when Application Description is blank"
            # Verify no redundant 'Capture application purpose...' summary label & all captions word-wrapped
            pf_lbls = [w for w in sf._proj_fields_frame.winfo_children() if w.winfo_class() == "TLabel"]
            assert all("capture application purpose" not in str(l.cget("text")).lower() for l in pf_lbls)
            assert all(int(l.cget("wraplength")) > 0 for l in pf_lbls)
            # Verify GitHub section has NO hide/unhide toggle (always visible cleanly)
            assert not hasattr(sf, "_toggle_github_section")
            assert sf.proj_gh_url_ent.winfo_manager() == "grid"
            # Verify all Project Details & Workspace Details buttons are DPI-aware uniform sizes with ZERO caption clipping!
            btn_fnt = sf._btn_font()
            pbtn_dims = {(int(w.cget("width")), int(w.cget("height")), bool(w.pack_propagate())) for w in sf.proj_action_btn_wraps}
            assert len(pbtn_dims) == 1 and len(sf.proj_action_btn_wraps) == 6, pbtn_dims
            assert not hasattr(sf, "proj_add_folder_btn"), "Bottom-right Add Folder button should be removed from Project Details"
            assert not hasattr(sf, "proj_gh_audit_btn"), "Redundant standalone Secret Audit button should be removed from Project Details"
            assert not hasattr(sf, "ws_term_btn") and not hasattr(sf, "ws_rdp_btn"), "Target window launchers belong in Console split, not Workspace form"
            gh_pack_order = [w.winfo_children()[0].cget("text") for w in sf._gh_act_bar.pack_slaves()]
            assert gh_pack_order == ["GitHub Desktop", "Sync to GitHub"], gh_pack_order
            for w_p in sf.proj_action_btn_wraps:
                ch_b = w_p.winfo_children()[0]
                assert int(w_p.cget("width")) >= btn_fnt.measure(str(ch_b.cget("text"))) + sf._spx(16), (ch_b.cget("text"), w_p.cget("width"))
            assert int(sf.proj_ai_gen_btn.master.cget("width")) >= btn_fnt.measure(str(sf.proj_ai_gen_btn.cget("text"))) + sf._spx(16)
            wbtn_dims = {(int(w.cget("width")), int(w.cget("height")), bool(w.pack_propagate())) for w in sf.ws_action_btn_wraps}
            assert len(wbtn_dims) == 1 and len(sf.ws_action_btn_wraps) == 6, wbtn_dims
            for w_w in sf.ws_action_btn_wraps:
                ch_b = w_w.winfo_children()[0]
                assert int(w_w.cget("width")) >= btn_fnt.measure(str(ch_b.cget("text"))) + sf._spx(16), (ch_b.cget("text"), w_w.cget("width"))
            # Verify 4-column uniform grid on Project Details & identical col0 caption alignment across Task, Project, and Workspace
            assert sf._proj_card.columnconfigure(1)["uniform"] == "pcol" and sf._proj_card.columnconfigure(3)["uniform"] == "pcol"
            assert sf._proj_fields_frame.columnconfigure(1)["uniform"] == "pcol" and sf._proj_fields_frame.columnconfigure(3)["uniform"] == "pcol"
            sf._add_task_to_selected("Task")
            app.update_idletasks()
            expected_col0 = int(sf._spx(136))
            assert int(sf._task_card.columnconfigure(0)["minsize"]) == expected_col0
            assert int(sf.task_type_cb.master.columnconfigure(0)["minsize"]) == expected_col0
            assert int(sf._task_fields_frame.columnconfigure(0)["minsize"]) == expected_col0
            assert int(sf._ws_card.columnconfigure(0)["minsize"]) == expected_col0
            assert int(sf._proj_card.columnconfigure(0)["minsize"]) == expected_col0
            assert int(sf._proj_card.rowconfigure(int(sf._proj_fields_frame.grid_info()["row"]))["weight"]) >= 1
            assert int(sf._ws_card.rowconfigure(int(sf._ws_services_col.grid_info()["row"]))["weight"]) >= 1
            # Context-driven visibility in Project Explorer Task Details: Task hides Application Area and shows Task Mode; Error Report shows Application Area
            assert sf.task_area_cb.winfo_manager() == "" and sf._task_sched_row.winfo_manager() == "grid"
            for w_left in (sf.task_type_cb, sf.task_title_ent, sf.tpl_cb, sf.task_desc_txt.master, sf.task_notes_txt.master, sf.task_folders_ent.master):
                gi = w_left.grid_info()
                assert int(gi["column"]) == 1, gi
                px = gi.get("padx")
                left_pad = int(px[0]) if isinstance(px, (tuple, list)) else int(str(px).split()[0])
                assert left_pad == 8, (w_left, gi)
            sf.t_type_v.set("Error Report")
            sf._sync_task_card_header()
            assert sf.task_area_cb.winfo_manager() == "grid" and sf._task_sched_row.winfo_manager() == ""
            assert int(sf.task_area_cb.grid_info()["column"]) == 1
            assert hasattr(sf, "task_cap_selector") and len(sf.task_cap_selector.get_selected_tools()) >= 1
            sf.t_type_v.set("Task")
            sf._sync_task_card_header()
            sf.select_node("project")
            pf_combos = [w for w in sf._proj_fields_frame.winfo_children() if w.winfo_class() == "TCombobox"]
            assert len(pf_combos) >= 2, f"Expected runtime & test_gate Combobox pick-lists, got {len(pf_combos)}"
            for cb in pf_combos:
                vals_cb = list(cb["values"])
                assert str(cb.cget("state")) == "readonly"
                assert vals_cb == sorted(vals_cb, key=lambda s: s.lower()), f"Pick-list must be alphabetical: {vals_cb}"
            all_cb_vals = [v for cb in pf_combos for v in cb["values"]]
            assert any("Thonny" in v or "Python" in v for v in all_cb_vals), all_cb_vals
            assert any("test_dev_hub.py" in v or "unittest" in v for v in all_cb_vals), all_cb_vals

            # + Task MUST be enabled on Project, Workspace, AND existing Task!
            # (Note: NewITApp already has 1 task from _on_playbook_submitted above, so key Project & Workspace details are locked!)
            assert sf.has_active_tasks() is True and sf.is_key_fields_locked("project") is True and sf.is_key_fields_locked("workspace") is True
            for w_lk in (sf.proj_name_ent, sf.proj_type_cb, sf.proj_dir_ent, sf.proj_browse_btn, sf.ptpl_cb, sf.ws_name_ent, sf.ws_host_ent, sf.ws_os_cb, sf.ws_proto_cb, sf.ws_port_ent, sf.ws_this_pc_btn, sf.ws_url_ent):
                assert str(w_lk.cget("state")) == "disabled", f"Expected locked widget {w_lk} to be disabled, got {w_lk.cget('state')}"
            for w_en in (sf.proj_gh_url_ent, sf.verify_proj_btn, sf.add_svc_btn, sf.ws_add_folder_btn, sf.verify_ws_btn):
                assert str(w_en.cget("state")) != "disabled", f"Expected non-key control {w_en} to remain editable"
            # 'Sync to GitHub' MUST be disabled when GitHub Folder is blank or missing, and enabled ONLY when it exists on disk!
            orig_gh_dir = sf.pg_dir_v.get()
            sf.pg_dir_v.set("")
            assert str(sf.proj_gh_sync_btn.cget("state")) == "disabled"
            missing_gh = Path(td) / "DoesNotExistGitHubFolder"
            sf.pg_dir_v.set(str(missing_gh))
            assert str(sf.proj_gh_sync_btn.cget("state")) == "disabled"
            assert sf._sync_project_to_github() is None and not missing_gh.exists(), "Sync must NOT create a missing GitHub folder"
            existing_gh = Path(td) / "ExistingGitHubFolder"
            existing_gh.mkdir()
            sf.pg_dir_v.set(str(existing_gh))
            assert str(sf.proj_gh_sync_btn.cget("state")) == "normal"
            # 'GitHub Desktop' MUST be enabled ONLY when GitHub Desktop is installed!
            orig_find_ghd = bk.find_github_desktop_exe
            try:
                bk.find_github_desktop_exe = lambda: ""
                sf._sync_github_button_states()
                assert str(sf.proj_gh_desktop_btn.cget("state")) == "disabled"
                bk.find_github_desktop_exe = lambda: r"C:\Fake\GitHubDesktop.exe"
                sf._sync_github_button_states()
                assert str(sf.proj_gh_desktop_btn.cget("state")) == "normal"
            finally:
                bk.find_github_desktop_exe = orig_find_ghd
                sf.pg_dir_v.set(orig_gh_dir)
                sf._sync_github_button_states()
            # Intentional unlock re-enables key fields, and Verify / Save automatically re-locks them
            assert sf._toggle_key_fields_lock("project", confirm=False) is True
            assert sf.is_key_fields_locked("project") is False and str(sf.proj_name_ent.cget("state")) == "normal" and str(sf.proj_type_cb.cget("state")) == "readonly"
            # Verify refined Project Properties: High-level Types + Custom Type, Sub-Categories (incl. Proxmox VE), Standalone App, IDE & AI Scope Provisioning!
            assert list(proj.HIGH_LEVEL_PROJECT_TYPES) == ["IT Services", "Software Application", "WordPress & Websites"]
            it_subs = proj.list_subcategories_for_type("IT Services")
            assert "Proxmox VE & Virtualization" in it_subs and "Docker & Docker Compose" in it_subs and "Information Security" in it_subs, it_subs
            assert "Microsoft Windows & Active Directory / Entra" in it_subs and "Apple macOS" in it_subs and "Network & Devices" in it_subs, it_subs
            pve_b = proj.resolve_subcategory_bundle("IT Services", ["Proxmox VE & Virtualization", "Docker & Docker Compose"])
            assert "bash-scripting" in pve_b["skills"] and "devops-engineer" in pve_b["skills"] and "remote-ops" in pve_b["mcps"], pve_b
            assert proj.normalize_project_type_and_subcategories("Python") == ("Software Application", ["Python"])
            sf.pt_v.set("Software Application"); sf._on_project_type_change()
            assert bool(sf._proj_ide_wrap.winfo_manager()) and "Python" in sf._proj_subcat_vars
            sf.pt_v.set("IT Services"); sf._on_project_type_change()
            assert (not bool(sf._proj_ide_wrap.winfo_manager())) and "Proxmox VE & Virtualization" in sf._proj_subcat_vars
            sf._proj_subcat_vars["Proxmox VE & Virtualization"].set(True)
            sf.p_standalone_v.set(True)
            # Verify user-friendly Project Summary & Options (multi-line text + formatted delimited strings + zero jargon labels)
            assert sf._proj_scope_caption_lbl.cget("text") == "Project Summary & Options:"
            assert isinstance(sf.proj_scope_txt, hub.tk.Text) and int(sf.proj_scope_txt.cget("height")) == 3
            assert sf.proj_ai_provision_btn.cget("text") == "Auto-Setup Tools"
            assert sf.proj_standalone_chk.cget("text") == "Package as Standalone Windows App"
            assert sf.proj_build_exe_btn.cget("text") == "Build Windows App (.exe)"
            sf.p_scope_v.set("Portable desktop app: tabless console, embedded Cline CLI, native Chat UI, 6-table SQLite core, LocalLLM router, GitHub ops.")
            assert "• " in sf.proj_scope_txt.get("1.0", "end-1c") and "\n" in sf.proj_scope_txt.get("1.0", "end-1c")
            sf.p_scope_v.set("Manage Proxmox VE cluster, Docker Compose stacks, and Windows Server Active Directory.")
            prov_res = sf._run_ai_scope_provisioning()
            assert prov_res["ok"] is True and prov_res["profile"]["is_standalone_app"] is True
            assert "Proxmox VE & Virtualization" in prov_res["profile"]["subcategories"]
            assert "Workflow C" in prov_res["brief"] and "Proxmox" in prov_res["brief"]
            # User can add a custom high-level Project Type cleanly
            added_ct = sf._add_custom_project_type("Data & AI")
            assert added_ct == "Data & AI" and "Data & AI" in list(sf.proj_type_cb["values"])
            sf.pt_v.set("IT Services"); sf._on_project_type_change()
            # SPEC-62: 'Skills, Tools and Templates:' bar positioned directly under Project Template (row 4, col 1 aligned) + Remote Connectivity as Tools
            assert sf.proj_cap_caption_lbl.cget("text") == "Skills, Tools and Templates:"
            assert int(sf.ptpl_cb.grid_info()["row"]) == 3 and int(sf._cap_bars["project"]["frame"].grid_info()["row"]) == 4
            assert int(sf._cap_bars["project"]["frame"].grid_info()["column"]) == 1 and int(sf.proj_skills_cb.grid_info()["column"]) == 0
            sf._proj_subcat_vars["Proxmox VE & Virtualization"].set(True)
            sf._proj_subcat_vars["Microsoft Windows & Active Directory / Entra"].set(True)
            caps_all = sf.refresh_deployed_capabilities()
            for sk_name, pfx in (("project", "proj"), ("workspace", "ws"), ("task", "task")):
                for cb_attr in (f"{pfx}_skills_cb", f"{pfx}_tools_cb", f"{pfx}_templates_cb"):
                    cb_w = getattr(sf, cb_attr)
                    assert str(cb_w.cget("state")) == "readonly", (cb_attr, cb_w.cget("state"))
                assert getattr(sf, f"{pfx}_cap_add_btn").winfo_exists()
                assert len(caps_all[sk_name]["skills"]) >= 3 and len(caps_all[sk_name]["tools"]) >= 3, caps_all[sk_name]
            # Plain-English labels shown in dropdowns (no raw kebab-case slugs or cryptic MCP suffixes)
            proj_sk_vals = list(sf.proj_skills_cb["values"])
            proj_tools_vals = list(sf.proj_tools_cb["values"])
            assert "All Skills" in proj_sk_vals and "Servers, Containers & Deployment" in proj_sk_vals, proj_sk_vals
            assert "devops-engineer" not in proj_sk_vals, proj_sk_vals
            assert "Secure Remote Terminal (SSH)" in proj_tools_vals and "Windows Remote PowerShell (WinRM)" in proj_tools_vals and "Windows Remote Desktop (RDP)" in proj_tools_vals, proj_tools_vals
            assert all(not str(t).endswith(" MCP") for t in proj_tools_vals), proj_tools_vals
            # Dynamic cascading filter on Workspace Details: active Skill filters Tools, and Skill + Tool filter Templates
            ws_all_tools = list(sf.ws_tools_cb["values"])
            ws_all_tpls = list(sf.ws_templates_cb["values"])
            sf._cap_bars["workspace"]["skills_v"].set("Windows Automation (PowerShell)")
            sf._on_capability_selected("workspace", "skills", "Windows Automation (PowerShell)")
            ws_ps_tools = list(sf.ws_tools_cb["values"])
            assert len(ws_ps_tools) < len(ws_all_tools) and "Windows Remote PowerShell (WinRM)" in ws_ps_tools, (ws_all_tools, ws_ps_tools)
            sf._cap_bars["workspace"]["tools_v"].set("Windows Remote PowerShell (WinRM)")
            sf._on_capability_selected("workspace", "tools", "Windows Remote PowerShell (WinRM)")
            ws_ps_tpls = list(sf.ws_templates_cb["values"])
            assert 1 <= len(ws_ps_tpls) <= len(ws_all_tpls), (ws_all_tpls, ws_ps_tpls)
            sf._cap_bars["workspace"]["skills_v"].set("All Skills")
            sf._on_capability_selected("workspace", "skills", "All Skills")
            # Path A: Requesting an existing app Skill/Tool (canonical ID or friendly label) attaches immediately
            att_res = sf.request_capability_for("project", "Skill", "security-reviewer")
            assert att_res["ok"] and att_res["action"] == "attached" and att_res["asset_name"] == "security-reviewer", att_res
            assert "Security & Privacy Review" in list(sf.proj_skills_cb["values"])
            att_tool = sf.request_capability_for("workspace", "Tool", "Docker Multi-Container Apps")
            assert att_tool["ok"] and att_tool["action"] == "attached" and att_tool["asset_name"] == "Docker Compose", att_tool
            assert "Docker Multi-Container Apps" in list(sf.ws_tools_cb["values"])
            # Path B: Requesting an unavailable Tool triggers a Free & Open Source (FOSS)-only AI sourcing prompt
            ai_req = sf.request_capability_for("task", "Tool", "Zabbix Log Agent")
            assert ai_req["ok"] and ai_req["action"] == "ai_request", ai_req
            assert "Free & Open Source (FOSS) ONLY" in ai_req["prompt"] and "Zabbix Log Agent" in ai_req["prompt"], ai_req["prompt"]
            for k_f, (fmeta, _w) in sf._proj_field_widgets.items():
                if fmeta.get("required") and not sf.get_template_values("project").get(k_f):
                    sf.set_template_field_value("project", k_f, "Validated value")
            assert sf._verify_save_project() is True
            assert sf.is_key_fields_locked("project") is True and str(sf.proj_name_ent.cget("state")) == "disabled"
            assert sf._toggle_key_fields_lock("workspace", confirm=False) is True
            assert sf.is_key_fields_locked("workspace") is False and str(sf.ws_name_ent.cget("state")) == "normal"
            # Verify Local (localhost/127.0.0.1) vs. Remote OS-aware Workspace Connections + strict Open Interpreter OS gating
            svc_opts_now = list(sf.svc_cb["values"])
            assert not any(any(k in s for k in ("SSH", "WinRM", "RDP")) for s in svc_opts_now), svc_opts_now
            assert any("Web Server (HTTP)" in s or "Secure Web Server (HTTPS)" in s for s in svc_opts_now), svc_opts_now
            # 1) Localhost / 127.0.0.1 on Windows 11 -> Local connections only (no remote SSH/WinRM/RDP), Open Interpreter auto-detected & creds disabled
            sf.wh_v.set("127.0.0.1"); sf.wo_v.set("Windows 11"); sf.wp_v.set("local"); sf._on_workspace_os_change()
            loc_conns = list(sf.conn_cb["values"])
            assert any("Local PowerShell" in c for c in loc_conns) and any("Open Interpreter (Local)" in c for c in loc_conns), loc_conns
            assert not any(any(k in c for k in ("WinRM", "RDP", "SSH", "VNC")) for c in loc_conns), f"Localhost must not show remote connections: {loc_conns}"
            assert str(sf.ws_deploy_oi_btn.cget("state")) == "normal"
            assert str(sf.ws_creds_btn.cget("state")) == "disabled" and "Local" in str(sf._ws_creds_lbl.cget("text"))
            oi_loc = sf.detect_workspace_open_interpreter(refresh=False)
            assert sf.ws_deploy_oi_btn.cget("text") == ("Open Interpreter (Installed)" if oi_loc.get("installed") else "Deploy Open Interpreter")
            # 2) Remote Windows 11 -> Remote WinRM/RDP/SSH + Open Interpreter (Remote Agent), DPAPI Login Credentials enabled
            sf.wh_v.set("192.168.0.44"); sf.wo_v.set("Windows 11"); sf.wp_v.set("winrm"); sf._on_workspace_os_change()
            win11_conns = list(sf.conn_cb["values"])
            assert any("WinRM" in c for c in win11_conns) and any("Remote Desktop (RDP)" in c for c in win11_conns) and any("Open Interpreter (Remote Agent)" in c for c in win11_conns), win11_conns
            assert not any("Local PowerShell" in c for c in win11_conns), win11_conns
            assert str(sf.ws_deploy_oi_btn.cget("state")) == "normal"
            assert str(sf.ws_creds_btn.cget("state")) == "normal"
            orig_vp = getattr(app, "_vault_path", None)
            tmp_vp = Path(td) / "ws_creds_test.dpapi"
            app._vault_path = tmp_vp
            try:
                sf.save_workspace_credentials("winadmin", "EncTestPass#42")
                assert "DPAPI" in str(sf._ws_creds_lbl.cget("text")) and "winadmin" in str(sf._ws_creds_lbl.cget("text"))
                assert tmp_vp.is_file() and b"EncTestPass#42" not in tmp_vp.read_bytes()
            finally:
                app._vault_path = orig_vp
            # Simulate remote Open Interpreter detected -> button immediately reflects '(Installed)'
            sf._oi_probe_cache[("192.168.0.44", "windows 11")] = {"ok": True, "installed": True, "summary": "Open Interpreter already installed"}
            sf._sync_oi_deploy_btn_state()
            assert sf.ws_deploy_oi_btn.cget("text") == "Open Interpreter (Installed)"
            # 3) Ancillary Network Devices (Switch/Router/Printer) & Windows 10 -> NO Open Interpreter in Connections & Deploy button DISABLED
            for dev_os in ("Network Device", "Router / Switch / Firewall", "Printer / Peripheral", "Windows 10"):
                sf.wo_v.set(dev_os); sf._on_workspace_os_change()
                dev_conns = list(sf.conn_cb["values"])
                assert not any("Open Interpreter" in c for c in dev_conns), (dev_os, dev_conns)
                assert str(sf.ws_deploy_oi_btn.cget("state")) == "disabled", f"Deploy OI must be disabled for {dev_os}"
            # 4) Remote Linux & macOS -> SSH + Open Interpreter (Remote Agent) + Deploy button enabled + Add Connection/Service button gating
            sf.wo_v.set("Linux"); sf.wp_v.set("ssh-dpapi"); sf._on_workspace_os_change()
            lin_conns = list(sf.conn_cb["values"])
            assert any("Secure Shell (SSH)" in c for c in lin_conns) and any("Open Interpreter (Remote Agent)" in c for c in lin_conns) and not any("WinRM" in c for c in lin_conns), lin_conns
            assert str(sf.ws_deploy_oi_btn.cget("state")) == "normal"
            sf.conn_choice_v.set(lin_conns[0])
            assert str(sf.add_conn_btn.cget("state")) == "normal", "Add Connection must be enabled for undeployed item"
            sf._add_selected_connection()
            assert any("SSH" in c["name"] for c in sf._connections), sf._connections
            assert str(sf.add_conn_btn.cget("state")) == "disabled", "Add Connection must disable once current item is already deployed!"
            if len(lin_conns) > 1:
                sf.conn_choice_v.set(lin_conns[1])
                assert str(sf.add_conn_btn.cget("state")) == "normal", "Add Connection must re-enable for another undeployed item!"
            # Add Service button gating: enabled before add, disabled immediately once deployed, re-enabled when port changes or removed
            sf.svc_port_v.set("8889")
            assert str(sf.add_svc_btn.cget("state")) == "normal"
            sf._add_selected_service()
            assert str(sf.add_svc_btn.cget("state")) == "disabled", "Add Service must disable once current item (+ port) is already deployed!"
            sf.svc_port_v.set("8890")
            assert str(sf.add_svc_btn.cget("state")) == "normal", "Add Service must re-enable for a different undeployed port!"
            sf._services = [s for s in sf._services if int(s.get("port") or 0) != 8889]
            sf._render_services_list()
            dr_ui = sf.deploy_open_interpreter_for_workspace(dry_run=True)
            assert dr_ui["ok"] is True and dr_ui["dry_run"] is True and "192.168.0.44" in dr_ui["summary"], dr_ui
            sf._set_this_pc()
            # Verify Workspace custom port override (HTTP/HTTPS non-80/443), Service port override & embedded Check / Test across Workspace, Folders, and Tasks!
            ep_http = bk.resolve_workspace_endpoint({"protocol": "http", "host": "127.0.0.1", "port": 8088, "url": "http://127.0.0.1/app"})
            assert ep_http["port"] == 8088 and ep_http["effective_url"] == "http://127.0.0.1:8088/app", ep_http
            ep_https = bk.resolve_workspace_endpoint({"protocol": "https", "host": "site.local", "port": 8443, "url": "https://site.local"})
            assert ep_https["port"] == 8443 and ep_https["effective_url"] == "https://site.local:8443/", ep_https
            sf.wp_v.set("http"); sf.wpt_v.set("80"); sf._on_workspace_protocol_change()
            assert sf.wpt_v.get() == "80"
            sf.wp_v.set("https"); sf._on_workspace_protocol_change()
            assert sf.wpt_v.get() == "443", sf.wpt_v.get()
            sf.wpt_v.set("8443"); sf.wp_v.set("http"); sf._on_workspace_protocol_change()
            assert sf.wpt_v.get() == "8443", "Protocol change must NEVER overwrite a user's custom overridden port!"
            # Service custom port override in Workspace Services picker
            sf.svc_port_v.set("8888")
            sf._add_selected_service()
            assert any(int(s.get("port") or 0) == 8888 for s in sf._services), sf._services
            sf._services = [s for s in sf._services if int(s.get("port") or 0) != 8888]
            # Embedded Check / Test for Workspace against a live local HTTP server on a custom non-80 port
            class _WsPingH(BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def do_HEAD(self):
                    self.send_response(200); self.end_headers()
            ws_srv = ThreadingHTTPServer(("127.0.0.1", 0), _WsPingH)
            threading.Thread(target=ws_srv.serve_forever, daemon=True).start()
            try:
                wsp = ws_srv.server_address[1]
                sf.wh_v.set("127.0.0.1"); sf.wp_v.set("http"); sf.wpt_v.set(str(wsp)); sf.wu_v.set("http://127.0.0.1/")
                res_ws_ok = sf._check_test_workspace()
                assert res_ws_ok["ok"] is True and f":{wsp}" in res_ws_ok["summary"], res_ws_ok
                sf.wpt_v.set("19997")
                res_ws_bad = sf._check_test_workspace()
                assert res_ws_bad["ok"] is False and "[FAIL]" in res_ws_bad["summary"], res_ws_bad
            finally:
                ws_srv.shutdown(); ws_srv.server_close()
            sf.wp_v.set("local"); sf.wpt_v.set("0"); sf.wu_v.set("")
            # Embedded Check / Test for Folders (accessible PASS vs missing FAIL)
            res_fld_ok = sf._check_test_project_folders()
            assert res_fld_ok["ok"] is True and "[PASS]" in res_fld_ok["summary"], res_fld_ok
            res_fld_bad = bk.check_test_folder(str(Path(td) / "MissingCheckFolder"))
            assert res_fld_bad["ok"] is False and "[FAIL]" in res_fld_bad["summary"], res_fld_bad
            # Task Details: 'How to Check / Test:' replaces 'Notes / Comments:', supporting both explicit & implicit criteria!
            assert sf.task_check_test_lbl.cget("text") == "How to Check / Test:"
            sf.tt_v.set("Verify Login Endpoint")
            sf.task_desc_txt.delete("1.0", "end"); sf.task_desc_txt.insert("1.0", "Ensure /login returns HTTP 200 with valid credentials.")
            sf.task_notes_txt.delete("1.0", "end")
            res_t_imp = sf._check_test_task()
            assert res_t_imp["ok"] is True and res_t_imp["criteria_mode"] == "implicit" and "/login" in res_t_imp["criteria_text"], res_t_imp
            sf.task_notes_txt.insert("1.0", "Run pytest tests/test_login.py and confirm 0 failures.")
            res_t_exp = sf._check_test_task()
            assert res_t_exp["ok"] is True and res_t_exp["criteria_mode"] == "explicit" and "pytest" in res_t_exp["criteria_text"], res_t_exp
            exp_chk = bk.export_work_item_for_cline(Path(td) / "chk_export", sf._collect_task_form_payload())
            md_chk = Path(exp_chk["md_path"]).read_text(encoding="utf-8")
            js_chk = json.loads(Path(exp_chk["json_path"]).read_text(encoding="utf-8"))
            assert "## How to Check / Test" in md_chk and "pytest" in md_chk and js_chk["check_test_mode"] == "explicit"
            assert sf._verify_save_workspace() is True
            assert sf.is_key_fields_locked("workspace") is True and str(sf.ws_name_ent.cget("state")) == "disabled"

            sf.wf_v.set(str(pdir))
            sf._services.append({"name": "WordPress", "port": 80, "url": ""})
            sf.refresh_hierarchy_tree(select_id="project")
            sf.select_node("project")
            assert str(sf.tree_add_task_btn.cget("state")) == "normal"
            sf._add_task_to_selected()
            sf.tt_v.set("Task Under Project")
            for k_f, (fmeta, _w) in sf._task_field_widgets.items():
                if fmeta.get("required"):
                    sf.set_template_field_value("task", k_f, "Done")
            assert sf._verify_save_task() is True
            t_proj_uid = sf._active_task_uid
            assert t_proj_uid and sf.hierarchy_tree.parent(t_proj_uid) == "project"

            sf.select_node("workspace")
            assert str(sf.tree_add_task_btn.cget("state")) == "normal"
            sf._add_task_to_selected()
            sf.tt_v.set("Task Under Workspace")
            for k_f, (fmeta, _w) in sf._task_field_widgets.items():
                if fmeta.get("required"):
                    sf.set_template_field_value("task", k_f, "Done")
            assert sf._verify_save_task() is True
            t_ws_uid = sf._active_task_uid
            assert t_ws_uid and sf.hierarchy_tree.parent(t_ws_uid) == "workspace"

            sf.select_node(t_proj_uid)
            assert str(sf.tree_add_task_btn.cget("state")) == "normal"
            sf._add_task_to_selected()
            sf.tt_v.set("Subtask Under Task")
            for k_f, (fmeta, _w) in sf._task_field_widgets.items():
                if fmeta.get("required"):
                    sf.set_template_field_value("task", k_f, "Done")
            assert sf._verify_save_task() is True
            t_sub_uid = sf._active_task_uid
            assert t_sub_uid and sf.hierarchy_tree.parent(t_sub_uid) == t_proj_uid

            # Soft-delete leaf & task, verify in-place Show Hidden, Restore & Delete Forever!
            # Delete Forever MUST be hidden when Removed/Hidden items are NOT displayed!
            assert not bool(sf.tree_perm_del_btn.winfo_manager()), "Delete Forever must be hidden while Show Hidden is OFF"
            assert hasattr(sf, "tree_closed_btn") and sf.tree_closed_btn.cget("text") == "Show Closed"
            # Verify Task Name strips leading YYYY-MM-DD prefix on save, while TreeView concatenates Date Created at runtime!
            assert bk.split_task_date_prefix("2026-12-23 - Clean Task Title") == ("2026-12-23", "Clean Task Title")
            sf._tasks.append({
                "uid": "task_closed_demo", "title": "2026-12-20 - Already Finished Task",
                "status": "Closed", "created_date": "2026-12-20", "parent_iid": "project", "hidden": False,
            })
            sf._tasks.append({
                "uid": "task_open_demo", "title": "2026-12-23 - Active Clean Task",
                "status": "Open", "created_date": "2026-12-23", "parent_iid": "project", "hidden": False,
            })
            sf.refresh_hierarchy_tree()
            assert not sf.hierarchy_tree.exists("task_closed_demo"), "Closed task must be hidden by default"
            assert sf.hierarchy_tree.exists("task_open_demo")
            assert "2026-12-23 - Active Clean Task" in sf.hierarchy_tree.item("task_open_demo", "text")
            sf.select_node("task_open_demo")
            assert sf.tt_v.get() == "Active Clean Task", f"Task Name editor must omit Date Created prefix, got {sf.tt_v.get()!r}"
            assert str(sf.tree_closed_btn.cget("state")) == "normal"
            sf._toggle_show_closed()
            assert sf.tree_closed_btn.cget("text") == "Hide Closed" and sf.hierarchy_tree.exists("task_closed_demo")
            assert "2026-12-20 - Already Finished Task" in sf.hierarchy_tree.item("task_closed_demo", "text")
            sf._toggle_show_closed()
            assert sf.tree_closed_btn.cget("text") == "Show Closed" and not sf.hierarchy_tree.exists("task_closed_demo")
            sf._tasks = [t for t in sf._tasks if t.get("uid") not in ("task_closed_demo", "task_open_demo")]
            sf.refresh_hierarchy_tree()
            # UI Remove Policy: NEVER allow removing Workspace, Connections, Services, Folders, Project, or Open Tasks via UI!
            # 'Remove' button MUST ONLY be enabled for Closed or Completed Tasks/Issues!
            assert not hasattr(sf, "_remove_connection") and not hasattr(sf, "_remove_service")
            for w_frame in (sf._conn_list_frame, sf._svc_list_frame):
                for r_w in w_frame.winfo_children():
                    for c_w in r_w.winfo_children():
                        assert not (isinstance(c_w, hub.ttk.Button) and str(c_w.cget("text")) == "Remove"), "Inline Workspace Remove buttons must be removed"
            for locked_iid in ("project", "workspace", "conn_0", "wsfld_0", t_ws_uid, t_proj_uid):
                if sf.hierarchy_tree.exists(locked_iid):
                    sf.select_node(locked_iid)
                    assert str(sf.tree_remove_btn.cget("state")) == "disabled", f"Remove must be disabled for {locked_iid}"
                    assert sf._remove_selected_child(confirm=False) is False, f"Remove must refuse {locked_iid}"
            # Mark t_ws_uid Closed and t_proj_uid Completed -> Show Closed -> Remove enables and soft-deletes cleanly!
            for t_item in sf._tasks:
                if t_item.get("uid") == t_ws_uid:
                    t_item["status"] = "Closed"
                elif t_item.get("uid") == t_proj_uid:
                    t_item["status"] = "Completed"
            if not sf._show_closed:
                sf._toggle_show_closed()
            sf.select_node(t_ws_uid)
            assert str(sf.tree_remove_btn.cget("state")) == "normal" and sf.tree_remove_btn.cget("text") == "Remove"
            assert sf._remove_selected_child(confirm=False) is True
            assert not sf.hierarchy_tree.exists(t_ws_uid)
            assert not bool(sf.tree_perm_del_btn.winfo_manager()), "Delete Forever must stay hidden until Show Removed is toggled ON"
            sf.select_node(t_proj_uid)
            assert str(sf.tree_remove_btn.cget("state")) == "normal" and sf._remove_selected_child(confirm=False) is True
            sf._toggle_show_hidden()
            assert sf.tree_hidden_btn.cget("text") == "Hide Removed" and "(" not in sf.tree_hidden_btn.cget("text")
            assert bool(sf.tree_perm_del_btn.winfo_manager()), "Delete Forever must be visible when Removed items are displayed"
            assert sf.hierarchy_tree.exists(t_ws_uid) and sf.hierarchy_tree.parent(t_ws_uid) == "workspace"
            sf.select_node(t_ws_uid)
            assert sf.tree_remove_btn.cget("text") == "Restore" and str(sf.tree_perm_del_btn.cget("state")) == "normal"
            assert sf._permanently_delete_selected_hidden(confirm=False) is True
            assert not sf.hierarchy_tree.exists(t_ws_uid)
            # Closing/removing all remaining active tasks unlocks key Project & Workspace fields; restoring an Open task re-locks!
            for t_item in list(sf._tasks):
                if t_item.get("uid") != t_proj_uid and not t_item.get("hidden"):
                    t_item["status"] = "Closed"
            sf.refresh_hierarchy_tree()
            for rem_t in [str(t["uid"]) for t in list(sf._tasks) if not t.get("hidden")]:
                if sf.hierarchy_tree.exists(rem_t):
                    sf.select_node(rem_t)
                    assert sf._remove_selected_child(confirm=False) is True
            assert sf.has_active_tasks() is False and sf.is_key_fields_locked("project") is False and sf.is_key_fields_locked("workspace") is False
            assert str(sf.proj_name_ent.cget("state")) == "normal" and str(sf.ws_name_ent.cget("state")) == "normal"
            if not sf._show_hidden:
                sf._toggle_show_hidden()
            sf.select_node(t_proj_uid)
            assert sf._remove_selected_child(confirm=False) is True
            for t_item in sf._tasks:
                if t_item.get("uid") == t_proj_uid:
                    t_item["status"] = "Open"
            sf.refresh_hierarchy_tree()
            assert sf.has_active_tasks() is True and sf.is_key_fields_locked("project") is True and str(sf.proj_name_ent.cget("state")) == "disabled"
            # Verify Removed Task + Service + Folder stay hidden across disk re-sync AND fresh Project Explorer restart!
            t_rem_dir = str(pdir / "Tasks" / "PersistHiddenTask")
            t_rem = bk.upsert_task_db(str(pdir), t_rem_dir, title="PersistHiddenTask", db_path=app._db_path)
            bk.soft_delete_entity("task", int(t_rem["id"]), db_path=app._db_path)
            # Disk sync calling upsert_task_db MUST NOT resurrect the soft-deleted task!
            bk.upsert_task_db(str(pdir), t_rem_dir, title="PersistHiddenTask", db_path=app._db_path)
            pr_after_sync = [p for p in bk.query_projects_db(db_path=app._db_path) if Path(p["folder_path"]).resolve() == pdir.resolve()][0]
            assert not any(int(x["id"]) == int(t_rem["id"]) for x in pr_after_sync.get("tasks") or []), "upsert_task resurrected soft-deleted task!"
            # Persist a workspace folder & service in DB -> UI Remove MUST stay disabled for Workspace and all child nodes!
            ws_rows = [t for t in bk.list_targets_db(db_path=app._db_path) if t.get("target_type") == "computer"]
            assert ws_rows
            ws_id0 = int(ws_rows[0]["id"])
            bk.upsert_child_folder_db(ws_id0, str(pdir / "PersistKeptFld"), db_path=app._db_path)
            bk.upsert_child_service_db(ws_id0, "PersistKeptSvc", service_app="PersistKeptSvc", port=9876, db_path=app._db_path)
            sf = app.show_console_setup_form()
            app.update_idletasks()
            assert sf.hierarchy_tree.exists("wsfld_0") and sf.hierarchy_tree.exists("svc_0")
            try:
                for ws_child_iid in ("workspace", "conn_0", "wsfld_0", "svc_0"):
                    if sf.hierarchy_tree.exists(ws_child_iid):
                        sf.select_node(ws_child_iid)
                        assert str(sf.tree_remove_btn.cget("state")) == "disabled", f"UI Remove must be disabled on {ws_child_iid}"
                        assert sf._remove_selected_child(confirm=False) is False
            finally:
                bk.set_app_kv("project_setup_hidden_items", "[]", db_path=app._db_path)

            pr_db = bk.upsert_project_db(str(pdir), title="SoftDelProj", platform="IT Services", db_path=app._db_path)
            tk_db = bk.upsert_task_db(str(pdir), str(pdir / "Tasks" / "T1"), title="SoftDelTask", db_path=app._db_path)
            sd = bk.soft_delete_entity("project", int(pr_db["id"]), db_path=app._db_path)
            assert sd["ok"] and all(int(p["id"]) != int(pr_db["id"]) for p in bk.query_projects_db(db_path=app._db_path))
            rs = bk.restore_deleted_entity("project", int(pr_db["id"]), db_path=app._db_path)
            assert rs["ok"] and any(int(p["id"]) == int(pr_db["id"]) for p in bk.query_projects_db(db_path=app._db_path))
            assert bk.hard_delete_entity("task", int(tk_db["id"]), db_path=app._db_path)["ok"]
    finally:
        app._extra_platforms = orig_ext
        app.platform_var.set(orig_pf)
        app.topic_dir_var.set(orig_dir)
        app._refresh_context_strip()
        app._sync_console_view_mode(launch_cline=False)
    # Verify integrated GitHub repository management (hub_github.py + Project Details GitHub panel)
    with tempfile.TemporaryDirectory(prefix="t12_gh_") as td_gh:
        src_g = Path(td_gh) / "runtime_proj"
        dst_g = Path(td_gh) / "github_proj"
        (src_g / "bin").mkdir(parents=True)
        (src_g / "Scripts").mkdir(parents=True)
        (src_g / "Data").mkdir(parents=True)
        (src_g / "Releases").mkdir(parents=True)
        (src_g / "bin" / "app.py").write_text("print('AI Primer Agent')\n", encoding="utf-8")
        (src_g / "Scripts" / "build_exe.ps1").write_text("# build\n", encoding="utf-8")
        (src_g / "QUICKSTART.txt").write_text("AI Primer Agent Quick Start\n", encoding="utf-8")
        (src_g / "AI_Primer_Agent.exe").write_bytes(b"MZ-app-stub")
        (src_g / "AI_Primer_Agent_Setup.exe").write_bytes(b"MZ-setup-stub")
        (src_g / "AI_Primer_Agent_Offline_Setup.exe").write_bytes(b"MZ-offline-stub")
        (src_g / "Data" / "vault.dpapi").write_bytes(b"secret-blob")
        (src_g / "Releases" / "legacy.exe").write_bytes(b"MZ-legacy-stub")
        sync_res = bk.sync_workspace_to_github_folder(
            src_g, dst_g, remote_url="https://github.com/downsway-uk/AI-Primer-Agent", app_root=IDE_ROOT,
        )
        assert sync_res["ok"] and (dst_g / "bin" / "app.py").is_file() and not (dst_g / "Data" / "vault.dpapi").exists(), sync_res
        assert (dst_g / "AI_Primer_Agent.exe").is_file() and (dst_g / "QUICKSTART.txt").is_file()
        assert (dst_g / "Scripts" / "build_exe.ps1").is_file()
        assert not (dst_g / "AI_Primer_Agent_Setup.exe").exists()
        assert not (dst_g / "AI_Primer_Agent_Offline_Setup.exe").exists()
        assert not (dst_g / "Releases").exists()
        # CRITICAL regression guard: an NTFS junction/symlink inside dst MUST NEVER be traversed during prune!
        ext_target = Path(td_gh) / "external_protected_workspace"
        ext_target.mkdir(parents=True)
        (ext_target / "precious.txt").write_text("DO_NOT_DELETE", encoding="utf-8")
        stray_junc_parent = dst_g / "Scripts" / "Projects"
        stray_junc_parent.mkdir(parents=True, exist_ok=True)
        stray_junc = stray_junc_parent / "ExternalLink"
        if sys.platform == "win32":
            subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(stray_junc), str(ext_target)], capture_output=True, creationflags=_NO_WIN)
        else:
            os.symlink(str(ext_target), str(stray_junc), target_is_directory=True)
        sync_res2 = bk.sync_workspace_to_github_folder(
            src_g, dst_g, remote_url="https://github.com/downsway-uk/AI-Primer-Agent", app_root=IDE_ROOT,
        )
        assert sync_res2["ok"], sync_res2
        assert (ext_target / "precious.txt").is_file() and (ext_target / "precious.txt").read_text(encoding="utf-8") == "DO_NOT_DELETE", "Junction target was modified during GitHub prune!"
        assert not stray_junc.exists(), "Stray junction inside GitHub folder should be unlinked safely"
        assert (dst_g / ".gitignore").is_file() and (dst_g / ".git").exists()
        # Secret scanner must block a real leaked token if placed into the GitHub folder
        (dst_g / "leaked.txt").write_text("token = " + "AIza" + "SyRealLeakedKey1234567890abcdefghij\n", encoding="utf-8")
        aud_bad = bk.scan_github_folder(dst_g)
        assert (not aud_bad["ok"]) and len(aud_bad["secret_findings"]) >= 1, aud_bad
        (dst_g / "leaked.txt").unlink()
        assert bk.scan_github_folder(dst_g)["ok"] is True

    # Streamlined New Project button & InlineNewProjectForm (Portfolio vs. Standalone App, pre-scan existing folder, custom Project Type provisioning, app_profile.json -> Project Details sync)
    with tempfile.TemporaryDirectory(prefix="new_proj_flow_") as nptd:
        ex_app = Path(nptd) / "ExistingPyApp"
        ex_app.mkdir()
        (ex_app / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
        (ex_app / "app.py").write_text("print('hi')\n", encoding="utf-8")
        (ex_app / ".vscode").mkdir()
        (ex_app / ".git").mkdir()
        (ex_app / ".git" / "config").write_text('[remote "origin"]\n\turl = https://user:secret@github.com/org/demo.git\n', encoding="utf-8")

        np_form = app._new_project_dialog(initial_dir=str(ex_app))
        assert isinstance(np_form, hub.wiz_ui.InlineNewProjectForm)
        # Verify strictly 4 high-level Project Types (no flat language clutter) + context-filtered Skills & Tools with live detection
        assert list(np_form._combo_values[:3]) == ["IT Services", "Software Application", "WordPress & Websites"], np_form._combo_values
        assert np_form._combo_values[-1] == "Custom" and "Python" not in np_form._combo_values
        np_form.type_var.set("IT Services"); np_form._on_type_change()
        assert {"ssh_bash", "ps_winrm", "rdp", "open_interpreter"}.issubset(set(np_form._cap_vars.keys()))
        assert "xampp_stack" not in np_form._cap_vars
        np_form.type_var.set("WordPress & Websites"); np_form._on_type_change()
        assert {"xampp_stack", "wp_cli", "xdebug", "web_devtools"}.issubset(set(np_form._cap_vars.keys()))
        np_form.type_var.set("Software Application"); np_form._on_type_change()
        assert {"python", "csharp", "cpp", "java", "live_debug"}.issubset(set(np_form._cap_vars.keys()))
        assert bool(np_form.ide_row.winfo_manager())
        sc = np_form._run_folder_scan(auto_pick_type=True)
        assert sc["has_content"] is True and "Python" in sc["detected_stacks"]
        assert sc["preferred_ide"] == "VS Code"
        assert sc["github_repo_url"] == "https://github.com/org/demo.git" and "secret" not in sc["github_repo_url"]
        assert "Existing content detected" in np_form.scan_var.get()

        # Custom Project Type onboarding prompt triggers FOSS Skills/Tools provisioning + existing-folder scan
        np_form.kind_var.set("standalone")
        np_form.type_var.set(hub.wiz_ui.InlineNewProjectForm.CUSTOM_TYPE_OPTION)
        np_form.custom_type_var.set("IoT Robotics")
        np_form._on_type_change()
        assert "FOSS Skills" in np_form.type_note_var.get()
        np_form.summary_txt.insert("1.0", "Autonomous rover controller with MQTT telemetry.")
        np_form._submit(launch_cline=True)
        res_np = getattr(app, "_last_new_project_result", {})
        assert res_np.get("ok") is True and res_np.get("is_standalone_app") is True
        assert "Scan Existing Functionality" in res_np.get("prompt", "")
        assert "New Project Type Provisioning (Workflow C — FOSS Only)" in res_np.get("prompt", "")
        assert "IoT Robotics" in bk.get_custom_project_types_db(db_path=app._db_path)

        # Verify Cline updates to app_profile.json + .cline/skills/* + Templates/* auto-sync into SQLite Project Details & Capabilities
        prof_file = ex_app / "app_profile.json"
        assert prof_file.is_file()
        (ex_app / ".cline" / "skills" / "custom-rover-skill").mkdir(parents=True, exist_ok=True)
        (ex_app / ".cline" / "skills" / "custom-rover-skill" / "SKILL.md").write_text("---\nname: custom-rover-skill\ndescription: Rover telemetry\n---\n", encoding="utf-8")
        (ex_app / "Templates").mkdir(exist_ok=True)
        (ex_app / "Templates" / "rover_brief.md").write_text("# Rover\n", encoding="utf-8")
        prof_doc = json.loads(prof_file.read_text(encoding="utf-8"))
        prof_doc["scope_description"] = "AI-discovered rover firmware + MQTT broker"
        prof_doc["preferred_ide"] = "VS Code"
        prof_file.write_text(json.dumps(prof_doc, indent=2), encoding="utf-8")
        sync_r = bk.sync_project_details_from_profile(ex_app, db_path=app._db_path)
        assert sync_r.get("synced") is True, sync_r
        assert "custom-rover-skill" in (sync_r.get("capabilities") or {}).get("skills", [])
        assert "rover_brief" in (sync_r.get("capabilities") or {}).get("templates", [])
        pr_db = next((p for p in bk.query_projects_db(db_path=app._db_path) if str(p.get("folder_path") or "").lower().rstrip("\\/") == str(ex_app).lower().rstrip("\\/")), None)
        assert pr_db and pr_db.get("scope_description") == "AI-discovered rover firmware + MQTT broker"
        assert int(pr_db.get("is_standalone_app") or 0) == 1

        # Verify Sub-Project creation + nested tree node + Build Standalone .exe button + Remote SCP/tmux MCP tools + Workspace modes
        sub_dir = Path(nptd) / "SubLinuxAdmin"
        sub_form = app._new_project_dialog(initial_dir=str(sub_dir), initial_parent_id=int(pr_db["id"]))
        assert sub_form is not None and sub_form._parent_map.get(sub_form.parent_var.get()) == int(pr_db["id"])
        sub_form.summary_txt.insert("1.0", "Linux server administration sub-project.")
        sub_form._submit(launch_cline=False)
        sub_db = next((p for p in bk.query_projects_db(db_path=app._db_path) if str(p.get("folder_path") or "").lower().rstrip("\\/") == str(sub_dir).lower().rstrip("\\/")), None)
        assert sub_db and int(sub_db.get("parent_project_id") or 0) == int(pr_db["id"])

        app.topic_dir_var.set(str(ex_app))
        app._active_project_id = int(pr_db["id"])
        pe_form = app.show_console_setup_form()
        assert any(m.get("kind") == "subproject" for m in pe_form._node_meta.values())
        assert hasattr(pe_form, "proj_add_sub_btn") and hasattr(pe_form, "proj_build_exe_btn")
        assert str(pe_form.proj_build_exe_btn.cget("state")) == "normal"
        pe_form._trigger_build_standalone_exe()
        assert getattr(app, "_last_standalone_build_req", {}).get("output_dir") == str(ex_app)

        # Verify remote-ops MCP now exposes guarded SCP transfer + shared tmux session bridge
        mcp_names = {t["name"] for t in bk.hrem._remote_mcp_tools_spec()}
        assert {"remote_transfer_file", "remote_tmux_send", "remote_tmux_capture"}.issubset(mcp_names)
        blk_tmux = bk.hrem.tmux_send_command("10.0.0.5", "rm -rf /tmp/x", readonly=True)
        assert blk_tmux["ok"] is False and "guardrail" in blk_tmux["stderr"].lower()
        bad_scp = bk.hrem.transfer_remote_file("127.0.0.1", "a.txt", "/tmp/a.txt")
        assert bad_scp["ok"] is False
        # Verify Project-Type-aware Right Pane options (no XAMPP on Python; XAMPP only on WordPress/PHP if installed; Task Folder + Python REPL work)
        orig_plat = app.platform_var.get()
        try:
            app.platform_var.set("Python")
            app._refresh_split_bar_state()
            py_modes = app._get_available_right_pane_modes()
            assert "XAMPP Shell" not in py_modes and "Python REPL" in py_modes and "Project Folder" in py_modes, py_modes
            app.split_ws_mode_var.set("Python REPL")
            py_argv = app._build_embedded_workspace_cmd(str(ex_app))
            assert py_argv and py_argv[-1] == "-i" and "python" in Path(py_argv[0]).name.lower(), py_argv
            app.platform_var.set("WordPress & Websites")
            app._refresh_split_bar_state()
            wp_modes = app._get_available_right_pane_modes()
            assert "Python REPL" not in wp_modes, wp_modes
            assert ("XAMPP Shell" in wp_modes) == app._has_xampp_installed(), wp_modes
            app.split_ws_mode_var.set("XAMPP Shell")
            x_argv = app._build_embedded_workspace_cmd(str(ex_app))
            assert x_argv and any("xampp" in a.lower() for a in x_argv)
            app.split_ws_mode_var.set("Cline Only")
            app._on_workspace_mode_changed()
        finally:
            app.platform_var.set(orig_plat)
            app._refresh_split_bar_state()

    return "Folder-first Open Project, New Project AI Onboarding, Multi-Type Task, GitHub Sync/Audit & zero-rebuild strip verified"


def test_13_inline_enhancements_under_details_workflow(app: hub.DevSysAdminHubApp) -> str:
    orig_dir = app.topic_dir_var.get()
    orig_mode = app.mode_var.get()
    try:
        with tempfile.TemporaryDirectory(prefix="t13_enh_ui_") as td:
            pdir = Path(td) / "EnhParentProj"
            pdir.mkdir(parents=True)
            proj.create_project(str(pdir), "IT Services", project_name="EnhParentProj")
            bk.upsert_project_db(str(pdir), title="EnhParentProj", platform="IT Services", db_path=app._db_path)
            bk.upsert_task_db(str(pdir), str(pdir / "Tasks" / "FixRDP"), title="Fix RDP Port", db_path=app._db_path)
            app.topic_dir_var.set(str(pdir))
            app._set_cline_mode("Act", send_key=False)
            sf = app.show_console_setup_form()
            app.update_idletasks()
            # Merged form: no duplicate bottom Enhancements panel; uniform 4 buttons (Add Folder, Verify/Save, Mark Closed, Send to Cline) & dynamic card caption!
            assert sf.enhancements_panel is None
            assert len(sf.task_action_btn_wraps) == 5
            btn_dims = {(int(w.cget("width")), int(w.cget("height")), bool(w.pack_propagate())) for w in sf.task_action_btn_wraps}
            assert len(btn_dims) == 1, f"Action buttons must be uniform fixed non-stretching size: {btn_dims}"
            t_fnt = sf._btn_font()
            for w_t in sf.task_action_btn_wraps:
                ch_b = w_t.winfo_children()[0]
                assert int(w_t.cget("width")) >= t_fnt.measure(str(ch_b.cget("text"))) + sf._spx(16), (ch_b.cget("text"), w_t.cget("width"))
            assert str(sf.send_to_cline_btn.cget("text")) == "Send to Cline"
            assert "10" in str(sf.task_parent_lbl.cget("font")) and int(sf.task_desc_txt.cget("height")) == 3

            # Create an Error Report attached under existing Task 'Fix RDP Port' -> must appear under that Task in hierarchy tree!
            task_node = next((k for k, v in sf._node_meta.items() if v.get("kind") == "task"), None)
            assert task_node is not None
            sf.select_node(task_node)
            assert str(sf._task_card.cget("text")) == "Task Details"
            sf._add_task_to_selected("Error Report")
            assert sf.t_type_v.get() == "Error Report" and str(sf._task_card.cget("text")) == "Error Details"
            sf.t_prio_v.set("High")
            sf.tt_v.set("RDP Port Timeout Bug")
            sf.task_desc_txt.insert("1.0", "Repro steps for RDP timeout error.")
            sf.task_notes_txt.insert("1.0", "Check firewall rule on port 3389.")
            assert sf._verify_save_task() is True
            err_uid = sf._active_task_uid
            assert err_uid and sf.hierarchy_tree.parent(err_uid) == task_node
            assert "Error: " in str(sf.hierarchy_tree.item(err_uid, "text")) and " - RDP Port Timeout Bug" in str(sf.hierarchy_tree.item(err_uid, "text"))

            # Regression check: changing Task dropdowns (Status, Priority, Item Type, Application Area, UI Element, Template)
            # MUST persist across full Tk event-loop ticks (queued <<TreeviewSelect>> must NEVER revert unsaved edits!)
            sf.select_node(task_node)
            app.update()
            sf.t_status_v.set("In Progress")
            sf.task_status_cb.event_generate("<<ComboboxSelected>>")
            app.update()
            assert sf.t_status_v.get() == "In Progress", f"Status reverted after Tk idle tick: {sf.t_status_v.get()}"
            sf.t_prio_v.set("High")
            sf.task_prio_cb.event_generate("<<ComboboxSelected>>")
            app.update()
            assert sf.t_prio_v.get() == "High", f"Priority reverted: {sf.t_prio_v.get()}"
            sf.t_type_v.set("Enhancement Request")
            sf.task_type_cb.event_generate("<<ComboboxSelected>>")
            app.update()
            assert sf.t_type_v.get() == "Enhancement Request" and str(sf._task_card.cget("text")) == "Enhancement Details"
            first_area = next(a for a in sf.task_area_cb["values"] if a)
            sf.t_area_v.set(first_area)
            sf.task_area_cb.event_generate("<<ComboboxSelected>>")
            app.update()
            assert sf.t_area_v.get() == first_area and sf.t_elem_v.get() in sf.task_elem_cb["values"]
            # Clearing Application Area also clears UI Element cleanly
            sf.t_area_v.set("")
            sf.task_area_cb.event_generate("<<ComboboxSelected>>")
            app.update()
            assert sf.t_area_v.get() == "" and sf.t_elem_v.get() == ""
            # Save the updated Status ('Failed' replacing 'Blocked', plus 'Scheduled') / Priority / Item Type -> must reload cleanly
            assert "Blocked" not in list(sf.task_status_cb["values"])
            assert "Failed" in list(sf.task_status_cb["values"]) and "Scheduled" in list(sf.task_status_cb["values"])
            sf.t_type_v.set("Task")
            sf.task_type_cb.event_generate("<<ComboboxSelected>>")
            sf.t_status_v.set("Failed")
            sf.task_status_cb.event_generate("<<ComboboxSelected>>")
            app.update()
            assert sf._verify_save_task() is True
            app.update()
            sf.select_node("project")
            app.update()
            sf.select_node(task_node)
            app.update()
            assert sf.t_status_v.get() == "Failed" and sf.t_prio_v.get() == "High" and sf.t_type_v.get() == "Task", (
                sf.t_status_v.get(), sf.t_prio_v.get(), sf.t_type_v.get()
            )
            # Scheduled vs. One-Off Task split: Scheduled Tasks appear in a separate 'Scheduled Tasks' tree sub-group!
            sf.select_node("project")
            sf._add_task_to_selected("Task")
            assert sf.t_sched_type_v.get() == "One-Off" and (not bool(sf._task_sched_opts.winfo_manager()))
            sf.tt_v.set("Nightly Health Check")
            sf.t_sched_type_v.set("Scheduled")
            sf._sync_task_schedule_row(auto_status=True)
            assert bool(sf._task_sched_opts.winfo_manager()) and sf.t_status_v.get() == "Scheduled"
            sf.t_sched_cad_v.set("Daily")
            sf.t_sched_time_v.set("02:00")
            assert sf._verify_save_task() is True
            assert sf.hierarchy_tree.exists("scheduled_tasks"), f"Missing 'Scheduled Tasks' sub-group: {sf.hierarchy_tree.get_children('project')}"
            sched_children = list(sf.hierarchy_tree.get_children("scheduled_tasks"))
            assert len(sched_children) == 1 and "Nightly Health Check" in sf.hierarchy_tree.item(sched_children[0], "text")
            assert "Daily" in str(sf.hierarchy_tree.item(sched_children[0], "values")[0])
            sf.select_node("scheduled_tasks")
            sf._add_task_to_selected("Task")
            assert sf.t_sched_type_v.get() == "Scheduled" and sf.t_status_v.get() == "Scheduled"
            persisted_sched = [
                t for p_r in db.query_projects_and_tasks(db_path=app._db_path)
                for t in (p_r.get("tasks") or [])
                if t.get("title") == "Nightly Health Check"
            ]
            assert persisted_sched and persisted_sched[0]["schedule_type"] == "scheduled" and persisted_sched[0]["schedule_cadence"] == "Daily" and persisted_sched[0]["schedule_time"] == "02:00", persisted_sched
            # Mark Closed & Reopen auto-stamps / clears Closed date
            sf.select_node(err_uid)
            app.update()
            assert sf._toggle_task_closed() is True
            assert sf.t_status_v.get() == "Closed" and "Closed: —" not in sf.t_dates_v.get()
            assert sf._toggle_task_closed() is True
            assert sf.t_status_v.get() == "Open" and "Closed: —" in sf.t_dates_v.get()

            # Create an Enhancement Request under Workspace -> must appear under 'workspace' in hierarchy tree!
            sf.select_node("workspace")
            sf._add_task_to_selected("Enhancement Request")
            assert str(sf._task_card.cget("text")) == "Enhancement Details"
            sf.tt_v.set("Add Auto-Reconnect Toggle")
            sf.task_desc_txt.insert("1.0", "Add automatic reconnect option for RDP workspace.")
            assert sf._verify_save_task() is True
            enh_uid = sf._active_task_uid
            assert enh_uid and sf.hierarchy_tree.parent(enh_uid) == "workspace"
            assert "Enhancement: " in str(sf.hierarchy_tree.item(enh_uid, "text")) and " - Add Auto-Reconnect Toggle" in str(sf.hierarchy_tree.item(enh_uid, "text"))

            # Clicking 'Send to Cline' must export BOTH .md + .json, enable Plan mode, switch to Cline view & auto-dispatch prompt!
            res = sf._send_active_task_to_cline()
            assert res and Path(res["md_path"]).is_file() and Path(res["json_path"]).is_file(), res
            md_txt = Path(res["md_path"]).read_text(encoding="utf-8")
            j_doc = json.loads(Path(res["json_path"]).read_text(encoding="utf-8"))
            assert "Add Auto-Reconnect Toggle" in md_txt and "Plan" in md_txt and j_doc["mode"] == "Plan"
            assert j_doc["item_type"] == "Enhancement Request"
            assert app.mode_var.get() == "Plan" and app.cline_mode_act_var.get() is False
            assert getattr(app, "_cline_gate_frame", None) is None
            sent_p = str(getattr(app.cline_embed, "_last_sent_prompt", "") or "")
            assert "cline_request.md" in sent_p and "Plan mode" in sent_p, sent_p
    finally:
        app.topic_dir_var.set(orig_dir)
        app._set_cline_mode(orig_mode or "Act", send_key=False)
        app._sync_console_view_mode(launch_cline=False)
    return "Merged Task / Error / Enhancement form, tree-view parenting & 'Send to Cline' (Plan mode + .md/.json export) verified"


def test_14_silent_regression_pack(app: hub.DevSysAdminHubApp) -> str:
    snap = {
        "tab_bar": (app.nb is not None),
        "toplevels": sum(1 for w in app.winfo_children() if w.winfo_class() == "Toplevel"),
        "has_inline_enhancements": True,
        "console_order_ok": True,
        "terminology_ok": "IT Services" in bk.PLATFORMS,
    }
    res = reg.run_regression_pack(portable_root=IDE_ROOT, db_path=app._db_path, ui_snapshot=snap)
    fails = [f"{x['id']}: {x['detail']}" for x in res["results"] if x["verdict"] == "Fail"]
    assert not fails, f"Silent regression pack failures: {fails[:5]}"
    return f"Silent regression pack passed: {res['passed']}P/{res['not_sure']}NS/{res['na']}NA/0F (total={res['total']})"


def test_15_cli_smoke_test_gate() -> str:
    import ui_views as hsu

    with tempfile.TemporaryDirectory(prefix="t15_smoke_") as td:
        tmp = Path(td)
        out_f = tmp / "smoke.txt"
        setup_out_f = tmp / "setup_smoke.txt"
        py = Path(hp.find_portable_python(IDE_ROOT))
        r = subprocess.run(
            [str(py), str(BIN_DIR / "app.py"), "--smoke-test", "--smoke-out", str(out_f)],
            capture_output=True, text=True, timeout=25, creationflags=_NO_WIN,
        )
        assert r.returncode == 0 and out_f.is_file(), f"rc={r.returncode} stderr={r.stderr}"
        txt = out_f.read_text(encoding="utf-8").strip()
        assert "SMOKE_OK" in txt and "tab_bar=False" in txt and "templates_ok=True" in txt, txt
        # Verify lightweight Online Setup Wizard (--setup --smoke-test, dependency plan, staging, resumable skip & fault isolation)
        r_s = subprocess.run(
            [str(py), str(BIN_DIR / "app.py"), "--setup", "--smoke-test", "--smoke-out", str(setup_out_f)],
            capture_output=True, text=True, timeout=25, creationflags=_NO_WIN,
        )
        assert r_s.returncode == 0 and setup_out_f.is_file(), f"setup rc={r_s.returncode} stderr={r_s.stderr}"
        stxt = setup_out_f.read_text(encoding="utf-8").strip()
        assert "SETUP_SMOKE_OK" in stxt and "items=" in stxt, stxt
        plan = hsu.resolve_install_plan(["cline", "portable_llm"])
        assert plan == ["thonny", "nodejs", "cline", "portable_llm"], plan
        inst_root = tmp / "PortableInstall"
        called: list[str] = []
        def _mock_install(item, root, _log):
            iid = item["id"]
            called.append(iid)
            if iid == "git":
                raise RuntimeError("simulated network glitch")
            rel = item.get("portable_rel")
            if rel:
                p = (root / rel) if iid == "portable_llm" else (root / "Software" / rel)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("ok", encoding="utf-8")
            return True
        res1 = hsu.run_setup_install(inst_root, ["nodejs", "git", "cline"], log=lambda _m: None, installer_fn=_mock_install, protect_existing=False)
        assert (inst_root / "Data" / "hub.db").is_file() and (inst_root / "Data" / "mcp_docs_registry.json").is_file()
        assert (inst_root / ".portable_install").is_file() and (inst_root / "Templates" / "_Common").is_dir()
        assert (inst_root / "Scripts" / "AI_Primer_Agent.bat").is_file() and (inst_root / "QUICKSTART.txt").is_file()
        assert (inst_root / "Software" / "Cline" / "data" / "settings" / "cline_mcp_settings.json").is_file()
        assert "git" in res1["failed"] and "nodejs" in res1["installed"] and "cline" in res1["installed"], res1
        # Verify zero-hardcode hardware-tier classifier, multi-shard GGUF grouping, live scoring & user-chosen local/URL models
        import llm as pllm
        t_mac24 = pllm.classify_hardware_tier({"os": "Darwin", "ram_total_gb": 24, "vram_total_gb": 0, "gpu_name": "Apple M4"})
        t_hyb64 = pllm.classify_hardware_tier({"os": "Windows", "ram_total_gb": 64, "vram_total_gb": 16, "gpu_name": "AMD Radeon RX 9070 XT"})
        assert t_mac24["is_unified"] and t_mac24["hard_max_gb"] <= 18.0, t_mac24
        assert (not t_hyb64["is_unified"]) and t_hyb64["hard_max_gb"] >= 40.0 and t_hyb64["prefer_moe"], t_hyb64
        cand_35b = {"repo": "unsloth/Qwen4-35B-A3B-GGUF", "filename": "Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf", "tier": "UD-Q4_K_M", "size_gb": 35.18, "downloads": 40000000, "trending": 90}
        cand_24b = {"repo": "unsloth/Devstral-Small-2-24B-Instruct-2512-GGUF", "filename": "Devstral-Small-2-24B-Instruct-2512-Q4_K_M.gguf", "tier": "Q4_K_M", "size_gb": 14.33, "downloads": 200000, "trending": 40}
        assert pllm._score_live_model_for_tier(cand_35b, t_mac24) < 0 and pllm._score_live_model_for_tier(cand_24b, t_mac24) > 50
        assert pllm._score_live_model_for_tier(cand_35b, t_hyb64) > pllm._score_live_model_for_tier(cand_24b, t_hyb64)
        # Verify user can specify their own local .gguf (including sharded pair) or direct URL
        user_src = tmp / "my_custom_model.gguf"
        user_src.write_bytes(b"GGUF_FAKE_DATA")
        u_ent = pllm.resolve_user_gguf_input(str(user_src))
        assert u_ent["source"] == "local_file" and u_ent["filename"] == "my_custom_model.gguf", u_ent
        imp = pllm.import_local_gguf_model(u_ent["local_path"], inst_root)
        assert imp.is_file() and imp.parent == pllm.models_dir(inst_root).resolve()
        u_url = pllm.resolve_user_gguf_input("https://example.com/models/custom-7b-q4.gguf")
        assert u_url["source"] == "direct_url" and u_url["filename"] == "custom-7b-q4.gguf", u_url
        # Resume run skips already-installed nodejs & cline cleanly
        called.clear()
        res2 = hsu.run_setup_install(inst_root, ["nodejs", "cline"], log=lambda _m: None, installer_fn=_mock_install)
        assert res2["ok"] is True and called == [] and set(res2["skipped"]) == {"nodejs", "cline"}, (called, res2)

        # Verify unified single-EXE first-run checks: Project Type -> Target Project Folder -> auto Core & 3rd-Party software!
        for _gtitle, _gitems in hsu.SETUP_GROUPS:
            _lbls = [x[1].lower() for x in _gitems]
            assert _lbls == sorted(_lbls), f"Setup group not sorted alphabetically: {_gtitle} -> {_lbls}"
        wp_ids = hsu.components_for_project_type("WordPress & Websites")
        assert {"thonny", "nodejs", "git", "github_cli", "cline", "xampp", "wp_cli", "xdebug_mcp", "chrome_devtools_mcp"}.issubset(set(wp_ids)), wp_ids
        assert "excel_cli" not in wp_ids
        vba_ids = hsu.components_for_project_type("Excel VBA")
        assert {"thonny", "nodejs", "git", "github_cli", "cline", "excel_cli"}.issubset(set(vba_ids)) and "xampp" not in vba_ids, vba_ids
        py_ids = hsu.components_for_project_type("Python")
        assert {"thonny", "nodejs", "git", "github_cli", "cline", "mcp_debugger"}.issubset(set(py_ids)) and "xampp" not in py_ids, py_ids
        it_no_ssh = hsu.components_for_project_type("IT Services", has_system_ssh=False)
        it_has_ssh = hsu.components_for_project_type("IT Services", has_system_ssh=True)
        assert "openssh" in it_no_ssh and "openssh" not in it_has_ssh, (it_no_ssh, it_has_ssh)

        # Verify unified Target Project Folder installs everything into the user's chosen Project Folder (NEVER Downloads!)
        dl_sim = tmp / "SimulatedDownloads"
        dl_sim.mkdir(parents=True, exist_ok=True)
        _wiz_sz = hsu.SetupWizardApp(initial_dir=str(dl_sim), detect_system_software=False, start_hidden=True)
        try:
            import workspace as _hp_su
            assert _wiz_sz.dir_var is _wiz_sz.project_dir_var, "dir_var and project_dir_var must be unified so installs target Project Folder"
            clean_proj_target = tmp / "CleanAppRoot"
            clean_proj_target.mkdir(parents=True, exist_ok=True)
            _wiz_sz.project_dir_var.set(str(clean_proj_target))
            assert _wiz_sz.dir_var.get() == str(clean_proj_target)
            assert not (dl_sim / "Software").exists() and not (dl_sim / "Data").exists()
            _mw, _mh = _wiz_sz._fit_minsize
            assert _mw >= _wiz_sz._scroll_body.winfo_reqwidth() and _mw >= 1000 and _mh >= 760, (_mw, _mh, _wiz_sz._scroll_body.winfo_reqwidth(), _wiz_sz._scroll_body.winfo_reqheight())
            # Verify First-Run Setup progress bar moving indicator is styled blue & _apply_fit_minsize has zero side effects
            assert str(_wiz_sz.progress.cget("style")) == hsu.PROGRESS_BAR_STYLE
            _pb_bg = str(hsu.ttk.Style(_wiz_sz).lookup(hsu.PROGRESS_BAR_STYLE, "background") or "").lower()
            assert _pb_bg == hsu.PROGRESS_BAR_BLUE.lower(), f"Expected blue progress bar, got: {_pb_bg!r}"
            assert _wiz_sz._measuring_layout is False
            assert _wiz_sz._chk_vars["portable_llm"].get() is False, "_apply_fit_minsize must not side-effect-check portable_llm!"
            # Same high-level Project Type + 'All Services' + '+' custom type + Project Focus Areas as Project Explorer (NO superfluous Portable App Folder row)!
            assert list(_wiz_sz.project_type_cb["values"])[:3] == list(_hp_su.HIGH_LEVEL_PROJECT_TYPES), list(_wiz_sz.project_type_cb["values"])
            assert "All Services" in list(_wiz_sz.project_type_cb["values"])
            assert "Python" not in list(_wiz_sz.project_type_cb["values"])
            all_svc_ids = set(hsu.components_for_project_type("All Services", has_system_ssh=False))
            assert {"thonny", "nodejs", "git", "github_cli", "cline", "xampp", "wp_cli", "xdebug_mcp", "chrome_devtools_mcp", "mcp_debugger", "excel_cli", "openssh"}.issubset(all_svc_ids), all_svc_ids
            _wiz_sz.apply_project_type("All Services")
            assert _wiz_sz.project_type_var.get() == "All Services"
            assert set(_wiz_sz.get_selected_subcategories()) == set(_hp_su.HIGH_LEVEL_PROJECT_TYPES)
            assert {"xampp", "wp_cli", "xdebug_mcp", "chrome_devtools_mcp", "mcp_debugger", "excel_cli"}.issubset(set(_wiz_sz.get_selected_ids()))
            assert hasattr(_wiz_sz, "proj_add_type_btn") and str(_wiz_sz.proj_add_type_btn.cget("text")) == "+"
            assert int(_wiz_sz.project_type_cb.master.grid_info()["row"]) == 0
            assert int(_wiz_sz._proj_subcats_frame.grid_info()["row"]) == 1
            assert int(_wiz_sz.project_dir_ent.grid_info()["row"]) == 2
            s1_lbls = [str(w.cget("text")) for w in _wiz_sz._s1_top_frame.winfo_children() if w.winfo_class() == "TLabel"]
            assert len(s1_lbls) == 3 and all("portable app" not in s.lower() for s in s1_lbls), s1_lbls
            # Switching Project Type + toggling Focus Areas dynamically updates Core & 3rd-Party software!
            _wiz_sz.apply_project_type("WordPress & Websites")
            sel_wp = set(_wiz_sz.get_selected_ids())
            assert {"cline", "git", "github_cli", "nodejs", "thonny", "xampp", "wp_cli", "xdebug_mcp", "chrome_devtools_mcp"}.issubset(sel_wp), sel_wp
            assert "WordPress & Websites" in _wiz_sz.ptype_summary_var.get() and "XAMPP" in _wiz_sz.ptype_summary_var.get()
            _wiz_sz.apply_project_type("Software Application", subcategories=["Excel VBA & Office Automation"])
            assert _wiz_sz.project_type_var.get() == "Software Application"
            assert _wiz_sz.get_selected_subcategories() == ["Excel VBA & Office Automation"]
            sel_vba = set(_wiz_sz.get_selected_ids())
            assert "excel_cli" in sel_vba and "xampp" not in sel_vba, sel_vba
            # Automatic existing-software protection across ALL Project Types (e.g. existing WordPress/XAMPP + ExcelCLI folders!)
            ex_wp_dir = tmp / "ExistingWPWorkstation"
            (ex_wp_dir / "xampp" / "apache" / "bin").mkdir(parents=True, exist_ok=True)
            (ex_wp_dir / "xampp" / "php").mkdir(parents=True, exist_ok=True)
            (ex_wp_dir / "xampp" / "wp-cli").mkdir(parents=True, exist_ok=True)
            (ex_wp_dir / "xampp" / "apache" / "bin" / "httpd.exe").write_bytes(b"MZ")
            (ex_wp_dir / "xampp" / "php" / "php.exe").write_bytes(b"MZ")
            (ex_wp_dir / "xampp" / "wp-cli" / "wp.bat").write_text("@echo off\n", encoding="utf-8")
            (ex_wp_dir / ".clinerules").write_text("# EXISTING USER WP RULES — DO NOT OVERWRITE\n", encoding="utf-8")
            (ex_wp_dir / "wp-config.php").write_text("<?php // EXISTING WP CONFIG\n", encoding="utf-8")
            _wiz_sz.project_dir_var.set(str(ex_wp_dir))
            _wiz_sz.apply_project_type("WordPress & Websites")
            sel_wp_ex = set(_wiz_sz.get_selected_ids())
            # Found software MUST remain checked [x] AND read-only (disabled) so the user cannot unselect it via the form!
            assert "xampp" in sel_wp_ex and "wp_cli" in sel_wp_ex, f"Found XAMPP/WP-CLI must stay checked [x]: {sel_wp_ex}"
            assert str(_wiz_sz._chk_widgets["xampp"].cget("state")) == "disabled"
            assert str(_wiz_sz._chk_widgets["wp_cli"].cget("state")) == "disabled"
            assert str(_wiz_sz._chk_widgets["cline"].cget("state")) == "normal"
            assert str(_wiz_sz._state_lbls["xampp"].cget("text")) == "Found (Project)"
            assert str(_wiz_sz._state_lbls["wp_cli"].cget("text")) == "Found (Project)"
            assert "Preserving existing" in _wiz_sz.ptype_summary_var.get() and "XAMPP" in _wiz_sz.ptype_summary_var.get()
            assert "xampp" not in hsu.resolve_install_plan(["wp_cli"], skip_ids={"xampp"})
            ex_map_wp = hsu.detect_existing_software(ex_wp_dir, project_dir=ex_wp_dir, include_system=False)
            conf_clean = hsu.build_install_confirmation_summary(
                list(sel_wp_ex), ex_map_wp, project_type="WordPress & Websites", project_dir=ex_wp_dir,
                required_ids=hsu.components_for_project_type("WordPress & Websites"),
            )
            assert any(r["id"] == "xampp" for r in conf_clean["reusing"]) and "xampp" not in conf_clean["plan"], conf_clean
            assert "will NOT be overwritten" in conf_clean["message"]
            # Already-installed software MUST NOT be overwritten, EXCEPT where an upstream update is available for a portable tool!
            called_prot: list[str] = []
            res_prot = hsu.run_setup_install(
                ex_wp_dir, ["xampp", "wp_cli", "cline"],
                log=lambda _m: None,
                installer_fn=lambda it, _r, _l: (called_prot.append(it["id"]), True)[1],
                project_dir=ex_wp_dir,
                protect_existing=True,
            )
            assert "xampp" not in called_prot and "wp_cli" not in called_prot and "xampp" in res_prot["skipped"], (called_prot, res_prot)
            # Simulate already-installed portable Cline: skipped when up to date, updated ONLY when in update_available_ids!
            (ex_wp_dir / "Software" / "Cline").mkdir(parents=True, exist_ok=True)
            (ex_wp_dir / "Software" / "Cline" / "cline.cmd").write_text("v1", encoding="utf-8")
            called_upd: list[str] = []
            hsu.run_setup_install(
                ex_wp_dir, ["cline"], log=lambda _m: None,
                installer_fn=lambda it, _r, _l: (called_upd.append(it["id"]), True)[1],
                project_dir=ex_wp_dir, protect_existing=True,
            )
            assert "cline" not in called_upd, "Up-to-date portable Cline must NOT be overwritten!"
            hsu.run_setup_install(
                ex_wp_dir, ["cline"], log=lambda _m: None,
                installer_fn=lambda it, _r, _l: (called_upd.append(it["id"]), True)[1],
                project_dir=ex_wp_dir, protect_existing=True, update_available_ids={"cline"},
            )
            assert "cline" in called_upd, "Portable Cline MUST update when an update is available!"
            # Non-destructive project onboarding preserves existing .clinerules & wp-config.php byte-for-byte & records detected_tools!
            hsu.finalize_default_root_project(
                ex_wp_dir, log=lambda _m: None,
                project_type="WordPress & Websites", project_dir=ex_wp_dir,
                detected_tools={"xampp": {"scope": "project", "path": str(ex_wp_dir / "xampp")}},
            )
            assert "EXISTING USER WP RULES" in (ex_wp_dir / ".clinerules").read_text(encoding="utf-8")
            assert "EXISTING WP CONFIG" in (ex_wp_dir / "wp-config.php").read_text(encoding="utf-8")
            # Software Application (Excel VBA) existing ExcelCLI stays checked [x] & read-only too
            ex_vba_dir = tmp / "ExistingVBAProj"
            (ex_vba_dir / "ExcelCLI").mkdir(parents=True, exist_ok=True)
            (ex_vba_dir / "ExcelCLI" / "excelcli.exe").write_bytes(b"MZ")
            _wiz_sz.project_dir_var.set(str(ex_vba_dir))
            _wiz_sz.apply_project_type("Software Application", subcategories=["Excel VBA & Office Automation"])
            assert "excel_cli" in _wiz_sz.get_selected_ids()
            assert str(_wiz_sz._chk_widgets["excel_cli"].cget("state")) == "disabled"
            assert str(_wiz_sz._state_lbls["excel_cli"].cget("text")) == "Found (Project)"
            # Adding a custom high-level Project Type via '+' matches Project Explorer
            assert _wiz_sz._add_custom_project_type("IoT & Automation") == "IoT & Automation"
            assert "IoT & Automation" in list(_wiz_sz.project_type_cb["values"]) and _wiz_sz.project_type_var.get() == "IoT & Automation"
            # Verify 'Use Existing LocalLLM' option is positioned BEFORE 'Deploy LocalLLM & Download' + NO vertical scrollbar + Step 1 -> Step 2 -> Launch gating!
            assert _wiz_sz._scroll_cv is None, "Main Step 1/Step 2 area must NOT have a vertical scrollbar"
            radio_lbls = [str(w.cget("text")) for w in _wiz_sz._llm_mode_row.pack_slaves()]
            idx_ex_l = next(i for i, t in enumerate(radio_lbls) if "use existing localllm" in t.lower())
            idx_dep_l = next(i for i, t in enumerate(radio_lbls) if "deploy localllm" in t.lower())
            assert idx_ex_l < idx_dep_l, radio_lbls
            assert str(_wiz_sz.launch_btn.cget("text")) == "Launch AI Primer Agent"
            # Before Step 1 is complete -> Step 2 & Launch MUST both be disabled!
            assert str(_wiz_sz.step2_apply_btn.cget("state")) == "disabled"
            assert str(_wiz_sz.launch_btn.cget("state")) == "disabled"
            # Verify selecting an existing LocalLLM folder configures app pointer + LLM 1 + skips redundant LocalLLM install!
            ext_llm_root = tmp / "ExternalShared" / "LocalLLM"
            (ext_llm_root / "llama").mkdir(parents=True, exist_ok=True)
            (ext_llm_root / "models").mkdir(parents=True, exist_ok=True)
            (ext_llm_root / "llama" / ("llama-server.exe" if sys.platform == "win32" else "llama-server")).write_bytes(b"MZ")
            (ext_llm_root / "models" / "Qwen4-Test-Q4_K_M.gguf").write_bytes(b"GGUF_TEST")
            assert pllm.inspect_existing_local_llm_dir(tmp / "EmptyDir")["ok"] is False
            assert pllm.inspect_existing_local_llm_dir(ext_llm_root.parent)["ok"] is True
            app_ptr_root = tmp / "AppUsingExternalLocalLLM"
            app_ptr_root.mkdir(parents=True, exist_ok=True)
            _wiz_sz.dir_var.set(str(app_ptr_root))
            res_ex = _wiz_sz.apply_existing_local_llm_folder(ext_llm_root.parent)
            assert res_ex["ok"] is True and Path(res_ex["local_llm_dir"]).resolve() == ext_llm_root.resolve(), res_ex
            assert pllm.portable_llm_dir(app_ptr_root).resolve() == ext_llm_root.resolve()
            assert pllm.llama_server_exe(app_ptr_root).is_file()
            assert len(pllm.list_downloaded_models(app_ptr_root)) == 1
            assert _wiz_sz._chk_vars["portable_llm"].get() is True and str(_wiz_sz._chk_widgets["portable_llm"].cget("state")) == "disabled"
            s1_ex, _k_ex, err_ex = _wiz_sz.build_llm1_config()
            assert not err_ex and s1_ex is not None and s1_ex["tier"] == "Local" and "Qwen4-Test-Q4_K_M" in s1_ex["model"], (s1_ex, err_ex)
            # Once Step 1 core tools exist -> Step 2 unlocks (while Launch stays disabled until Step 2 completes)!
            (app_ptr_root / "Software" / "Thonny").mkdir(parents=True, exist_ok=True)
            (app_ptr_root / "Software" / "Thonny" / "python.exe").write_text("ok", encoding="utf-8")
            (app_ptr_root / "Software" / "NodeJS").mkdir(parents=True, exist_ok=True)
            (app_ptr_root / "Software" / "NodeJS" / "node.exe").write_text("ok", encoding="utf-8")
            (app_ptr_root / "Software" / "Cline").mkdir(parents=True, exist_ok=True)
            (app_ptr_root / "Software" / "Cline" / "cline.cmd").write_text("ok", encoding="utf-8")
            _wiz_sz._sync_step_gating()
            assert str(_wiz_sz.step2_apply_btn.cget("state")) == "normal"
            assert str(_wiz_sz.launch_btn.cget("state")) == "disabled"
            # Step 3 visibility & progressive gating: hidden when 'All Services' is selected, shown for specific Project Types!
            _wiz_sz.apply_project_type("All Services")
            assert not _wiz_sz._step3_frame.winfo_manager(), "Step 3 must be hidden when 'All Services' is selected!"
            assert _wiz_sz._apply_step2_llm() is True
            assert _wiz_sz._step2_complete is True
            assert str(_wiz_sz.launch_btn.cget("state")) == "normal", "Launch must unlock right after Step 2 for All Services!"
            # Switching to a specific Project Type (WordPress & Websites) shows Step 3 & requires Save or Skip before Launch!
            _wiz_sz.apply_project_type("WordPress & Websites")
            assert bool(_wiz_sz._step3_frame.winfo_manager()) and bool(_wiz_sz._s3_wp_f.winfo_manager())
            assert not _wiz_sz._s3_it_f.winfo_manager() and not _wiz_sz._s3_dev_f.winfo_manager()
            assert str(_wiz_sz.step3_save_btn.cget("state")) == "normal" and str(_wiz_sz.step3_skip_btn.cget("state")) == "normal"
            assert str(_wiz_sz.launch_btn.cget("state")) == "disabled", "Launch must wait for Step 3 Save or Skip!"
            # Fill WordPress access config (Web Server URL, Source Folder, WP Admin, Novamira token, LAMP DB) & save
            wp_src_sim = app_ptr_root / "WebSites"
            wp_src_sim.mkdir(parents=True, exist_ok=True)
            _wiz_sz.s3_wp_url_var.set("http://localhost:8088/")
            _wiz_sz.s3_wp_src_var.set(str(wp_src_sim))
            _wiz_sz.s3_wp_user_var.set("wp_admin_demo")
            _wiz_sz.s3_wp_pw_var.set("WpSecret#991")
            _wiz_sz.s3_wp_nm_var.set("nm_tok_secret_42")
            _wiz_sz.s3_wp_db_hp_var.set("127.0.0.1:3306")
            _wiz_sz.s3_wp_db_name_var.set("client_wp_db")
            _wiz_sz.s3_wp_db_user_var.set("root")
            _wiz_sz.s3_wp_db_pw_var.set("DbSecret#772")
            _wiz_sz._apply_step3_access()
            assert _wiz_sz._step3_complete is True and str(_wiz_sz.launch_btn.cget("state")) == "normal"
            # Verify AI_Primer_Agent.lnk is created ONLY after all first-time setup/config tasks complete successfully
            assert (Path(inst_root) / "AI_Primer_Agent.lnk").is_file(), "First-time setup completion must create AI_Primer_Agent.lnk alongside AI_Primer_Agent.exe!"
            # Verify metadata in hub.db, ALL secrets encrypted in DPAPI vault, and ZERO plaintext secret leaks in hub.db!
            import storage as _hdb_s3, storage as _hv_s3
            s3_db_path = app_ptr_root / "Data" / "hub.db"
            s3_vault_path = app_ptr_root / "Data" / "vault.dpapi"
            s3_meta = json.loads(_hdb_s3.get_kv("project_access_config_json", db_path=s3_db_path) or "{}")
            assert s3_meta.get("site_url") == "http://localhost:8088/" and s3_meta.get("db_name") == "client_wp_db"
            assert s3_meta.get("has_wp_password") is True and s3_meta.get("has_db_password") is True and s3_meta.get("has_novamira_token") is True
            db_bytes = s3_db_path.read_bytes()
            for leak in (b"WpSecret#991", b"DbSecret#772", b"nm_tok_secret_42"):
                assert leak not in db_bytes, f"Plaintext secret leaked into hub.db: {leak!r}"
            assert _hv_s3.get_target_credential("localhost", 8088, "wordpress_admin", vault_path=s3_vault_path).get("password") == "WpSecret#991"
            assert _hv_s3.get_target_credential("127.0.0.1", 3306, "mysql", vault_path=s3_vault_path).get("password") == "DbSecret#772"
            assert _hv_s3.get_api_key("novamira_token", vault_path=s3_vault_path) == "nm_tok_secret_42"
            # Verify automatic Step 3 discovery from Apache/XAMPP (httpd.conf, my.ini, php.ini, wp-config.php, Novamira) & Nginx!
            import workspace as _had
            mock_xampp_proj = tmp / "AutoDetectXamppProj"
            (mock_xampp_proj / "xampp" / "apache" / "conf").mkdir(parents=True, exist_ok=True)
            (mock_xampp_proj / "xampp" / "mysql" / "bin").mkdir(parents=True, exist_ok=True)
            (mock_xampp_proj / "xampp" / "php").mkdir(parents=True, exist_ok=True)
            mock_ht = mock_xampp_proj / "xampp" / "htdocs"
            (mock_ht / "myblog" / "wp-content" / "plugins" / "novamira").mkdir(parents=True, exist_ok=True)
            (mock_xampp_proj / "xampp" / "apache" / "conf" / "httpd.conf").write_text(
                f'Listen 8001\nServerName localhost:8001\nDocumentRoot "{mock_ht.as_posix()}"\n', encoding="utf-8",
            )
            (mock_xampp_proj / "xampp" / "mysql" / "bin" / "my.ini").write_text("[mysqld]\nport=3307\n", encoding="utf-8")
            (mock_xampp_proj / "xampp" / "php" / "php.ini").write_text("mysqli.default_user = wp_php_user\n", encoding="utf-8")
            (mock_ht / "myblog" / "wp-config.php").write_text(
                "<?php\ndefine('DB_NAME', 'auto_wp_db');\ndefine('DB_USER', 'wp_auto_user');\ndefine('DB_PASSWORD', 'WpAuto#123');\ndefine('DB_HOST', 'localhost');\n",
                encoding="utf-8",
            )
            det_x = _had.discover_step3_access_defaults(mock_xampp_proj, "WordPress & Websites", include_system=False)
            assert det_x["site_url"] == "http://localhost:8001/myblog/", det_x
            assert Path(str(det_x["source_folder"])).resolve() == mock_ht.resolve(), det_x
            assert det_x["db_host_port"] == "127.0.0.1:3307" and det_x["db_name"] == "auto_wp_db" and det_x["db_user"] == "wp_auto_user", det_x
            assert det_x["db_password"] == "WpAuto#123" and det_x["novamira_endpoint"] == "http://localhost:8001/myblog/wp-json/novamira/v1", det_x
            # Also verify Nginx config auto-discovery
            mock_ngx = tmp / "AutoDetectNginxProj"
            (mock_ngx / "nginx" / "conf").mkdir(parents=True, exist_ok=True)
            ngx_www = mock_ngx / "www"
            ngx_www.mkdir(parents=True, exist_ok=True)
            (mock_ngx / "nginx" / "conf" / "nginx.conf").write_text(
                f"server {{\n    listen 8085;\n    server_name demo.local;\n    root {ngx_www.as_posix()};\n}}\n", encoding="utf-8",
            )
            det_n = _had.discover_step3_access_defaults(mock_ngx, "WordPress & Websites", include_system=False)
            assert det_n["site_url"] == "http://demo.local:8085/" and Path(str(det_n["source_folder"])).resolve() == ngx_www.resolve(), det_n
            # Verify ONLY LLM 1 is saved/listed after First-Run Setup (NO LLM 2, NO LLM 3!)
            slots_after_setup = _hdb_s3.load_llm_slots(db_path=s3_db_path, seed_defaults=True)
            assert [int(s["slot"]) for s in slots_after_setup] == [1], f"Expected ONLY LLM 1 after First-Run Setup, got: {slots_after_setup}"
            # Verify IT Services & Software Application swap panes cleanly and 'Skip for Now' unlocks Launch
            _wiz_sz.apply_project_type("IT Services")
            assert bool(_wiz_sz._s3_it_f.winfo_manager()) and not _wiz_sz._s3_wp_f.winfo_manager()
            _wiz_sz.apply_project_type("Software Application")
            assert bool(_wiz_sz._s3_dev_f.winfo_manager()) and not _wiz_sz._s3_it_f.winfo_manager()
            assert str(_wiz_sz.launch_btn.cget("state")) == "disabled"
            _wiz_sz._skip_step3()
            assert _wiz_sz._step3_complete is True and str(_wiz_sz.launch_btn.cget("state")) == "normal"
            assert (app_ptr_root / "Data" / "hub.db").is_file() and (app_ptr_root / "Templates").is_dir()
            assert not (dl_sim / "Software").exists() and not (dl_sim / "Data").exists(), "Download folder must stay clean!"
        finally:
            _wiz_sz._on_close()
        import llm as ldisc
        assert hsu.default_install_dir() == hp.get_app_root() and str(hsu.default_install_dir()).lower() != r"c:\ai primer agent"
        assert hsu.needs_first_run_setup(inst_root) is True  # missing thonny + LLM 1
        # Simulate local mock OpenAI-compatible LLM server & verify auto-discovery
        class _MockDisc(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                body = json.dumps({"data": [{"id": "qwen4-local-test"}]}).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        dsrv = ThreadingHTTPServer(("127.0.0.1", 0), _MockDisc)
        threading.Thread(target=dsrv.serve_forever, daemon=True).start()
        try:
            dport = dsrv.server_address[1]
            found_srvs = ldisc.discover_llm_servers(include_lan=False, local_ports_override=((dport, "llama.cpp"),))
            assert len(found_srvs) == 1 and found_srvs[0]["models"] == ["qwen4-local-test"], found_srvs
            probe_ok = ldisc.probe_custom_llm_endpoint(f"127.0.0.1:{dport}")
            assert probe_ok["ok"] and probe_ok["models"] == ["qwen4-local-test"], probe_ok
        finally:
            dsrv.shutdown(); dsrv.server_close()
        # Finalize LLM 1 + default root Project (<inst_root> itself with Software/Data/LocalLLM auto-ignored)
        fin = hsu.finalize_default_root_project(
            inst_root, log=lambda _m: None,
            llm1_cfg={"name": "Local LLM", "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{dport}/v1", "model": "qwen4-local-test"},
        )
        assert fin["llm1"]["slot"] == 1 and fin["llm1"]["model"] == "qwen4-local-test"
        assert (inst_root / "Project.md").is_file() and (inst_root / ".gitignore").is_file() and (inst_root / ".ignore").is_file()
        ign_root = (inst_root / ".clineignore").read_text(encoding="utf-8")
        assert "Software/" in ign_root and "Data/" in ign_root and "LocalLLM/" in ign_root, ign_root
        st_json = json.loads((inst_root / "Data" / "state.json").read_text(encoding="utf-8"))
        assert Path(st_json["last_project_dir"]).resolve() == inst_root.resolve()
        # Also verify choosing a separate Target Project Folder + Project Type + Focus Areas + custom type persists cleanly to hub.db!
        custom_wp_dir = tmp / "MyClientWP"
        fin_wp = hsu.finalize_default_root_project(
            inst_root, log=lambda _m: None,
            project_type="WordPress & Websites",
            project_dir=custom_wp_dir,
            subcategories=["WordPress (Local & Remote — Novamira / WP-CLI)"],
            custom_project_types=["IoT & Automation"],
        )
        assert (custom_wp_dir / "Project.md").is_file() and "WordPress & Websites" in (custom_wp_dir / "Project.md").read_text(encoding="utf-8")
        st_wp = json.loads((inst_root / "Data" / "state.json").read_text(encoding="utf-8"))
        assert Path(st_wp["last_project_dir"]).resolve() == custom_wp_dir.resolve()
        assert st_wp.get("last_topic") == "WordPress & Websites"
        import storage as _hdb_su
        assert "IoT & Automation" in _hdb_su.get_custom_project_types(db_path=inst_root / "Data" / "hub.db")
        wp_rec = next((p for p in bk.query_projects_db(db_path=inst_root / "Data" / "hub.db") if Path(p["folder_path"]).resolve() == custom_wp_dir.resolve()), None)
        assert wp_rec is not None and "WordPress (Local & Remote — Novamira / WP-CLI)" in json.loads(wp_rec.get("subcategories_json") or "[]"), wp_rec
        # Once thonny is also present + LLM 1 saved -> needs_first_run_setup returns False!
        (inst_root / "Software" / "Thonny").mkdir(parents=True, exist_ok=True)
        (inst_root / "Software" / "Thonny" / "python.exe").write_text("ok", encoding="utf-8")
        assert hsu.needs_first_run_setup(inst_root) is False
    return f"CLI --smoke-test & built-in First-Run Setup (root=exec dir, LLM discovery, LLM 1 & default root Project) passed ({txt})"


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Primer Agent Automated Test Suite")
    parser.add_argument("--tier", choices=("all", "unit", "integration", "system"), default="all")
    parser.add_argument("--offline-only", action="store_true")
    parser.add_argument("--profile", action="store_true", help="Profile test suite execution (pyinstrument/cProfile) and save Logs\\test_profile.html")
    args = parser.parse_args()
    suite_prof = None
    if args.profile:
        import hub_test_profiler as _htp_main
        suite_prof = _htp_main.ProfileSession(f"test_dev_hub(tier={args.tier})", enabled=True)
        suite_prof.__enter__()

    unit_tests = [
        ("TEST-01", "unit", test_01_syntax_zero_pro_imports_and_archive),
        ("TEST-02", "unit", test_02_dpapi_vault_sanitized_logger_and_golden_cases),
        ("TEST-03", "unit", test_03_core_6_table_sqlite_schema_and_migration),
        ("TEST-04", "unit", test_04_error_formatting_and_meipass_sanitizer),
    ]
    integ_tests = [
        ("TEST-05", "integration", test_05_isolated_cline_and_global_mode_sync),
        ("TEST-06", "integration", test_06_seven_project_types_it_services_and_templates),
        ("TEST-07", "integration", test_07_core_it_services_ssh_winrm_rdp_and_wordpress),
        ("TEST-08", "integration", test_08_workspaces_multi_type_connectors_and_skills_sync),
        ("TEST-09", "integration", test_09_enhancements_backend_and_cline_regression_export),
        ("TEST-10", "integration", test_10_auto_router_ollama_schema_and_thinking_filter),
    ]
    gui_tests = [
        ("TEST-11", "system", test_11_core_single_window_ui_zero_flicker_and_sliders),
        ("TEST-12", "system", test_12_open_project_wizard_setup_and_multi_type_task),
        ("TEST-13", "system", test_13_inline_enhancements_under_details_workflow),
        ("TEST-14", "integration", test_14_silent_regression_pack),
        ("TEST-15", "system", test_15_cli_smoke_test_gate),
    ]

    selected = []
    for grp in (unit_tests, integ_tests, gui_tests):
        for tid, tier, fn in grp:
            if args.tier == "all" or args.tier == tier:
                selected.append((tid, tier, fn))

    os.environ["AI_PRIMER_TEST_ISOLATION"] = "1"
    print(f"=== AI Primer Agent Automated Test Results (tier={args.tier}) ===")
    passed = failed = 0
    app = None
    tmp_db_dir = None
    gui_fns = {
        test_11_core_single_window_ui_zero_flicker_and_sliders,
        test_12_open_project_wizard_setup_and_multi_type_task,
        test_13_inline_enhancements_under_details_workflow,
        test_14_silent_regression_pack,
    }
    tk_errors: list[str] = []
    try:
        if any(fn in gui_fns for _, _, fn in selected):
            tmp_db_dir = tempfile.TemporaryDirectory(prefix="hub_test_gui_")
            app = hub.DevSysAdminHubApp(start_hidden=True, db_path=Path(tmp_db_dir.name) / "test_hub.db")
            _orig_report = app.report_callback_exception

            def _capture_tk_err(exc, val, tb) -> None:
                tk_errors.append(f"{getattr(exc, '__name__', exc)}: {val}")
                _orig_report(exc, val, tb)

            app.report_callback_exception = _capture_tk_err  # type: ignore[method-assign]
            app.update_idletasks()
        for tid, tier, fn in selected:
            before_errs = len(tk_errors)
            try:
                msg = fn(app) if fn in gui_fns else fn()
                if fn in gui_fns and len(tk_errors) > before_errs:
                    raise AssertionError(f"Unhandled Tkinter callback exception(s): {tk_errors[before_errs:]}")
                print(f"  [PASS] {tid} ({tier}): {msg}")
                passed += 1
            except Exception as ex:
                print(f"  [FAIL] {tid} ({tier}): {type(ex).__name__}: {ex}")
                failed += 1
    finally:
        if app is not None:
            try:
                app.destroy()
            except Exception as ex:
                tk_errors.append(f"destroy:{type(ex).__name__}:{ex}")
        if tmp_db_dir is not None:
            tmp_db_dir.cleanup()

    if tk_errors and failed == 0:
        print(f"  [FAIL] TK-CALLBACK-GATE: {len(tk_errors)} unhandled Tkinter callback error(s): {tk_errors[:3]}")
        failed += 1
    if suite_prof is not None:
        suite_prof.__exit__(None, None, None)
        rep_p = suite_prof.write_html(IDE_ROOT / "Logs" / "test_profile.html")
        print(f"\n=== Execution Profile ({suite_prof.backend}, {suite_prof.elapsed_ms:.0f} ms) ===")
        print(suite_prof.summary_text(18))
        if rep_p is not None:
            print(f"  HTML profile report saved: {rep_p}")
    print(f"=== SUMMARY: {passed}/{passed + failed} passed ({failed} failed) ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

