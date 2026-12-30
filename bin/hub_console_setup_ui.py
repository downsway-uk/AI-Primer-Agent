"""Two-Pane Master-Detail Console Setup Panel for AI Primer Agent.

Left Pane : Project Hierarchy Tree (Workspace -> Services/Folders -> Project -> Folders -> Task -> Folders)
            with context-aware attachment buttons (+ Workspace, + Service, + Folder, + Task, Remove).
Right Pane: Focused single-object editor for the active node on the left, with sequential pane locking
            (LLM -> Workspace -> Project -> Task), enabled (#ffffff) vs. disabled (#dcdcdc) shading,
            per-object Verify / Save, OS-aware & AI-generated templates, and Pro tab shortcuts.
"""

from __future__ import annotations

import datetime as _dt
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, ttk
from typing import Any, Callable

import hub_backend as bk
import hub_chat_ui as _hcui
import hub_playbooks as hpb
import hub_projects as proj

messagebox = _hcui.centered_messagebox

UI_BG = "#f2f2f2"
UI_CARD_BG = "#ffffff"
UI_HDR_BG = "#e6e6e6"
PANE_EN_BG = "#ffffff"
PANE_DIS_BG = "#dcdcdc"
PANE_EN_FG = "#000000"
PANE_DIS_FG = "#666666"
BRAG_HEX = {"green": "#1e7a46", "amber": "#b45309", "red": "#c62828"}
PLATFORMS = tuple(sorted(proj.PLATFORM_TEMPLATE_DIRS.keys(), key=lambda s: s.lower()))
WORK_ITEM_TYPES = ("Task", "Issue", "Error Report", "Enhancement Request")
WORK_ITEM_PRIORITIES = ("High", "Medium", "Low")
WORK_ITEM_STATUSES = ("Open", "Scheduled", "In Progress", "Failed", "Completed", "Closed")
TASK_SCHEDULE_TYPES = ("One-Off", "Scheduled")
TASK_SCHEDULE_CADENCES = ("Hourly", "Daily", "Weekly", "Monthly", "On Startup")
STANDARD_ITEM_TEMPLATE = "(Standard Form — No Playbook)"


class SharedConsoleSetupForm(tk.Frame):
    """Two-pane master-detail Project Explorer for AI Primer Agent."""

    def __init__(
        self,
        parent: tk.Misc,
        app: Any,
        *,
        edition: str = "pro",
        initial_state: dict[str, Any] | None = None,
        fetch_models_fn: Callable[..., tuple[bool, list[str], str]],
        pick_best_model_fn: Callable[[Path], dict[str, Any] | None],
        detect_os_fn: Callable[[], str],
        on_verify_llm: Callable[[dict[str, Any], str], tuple[bool, str]] | None = None,
        on_verify_workspace: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
        on_verify_project: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
        on_verify_task: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
        on_open_cline: Callable[[], None] | None = None,
        on_saved: Callable[[], None] | None = None,
        on_back: Callable[[], None] | None = None,
        on_gate_change: Callable[[bool, list[str]], None] | None = None,
        external_launch_btn: tk.Widget | None = None,
        is_llm_online_fn: Callable[[], bool] | None = None,
        on_open_admin_llm: Callable[[], None] | None = None,
        on_open_admin_workspaces: Callable[[], None] | None = None,
        on_open_projects_tab: Callable[[], None] | None = None,
        on_soft_delete: Callable[[str, dict[str, Any]], None] | None = None,
        on_restore_deleted: Callable[[str, dict[str, Any]], None] | None = None,
        on_permanent_delete: Callable[[str, dict[str, Any]], None] | None = None,
        on_send_to_cline: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
        hidden_items_init: list[dict[str, Any]] | None = None,
        app_root: Path | None = None,
        on_add_subproject: Callable[[], None] | None = None,
        on_open_subproject: Callable[[str], None] | None = None,
        on_build_standalone_exe: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        super().__init__(parent, bg=UI_BG, bd=1, relief="groove")
        self._app = app
        self._edition = (edition or "pro").strip().lower()
        self._app_root = Path(app_root) if app_root else Path(getattr(app, "_app_root", Path.cwd()))
        self._fetch_models = fetch_models_fn
        self._pick_best = pick_best_model_fn
        self._detect_os = detect_os_fn
        self._on_verify_llm = on_verify_llm
        self._on_verify_workspace = on_verify_workspace
        self._on_verify_project = on_verify_project
        self._on_verify_task = on_verify_task
        self._on_open_cline = on_open_cline or on_saved or (lambda: None)
        self._on_back = on_back
        self._on_gate_change = on_gate_change
        self.launch_cline_btn = external_launch_btn
        self._is_llm_online_fn = is_llm_online_fn
        self._on_open_admin_llm = on_open_admin_llm
        self._on_open_admin_workspaces = on_open_admin_workspaces
        self._on_open_projects_tab = on_open_projects_tab
        self._on_soft_delete = on_soft_delete
        self._on_restore_deleted = on_restore_deleted
        self._on_permanent_delete = on_permanent_delete
        self._on_send_to_cline = on_send_to_cline
        self._on_add_subproject = on_add_subproject
        self._on_open_subproject = on_open_subproject
        self._on_build_standalone_exe = on_build_standalone_exe
        self._last_sent_export: dict[str, Any] | None = None
        self.enhancements_panel = None

        self._fetch_gen = 0
        self._debounce_id: str | None = None
        self._loading = True
        self._selected_node_id: str = "project"
        self._suppress_tree_select: bool = False
        self._ignore_tree_select_iid: str | None = None
        self._visible_card_key: str | None = None
        self._key_fields_unlocked: dict[str, bool] = {"project": False, "workspace": False}
        self._node_meta: dict[str, dict[str, Any]] = {}
        self._show_hidden: bool = False
        self._show_closed: bool = False
        self._hidden_branches: set[str] = set()
        self._hidden_items: list[dict[str, Any]] = list(hidden_items_init or [])
        self._panel_errors: dict[str, str] = {}
        self._panel_success: dict[str, str] = {}
        for hi in self._hidden_items:
            if hi.get("kind") in ("project", "workspace", "task") and not hi.get("task_uid"):
                self._hidden_branches.add(str(hi["kind"]))

        st = dict(initial_state) if isinstance(initial_state, dict) else {}
        self._init_state = st
        v_init = dict(st.get("verified") or {})
        self.verified: dict[str, bool] = {
            "llm": bool(v_init.get("llm", False)),
            "workspace": bool(v_init.get("workspace", False)),
            "project": bool(v_init.get("project", False)),
            "task": bool(v_init.get("task", False)),
        }
        ws_init = dict(st.get("workspace") or {})
        self._services: list[dict[str, Any]] = hpb.normalize_service_entries(ws_init.get("services") or [])
        raw_conns = ws_init.get("connections")
        if raw_conns is not None and len(raw_conns) > 0:
            self._connections: list[dict[str, Any]] = hpb.normalize_connection_entries(raw_conns)
        else:
            self._connections = hpb.default_connections_for_workspace(
                str(ws_init.get("os_type") or detect_os_fn()),
                is_remote=hpb.is_remote_workspace_host(str(ws_init.get("host") or ""), str(ws_init.get("protocol") or "")),
            )
        self._subprojects: list[dict[str, Any]] = list(st.get("subprojects") or [])
        self._tasks: list[dict[str, Any]] = list(st.get("tasks") or [])
        # Filter previously removed/hidden tasks, services & folders persisted in self._hidden_items across restarts
        hidden_task_uids = {str(hi.get("task_uid") or "") for hi in self._hidden_items if hi.get("kind") == "task" and hi.get("task_uid")}
        hidden_task_db_ids = {int(hi["db_id"]) for hi in self._hidden_items if hi.get("kind") == "task" and hi.get("db_id") is not None}
        hidden_enh_ids = {int(hi["enh_id"]) for hi in self._hidden_items if hi.get("kind") == "task" and hi.get("enh_id") is not None}
        for t_rec in self._tasks:
            if (
                str(t_rec.get("uid") or "") in hidden_task_uids
                or (t_rec.get("db_id") is not None and int(t_rec["db_id"]) in hidden_task_db_ids)
                or (t_rec.get("enh_id") is not None and int(t_rec["enh_id"]) in hidden_enh_ids)
            ):
                t_rec["hidden"] = True
        hidden_svcs = {
            (str((hi.get("service") or {}).get("name") or hi.get("label") or "").strip().lower(), int((hi.get("service") or {}).get("port") or 0))
            for hi in self._hidden_items if hi.get("kind") == "service"
        }
        if hidden_svcs:
            self._services = [
                sv for sv in self._services
                if (str(sv.get("name") or "").strip().lower(), int(sv.get("port") or 0)) not in hidden_svcs
            ]
        hidden_flds_by_parent: dict[str, set[str]] = {}
        for hi in self._hidden_items:
            if hi.get("kind") == "folder":
                hp_p = str(hi.get("path") or hi.get("label") or "").strip().lower().rstrip("\\/")
                if hp_p:
                    hidden_flds_by_parent.setdefault(str(hi.get("parent") or "workspace"), set()).add(hp_p)
        if hidden_flds_by_parent:
            if "workspace" in hidden_flds_by_parent and isinstance(st.get("workspace"), dict):
                st["workspace"] = dict(st["workspace"], folders=[
                    f for f in (st["workspace"].get("folders") or [])
                    if str(f).strip().lower().rstrip("\\/") not in hidden_flds_by_parent["workspace"]
                ])
            if "project" in hidden_flds_by_parent and isinstance(st.get("project"), dict):
                st["project"] = dict(st["project"], extra_folders=[
                    f for f in (st["project"].get("extra_folders") or [])
                    if str(f).strip().lower().rstrip("\\/") not in hidden_flds_by_parent["project"]
                ])
            if "task" in hidden_flds_by_parent:
                for t_rec in self._tasks:
                    t_rec["folders"] = [
                        f for f in (t_rec.get("folders") or [])
                        if str(f).strip().lower().rstrip("\\/") not in hidden_flds_by_parent["task"]
                    ]
        if not self._tasks and (st.get("task") or {}).get("title"):
            t0 = dict(st["task"])
            self._tasks.append({
                "uid": "task_0",
                "db_id": t0.get("id"),
                "title": str(t0.get("title") or ""),
                "parent_kind": "project",
                "parent_iid": "project",
                "parent_task_id": t0.get("parent_task_id"),
                "workspace_id": t0.get("workspace_id"),
                "task_dir": str(t0.get("task_dir") or ""),
                "folders": list(t0.get("folders") or []),
                "fields": dict(t0.get("fields") or {}),
                "hidden": False,
            })
        self._active_task_uid: str | None = self._tasks[0]["uid"] if self._tasks else None
        self._creating_new_task: bool = False
        self._task_parent_ctx: dict[str, Any] = {"kind": "project", "iid": "project", "label": "Project"}
        self._svc_map: dict[str, dict[str, Any]] = {}
        self._conn_map: dict[str, dict[str, Any]] = {}
        self._proj_tpl_map: dict[str, dict[str, Any]] = {}
        self._task_tpl_map: dict[str, dict[str, Any]] = {}
        self._active_proj_tpl: dict[str, Any] | None = None
        self._active_task_tpl: dict[str, Any] | None = None
        self._proj_field_widgets: dict[str, tuple[dict[str, Any], Any]] = {}
        self._task_field_widgets: dict[str, tuple[dict[str, Any], Any]] = {}
        self._proj_saved_values: dict[str, str] = dict((st.get("project") or {}).get("fields") or {})
        self._task_saved_values: dict[str, str] = dict((st.get("task") or {}).get("fields") or {})
        self._cap_bars: dict[str, dict[str, Any]] = {}
        self._cap_data: dict[str, dict[str, Any]] = {}
        self._oi_probe_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._syncing_scope_txt: bool = False
        self._pending_attachments: dict[str, dict[str, list[str]]] = {
            sk: {"skills": [], "tools": [], "templates": []} for sk in ("project", "workspace", "task")
        }

        self._init_pane_styles()
        self._tree_icons: dict[str, tk.PhotoImage] = self._build_tree_icons()
        self._build_ui()
        self._loading = False
        self._update_gate_state()
        self.refresh_hierarchy_tree(select_id=self._default_initial_node())
        if not getattr(self._app, "_start_hidden", False):
            self._refresh_models_now()

    def _default_initial_node(self) -> str:
        for k in ("llm", "workspace", "project", "task"):
            if not self.verified.get(k):
                return k
        return "project"

    def _init_pane_styles(self) -> None:
        st = ttk.Style(self)
        for prefix, bg, fg in (("EnabledPane", PANE_EN_BG, PANE_EN_FG), ("DisabledPane", PANE_DIS_BG, PANE_DIS_FG)):
            try:
                st.configure(f"{prefix}.TLabelframe", background=bg, foreground=fg)
                st.configure(f"{prefix}.TLabelframe.Label", background=bg, foreground=fg, font=("Segoe UI", 9, "bold"))
                st.configure(f"{prefix}.TFrame", background=bg)
                st.configure(f"{prefix}.TLabel", background=bg, foreground=fg)
                st.configure(f"{prefix}.TCheckbutton", background=bg, foreground=fg)
            except tk.TclError:
                pass
        try:
            st.configure(
                "ProjectSetup.Treeview",
                background="#ffffff",
                fieldbackground="#ffffff",
                foreground="#1f2937",
                rowheight=26,
                font=("Segoe UI", 9),
                borderwidth=0,
                indent=20,
            )
            st.map(
                "ProjectSetup.Treeview",
                background=[("selected", "#dbeafe")],
                foreground=[("selected", "#000000")],
            )
            st.configure(
                "ProjectSetup.Treeview.Heading",
                background="#e8e8e8",
                foreground="#111827",
                font=("Segoe UI", 9, "bold"),
                relief="flat",
                padding=(6, 4),
            )
        except tk.TclError:
            pass

    def _build_tree_icons(self) -> dict[str, tk.PhotoImage]:
        """Build crisp 16x16 flat native Tk PhotoImage icons for the Project Hierarchy tree."""
        def _render(grid: list[str], palette: dict[str, str]) -> tk.PhotoImage:
            img = tk.PhotoImage(width=16, height=16, master=self)
            for y, row in enumerate(grid):
                for x, ch in enumerate(row):
                    col = palette.get(ch)
                    if col:
                        img.put(col, (x, y))
            return img

        # Crisp flat Project (blue folder with tab)
        proj_grid = [
            "................",
            "................",
            "..OOOOO.........",
            ".ObbbbBO........",
            ".ObbbbBBOOOOOO..",
            ".ObbbbbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            ".ObbWWbbbbbbbBO.",
            ".ObbWWbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            ".ObbbbbbbbbbbBO.",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
        ]
        # Crisp flat Workspace (monitor + stand)
        ws_grid = [
            "................",
            "................",
            ".OOOOOOOOOOOOOO.",
            ".OssssssssssssO.",
            ".OsccccccccccsO.",
            ".OscWccccccccsO.",
            ".OscWWcccccccsO.",
            ".OsccccccccccsO.",
            ".OsccccccccccsO.",
            ".OssssssssssssO.",
            ".OOOOOOOOOOOOOO.",
            "......OOOO......",
            "......OOOO......",
            "....OOOOOOOO....",
            "................",
            "................",
        ]
        # Crisp flat Service (stacked server/service box with green active LED)
        svc_grid = [
            "................",
            "................",
            "..OOOOOOOOOOOO..",
            "..OllllllllllO..",
            "..OlGGllsssssO..",
            "..OllllllllllO..",
            "..OOOOOOOOOOOO..",
            "................",
            "..OOOOOOOOOOOO..",
            "..OllllllllllO..",
            "..OlGGllsssssO..",
            "..OllllllllllO..",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
        ]
        # Crisp flat Folder (warm gold folder silhouette)
        fld_grid = [
            "................",
            "................",
            "..OOOOO.........",
            ".OyyyyyO........",
            ".OyyyyyyOOOOOO..",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            ".OyyyyyyyyyyyYO.",
            "..OOOOOOOOOOOO..",
            "................",
            "................",
            "................",
        ]
        # Crisp flat Task (checklist card with green checkmark)
        tsk_grid = [
            "................",
            "...OOOOOOOOOO...",
            "..OwwwwwwwwwwO..",
            "..OwwwwwwwwwwO..",
            "..OwGGwssssswO..",
            "..OwwwwwwwwwwO..",
            "..OwGGwssssswO..",
            "..OwwwwwwwwwwO..",
            "..OwwwwwGwwwwO..",
            "..OwwwwGGwwwwO..",
            "..OwwGwGwwwwwO..",
            "..OwwwGGwwwwwO..",
            "..OwwwwwwwwwwO..",
            "...OOOOOOOOOO...",
            "................",
            "................",
        ]
        # Crisp Error Report icon (crimson badge with white '!')
        err_grid = [
            "................",
            "....OOOOOOOO....",
            "..OOrrrrrrrrOO..",
            ".OrrrrrrrrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrrrrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            ".OrrrrrWWrrrrrO.",
            "..OOrrrrrrrrOO..",
            "....OOOOOOOO....",
            "................",
            "................",
        ]
        # Crisp Enhancement Request icon (indigo/blue badge with white '+')
        enh_grid = [
            "................",
            "....OOOOOOOO....",
            "..OObbbbbbbbOO..",
            ".ObbbbbbbbbbbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbWWWWWWWWbbO.",
            ".ObbWWWWWWWWbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbbbbWWbbbbbO.",
            ".ObbbbbbbbbbbbO.",
            ".ObbbbbbbbbbbbO.",
            "..OObbbbbbbbOO..",
            "....OOOOOOOO....",
            "................",
            "................",
        ]
        # Crisp muted Hidden item (soft grey slashed circle)
        hid_grid = [
            "................",
            "................",
            ".....OOOOOO.....",
            "...OOllllllOO...",
            "..OllOlllllllO..",
            "..OlllOllllllO..",
            ".OlllllOllllllO.",
            ".OllllllOlllllO.",
            ".OlllllllOllllO.",
            ".OllllllllOlllO.",
            "..OllllllllOllO.",
            "..OlllllllllOlO.",
            "...OOllllllOO...",
            ".....OOOOOO.....",
            "................",
            "................",
        ]
        try:
            return {
                "project": _render(proj_grid, {"O": "#1d4ed8", "b": "#93c5fd", "B": "#60a5fa", "W": "#eff6ff"}),
                "workspace": _render(ws_grid, {"O": "#334155", "s": "#e2e8f0", "c": "#cbd5e1", "W": "#ffffff"}),
                "service": _render(svc_grid, {"O": "#475569", "l": "#f1f5f9", "s": "#94a3b8", "G": "#1e7a46"}),
                "folder": _render(fld_grid, {"O": "#b45309", "y": "#fde68a", "Y": "#f59e0b"}),
                "task": _render(tsk_grid, {"O": "#334155", "w": "#ffffff", "s": "#94a3b8", "G": "#1e7a46"}),
                "error": _render(err_grid, {"O": "#991b1b", "r": "#dc2626", "W": "#ffffff"}),
                "enhancement": _render(enh_grid, {"O": "#1e40af", "b": "#2563eb", "W": "#ffffff"}),
                "hidden": _render(hid_grid, {"O": "#9ca3af", "l": "#f3f4f6"}),
            }
        except tk.TclError:
            return {}

    def _init_vars(self) -> None:
        st = self._init_state
        llm, ws, prj, tsk = st["llm"], st["workspace"], st["project"], st["task"]

        self.pv = tk.StringVar(value=llm.get("provider", "openai"))
        self.uv = tk.StringVar(value=llm.get("base_url", "http://127.0.0.1:11438/v1"))
        self.mv = tk.StringVar(value=llm.get("model", ""))
        self.kv = tk.StringVar(value=llm.get("api_key", ""))
        self.mst_v = tk.StringVar(value="Models auto-refresh when Provider, Base URL, or API Key changes.")

        self.wn_v = tk.StringVar(value=ws.get("name", "localhost"))
        self.wh_v = tk.StringVar(value=ws.get("host", "127.0.0.1"))
        self.wo_v = tk.StringVar(value=ws.get("os_type") or self._detect_os())
        self.wp_v = tk.StringVar(value=ws.get("protocol", "local"))
        self.wpt_v = tk.StringVar(value=str(ws.get("port") or 0))
        self.wu_v = tk.StringVar(value=ws.get("url", ""))
        self.conn_choice_v = tk.StringVar(value="")
        self.conn_port_v = tk.StringVar(value="")
        self.svc_choice_v = tk.StringVar(value="")
        self.svc_port_v = tk.StringVar(value="")
        self.other_svc_name_v = tk.StringVar(value="")
        self.other_svc_port_v = tk.StringVar(value="0")
        for _v_add in (self.conn_choice_v, self.conn_port_v, self.svc_choice_v, self.svc_port_v, self.other_svc_name_v, self.other_svc_port_v):
            _v_add.trace_add("write", lambda *_a: self._sync_ws_add_btn_states())
        wf_list = [str(f).strip() for f in (ws.get("folders") or []) if str(f).strip()]
        self.wf_v = tk.StringVar(value="; ".join(wf_list))

        pdir_init = str(prj.get("folder") or "").strip()
        pname_init = str(prj.get("name") or "").strip() or (Path(pdir_init).name if pdir_init else "")
        self.pn_v = tk.StringVar(value=pname_init)
        self._custom_project_types: list[str] = bk.get_custom_project_types_db(
            db_path=getattr(self._app, "_db_path", None)
        )
        hi_init, subs_init = proj.normalize_project_type_and_subcategories(
            str(prj.get("project_type") or "IT Services"),
            prj.get("subcategories") or [],
        )
        self.pt_v = tk.StringVar(value=hi_init)
        self._proj_selected_subcats: list[str] = list(subs_init)
        self._proj_subcat_vars: dict[str, tk.BooleanVar] = {}
        self.p_standalone_v = tk.BooleanVar(value=bool(prj.get("is_standalone_app", False)))
        self.p_ide_v = tk.StringVar(value=str(prj.get("preferred_ide") or proj.PREFERRED_IDES[0]))
        self.p_scope_v = tk.StringVar(value=str(prj.get("scope_description") or ""))
        self.pd_v = tk.StringVar(value=pdir_init or str(self._app_root / "Projects" / (pname_init or "My Project")))
        self.pf_extra_v = tk.StringVar(value="; ".join(str(x).strip() for x in (prj.get("extra_folders") or []) if str(x).strip()))
        self.ptpl_v = tk.StringVar(value=str(prj.get("template_title") or ""))
        self.pg_url_v = tk.StringVar(value=str(prj.get("github_repo_url") or ""))
        self.pg_dir_v = tk.StringVar(value=str(prj.get("github_local_dir") or ""))
        self.pg_status_v = tk.StringVar(value="Configure GitHub Repo URL & Folder to sync and audit.")
        self.proj_ai_desc_v = tk.StringVar(value="")
        self.proj_ai_save_v = tk.BooleanVar(value=True)
        self.proj_ai_status_v = tk.StringVar(value="")

        self.tt_v = tk.StringVar(value=str(tsk.get("title") or ""))
        self.t_type_v = tk.StringVar(value=str(tsk.get("item_type") or "Task"))
        self.t_prio_v = tk.StringVar(value=str(tsk.get("priority") or "Medium"))
        init_st = str(tsk.get("status") or "Open")
        if init_st == "Blocked":
            init_st = "Failed"
        self.t_status_v = tk.StringVar(value=init_st if init_st in WORK_ITEM_STATUSES else "Open")
        init_sc_t = "Scheduled" if str(tsk.get("schedule_type") or "").strip().lower() == "scheduled" else "One-Off"
        self.t_sched_type_v = tk.StringVar(value=init_sc_t)
        init_cad = str(tsk.get("schedule_cadence") or "Daily").strip()
        self.t_sched_cad_v = tk.StringVar(value=init_cad if init_cad in TASK_SCHEDULE_CADENCES else "Daily")
        self.t_sched_time_v = tk.StringVar(value=str(tsk.get("schedule_time") or "").strip())
        areas_all = ("",) + tuple(bk.ENHANCEMENT_AREA_ELEMENTS.keys())
        init_area = str(tsk.get("app_area") or "")
        self.t_area_v = tk.StringVar(value=init_area if init_area in areas_all else "")
        self.t_elem_v = tk.StringVar(value=str(tsk.get("ui_element") or ""))
        self.t_dates_v = tk.StringVar(value="Created: (auto) | Closed: —")
        self.tpl_v = tk.StringVar(value=str(tsk.get("template_title") or ""))
        self.tf_v = tk.StringVar(value="; ".join(str(x).strip() for x in (tsk.get("folders") or []) if str(x).strip()))
        self.task_ai_desc_v = tk.StringVar(value="")
        self.task_ai_save_v = tk.BooleanVar(value=True)
        self.task_ai_status_v = tk.StringVar(value="")
        self.tg_v = tk.StringVar(value=str(self._task_saved_values.get("objective") or ""))
        self.ta_v = tk.StringVar(value=str(self._task_saved_values.get("acceptance") or ""))

    def _build_ui(self) -> None:
        self._init_vars()
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x")
        self.explorer_hdr_lbl = tk.Label(
            hdr,
            text="Project Explorer",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=10, pady=4,
        )
        self.explorer_hdr_lbl.pack(side="left", fill="x", expand=True)

        # Two-pane horizontal master-detail layout
        self._paned = tk.PanedWindow(self, orient="horizontal", sashwidth=6, sashrelief="raised", bg="#cccccc")
        self._paned.pack(fill="both", expand=True, padx=6, pady=6)

        # LEFT PANE: Direct hierarchy pane (no redundant 'Project Structure' caption frame) + uniform toolbar
        left = ttk.Frame(self._paned, padding=4)
        self._left_pane = left
        tb = ttk.Frame(left)
        tb.pack(fill="x", pady=(0, 6))
        tree_btn_font = tkfont.Font(root=self._app, family="Segoe UI", size=8, weight="bold")
        tree_caps = ("+ Workspace", "+ Service", "+ Folder", "+ Task", "+ Error / Enh", "Remove", "Restore", "Delete Forever", "Show Closed", "Hide Closed", "Show Hidden", "Hide Hidden")
        tree_col_min = max(self._spx(84), max(tree_btn_font.measure(c) for c in tree_caps) + self._spx(16))
        self._left_pane_min_w = max(self._spx(345), 4 * tree_col_min + self._spx(28))
        for col_i in range(4):
            tb.columnconfigure(col_i, weight=1, uniform="treebtn", minsize=tree_col_min)

        def _mk_tree_btn(text: str, cmd, row: int, col: int, state: str = "normal") -> tk.Button:
            b = tk.Button(
                tb, text=text, command=cmd, state=state,
                font=tree_btn_font, relief=("flat" if state == "disabled" else "raised"),
                bd=1, cursor=("arrow" if state == "disabled" else "hand2"),
                bg=("#f4f4f4" if state == "disabled" else "#e6e6e6"),
                fg=("#888888" if state == "disabled" else "#000000"),
                disabledforeground="#888888",
                activebackground="#d6d6d6", activeforeground="#000000",
                width=13, pady=3,
            )
            b.grid(row=row, column=col, sticky="ew", padx=2, pady=2)
            return b

        self.tree_add_ws_btn = _mk_tree_btn("+ Workspace", lambda: self.select_node("workspace"), 0, 0)
        self.tree_add_svc_btn = _mk_tree_btn("+ Service", self._attach_service_to_active, 0, 1)
        self.tree_add_fld_btn = _mk_tree_btn("+ Folder", self._attach_folder_to_active, 0, 2)
        self.tree_add_task_btn = _mk_tree_btn("+ Task", lambda: self._add_task_to_selected("Task"), 0, 3)
        self.tree_add_enh_btn = _mk_tree_btn("+ Error / Enh", lambda: self._add_task_to_selected("Error Report"), 1, 0)
        self.tree_remove_btn = _mk_tree_btn("Remove", self._remove_selected_child, 1, 1, state="disabled")
        self.tree_closed_btn = _mk_tree_btn("Show Closed", self._toggle_show_closed, 1, 2, state="disabled")
        self.tree_hidden_btn = _mk_tree_btn("Show Hidden", self._toggle_show_hidden, 1, 3, state="disabled")
        self.tree_perm_del_btn = _mk_tree_btn("Delete Forever", self._permanently_delete_selected_hidden, 2, 0, state="disabled")
        self.tree_perm_del_btn.grid_remove()  # Visible ONLY when Removed/Hidden items are displayed
        self.tree_toolbar_btns: list[tk.Button] = [
            self.tree_add_ws_btn, self.tree_add_svc_btn, self.tree_add_fld_btn, self.tree_add_task_btn,
            self.tree_add_enh_btn, self.tree_remove_btn, self.tree_closed_btn, self.tree_hidden_btn,
            self.tree_perm_del_btn,
        ]

        tree_wrap = tk.Frame(left, bg="#ffffff", bd=1, relief="sunken")
        tree_wrap.pack(fill="both", expand=True)
        self.hierarchy_tree = ttk.Treeview(
            tree_wrap, columns=("status",), show="tree headings",
            selectmode="browse", style="ProjectSetup.Treeview",
        )
        self.hierarchy_tree.heading("#0", text="Project Hierarchy", anchor="w")
        self.hierarchy_tree.heading("status", text="Status", anchor="center")
        self.hierarchy_tree.column("#0", width=265, minwidth=180, stretch=True)
        self.hierarchy_tree.column("status", width=112, minwidth=80, anchor="center", stretch=False)
        self.hierarchy_tree.tag_configure("branch_proj", font=("Segoe UI", 9, "bold"), foreground="#111827", background="#f3f4f6")
        self.hierarchy_tree.tag_configure("branch_ws", font=("Segoe UI", 9, "bold"), foreground="#1f2937", background="#ffffff")
        self.hierarchy_tree.tag_configure("branch_task", font=("Segoe UI", 9, "bold"), foreground="#1f2937", background="#ffffff")
        self.hierarchy_tree.tag_configure("verified", foreground=BRAG_HEX["green"])
        self.hierarchy_tree.tag_configure("pending", foreground=BRAG_HEX["amber"])
        self.hierarchy_tree.tag_configure("item_error", foreground="#b91c1c")
        self.hierarchy_tree.tag_configure("item_enh", foreground="#1d4ed8")
        self.hierarchy_tree.tag_configure("item_closed", foreground="#1e7a46")
        self.hierarchy_tree.tag_configure("locked", foreground=PANE_DIS_FG, background="#eeeeee")
        self.hierarchy_tree.tag_configure("child", font=("Segoe UI", 9), foreground="#374151", background="#ffffff")
        self.hierarchy_tree.tag_configure("hidden_item", font=("Segoe UI", 9, "italic"), foreground="#7a828c", background="#f4f4f4")
        t_sb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.hierarchy_tree.yview)
        t_sb_x = ttk.Scrollbar(tree_wrap, orient="horizontal", command=self.hierarchy_tree.xview)
        self.hierarchy_tree.configure(yscrollcommand=t_sb.set, xscrollcommand=t_sb_x.set)
        self.hierarchy_tree.grid(row=0, column=0, sticky="nsew")
        t_sb.grid(row=0, column=1, sticky="ns")
        t_sb_x.grid(row=1, column=0, sticky="ew")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)
        self.hierarchy_tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.hierarchy_tree.bind("<Double-1>", self._on_tree_double_click)

        # RIGHT PANE: Full-height single Details workspace (Errors & Enhancements merged cleanly into Tasks form)
        detail_wrap = ttk.Frame(self._paned)
        self._right_paned = detail_wrap
        cv = tk.Canvas(detail_wrap, bg=UI_BG, highlightthickness=0)
        sby = ttk.Scrollbar(detail_wrap, orient="vertical", command=cv.yview)
        self._detail_host = tk.Frame(cv, bg=UI_BG)
        wid = cv.create_window((0, 0), window=self._detail_host, anchor="nw")
        cv.configure(yscrollcommand=sby.set)
        cv.pack(side="left", fill="both", expand=True)
        sby.pack(side="right", fill="y")

        last_dims: list[tuple[int, int]] = [(0, 0)]

        def _sync_detail_canvas(_e=None) -> None:
            try:
                cw = max(100, int(cv.winfo_width()))
                ch = max(100, int(cv.winfo_height()))
                req_h = int(self._detail_host.winfo_reqheight())
                target = (cw, max(ch, req_h))
                if target == last_dims[0]:
                    return
                last_dims[0] = target
                cv.itemconfigure(wid, width=target[0], height=target[1])
                cv.configure(scrollregion=(0, 0, target[0], target[1]))
            except tk.TclError:
                pass

        self._detail_host.bind("<Configure>", _sync_detail_canvas)
        cv.bind("<Configure>", _sync_detail_canvas)
        self._detail_canvas = cv

        def _on_detail_wheel(ev) -> None:
            try:
                if cv.winfo_exists() and int(self._detail_host.winfo_reqheight()) > int(cv.winfo_height()):
                    cv.yview_scroll(int(-1 * (ev.delta / 120)), "units")
            except tk.TclError:
                pass

        cv.bind("<Enter>", lambda _e: cv.bind_all("<MouseWheel>", _on_detail_wheel))
        cv.bind("<Leave>", lambda _e: cv.unbind_all("<MouseWheel>"))

        self._paned.add(left, minsize=self._left_pane_min_w, stretch="never")
        self._paned.add(detail_wrap, minsize=self._spx(480), stretch="always")

        self._badge_lbls: dict[str, tk.Label] = {}
        self._build_llm_card(self._detail_host)
        self._build_workspace_card(self._detail_host)
        self._build_project_card(self._detail_host)
        self._build_task_card(self._detail_host)
        self._detail_cards: dict[str, tk.Widget] = {
            "llm": self._llm_card, "workspace": self._ws_card,
            "project": self._proj_card, "task": self._task_card,
        }
        for card in self._detail_cards.values():
            card.pack_forget()

        for v in (self.pv, self.uv, self.mv, self.kv):
            v.trace_add("write", lambda *_a: self._mark_dirty("llm"))
        for v in (self.wn_v, self.wh_v, self.wo_v, self.wp_v, self.wpt_v, self.wu_v, self.wf_v):
            v.trace_add("write", lambda *_a: self._mark_dirty("workspace"))
        for v in (self.pn_v, self.pt_v, self.pd_v, self.pf_extra_v, self.pg_url_v, self.pg_dir_v):
            v.trace_add("write", lambda *_a: self._mark_dirty("project"))
        for v in (self.tt_v, self.tf_v, self.t_type_v, self.t_prio_v, self.t_status_v, self.t_area_v, self.t_elem_v):
            v.trace_add("write", lambda *_a: self._mark_dirty("task"))

    # --- Left-Pane Hierarchy Tree & Context-Aware Child Attachment ---
    def _node_status_tag(self, key: str) -> tuple[str, str]:
        llm_ok = bool(self.verified.get("llm"))
        ws_ok = llm_ok and bool(self.verified.get("workspace"))
        proj_ok = ws_ok and bool(self.verified.get("project"))
        if key == "llm":
            return ("Verified", "verified") if llm_ok else ("Pending", "pending")
        if key == "workspace":
            if not llm_ok:
                return ("Locked", "locked")
            return ("Verified", "verified") if ws_ok else ("Pending", "pending")
        if key == "project":
            if not ws_ok:
                return ("Locked", "locked")
            return ("Verified", "verified") if proj_ok else ("Pending", "pending")
        if key == "task":
            if not proj_ok:
                return ("Locked", "locked")
            return ("Verified", "verified") if self.verified.get("task") else ("Pending", "pending")
        return ("", "child")

    def _set_tree_btn(self, btn: tk.Button, *, text: str | None = None, state: str = "normal") -> None:
        if text is not None:
            btn.configure(text=text)
        if state == "disabled":
            btn.configure(state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
        else:
            btn.configure(state="normal", bg="#e6e6e6", fg="#000000", relief="raised", cursor="hand2")

    def _find_hidden_record(self, kind: str, **match: Any) -> tuple[int | None, dict[str, Any] | None]:
        for idx, rec in enumerate(self._hidden_items):
            if rec.get("kind") != kind:
                continue
            if all(rec.get(k) == v for k, v in match.items()):
                return idx, rec
        return None, None

    def _insert_hidden_leaves(self, parent_iid: str, kind_filter: str | None = None) -> None:
        if not self._show_hidden or not self.hierarchy_tree.exists(parent_iid):
            return
        ic = self._tree_icons.get("hidden")
        ico = {"image": ic} if ic is not None else {}
        for hidx, hrec in enumerate(self._hidden_items):
            hk = str(hrec.get("kind") or "")
            if hk not in ("service", "folder"):
                continue
            if kind_filter and hk != kind_filter:
                continue
            if str(hrec.get("parent") or "project") != parent_iid:
                continue
            hid = f"hidden_{hidx}"
            hlbl = str(hrec.get("label") or hrec.get("path") or hk.title())
            self.hierarchy_tree.insert(
                parent_iid, "end", iid=hid,
                text=f" {hk.title()}: {hlbl}  [Hidden]",
                values=("Hidden",), tags=("hidden_item",), **ico,
            )
            self._node_meta[hid] = {
                "kind": hk, "parent": parent_iid, "hidden": True, "hidden_index": hidx,
                "record": hrec, "card": str(hrec.get("card") or parent_iid), "label": hlbl,
            }

    @staticmethod
    def _work_item_prefix(item_type: str) -> tuple[str, str]:
        it = str(item_type or "Task").strip()
        if it == "Issue":
            return "Issue", "error"
        if it == "Error Report":
            return "Error", "error"
        if it == "Enhancement Request":
            return "Enhancement", "enhancement"
        return "Task", "task"

    def _insert_one_task_node(self, tree_parent: str, logical_parent: str, t_rec: dict[str, Any], _ico) -> None:
        tid = str(t_rec["uid"])
        is_hid = bool(t_rec.get("hidden"))
        item_type = str(t_rec.get("item_type") or "Task").strip() or "Task"
        prefix, ico_key = self._work_item_prefix(item_type)
        raw_title = str(t_rec.get("title") or "").strip()
        p_dt, clean_title = bk.split_task_date_prefix(raw_title)
        t_title = clean_title or f"(New {prefix})"
        c_date = str(t_rec.get("created_date") or t_rec.get("created_at") or p_dt or "").strip()[:10]
        disp_title = f"{c_date} - {t_title}" if c_date else t_title
        prio = str(t_rec.get("priority") or "Medium").strip()
        status = str(t_rec.get("status") or "").strip()
        if status == "Blocked":
            status = "Failed"
        sched_type = str(t_rec.get("schedule_type") or "one_off").strip().lower()
        sched_cad = str(t_rec.get("schedule_cadence") or "").strip()
        if is_hid:
            hidx, hrec = self._find_hidden_record("task", task_uid=tid)
            self.hierarchy_tree.insert(
                tree_parent, "end", iid=tid,
                text=f" {prefix}: {disp_title}  [Hidden]",
                values=("Hidden",), tags=("branch_task", "hidden_item"), open=True, **_ico("hidden"),
            )
            self._node_meta[tid] = {
                "kind": "task", "item_type": item_type, "parent": logical_parent, "task_uid": tid,
                "db_id": t_rec.get("db_id"), "enh_id": t_rec.get("enh_id"),
                "hidden": True, "hidden_index": hidx,
                "record": hrec or {"kind": "task", "task_uid": tid, "db_id": t_rec.get("db_id"), "enh_id": t_rec.get("enh_id"), "label": t_title},
                "label": t_title, "card": "task",
            }
        else:
            st_t, tg_t = self._node_status_tag("task")
            if sched_type == "scheduled":
                col_st = f"{sched_cad or 'Scheduled'} · {status or 'Scheduled'}"
                tag_st = "item_closed" if status in ("Closed", "Completed") else ("item_error" if status == "Failed" else tg_t)
            elif item_type in ("Issue", "Error Report"):
                col_st = f"{prio} · {status or 'Open'}"
                tag_st = "item_closed" if status in ("Closed", "Completed") else "item_error"
            elif item_type == "Enhancement Request":
                col_st = f"{prio} · {status or 'Open'}"
                tag_st = "item_closed" if status in ("Closed", "Completed") else ("item_error" if status == "Failed" else "item_enh")
            else:
                col_st = status if status and status != "Not Started" else st_t
                tag_st = "item_closed" if status in ("Closed", "Completed") else ("item_error" if status == "Failed" else tg_t)
            self.hierarchy_tree.insert(
                tree_parent, "end", iid=tid,
                text=f" {prefix}: {disp_title}",
                values=(col_st,), tags=("branch_task", tag_st), open=True, **_ico(ico_key),
            )
            self._node_meta[tid] = {
                "kind": "task", "item_type": item_type, "parent": logical_parent, "task_uid": tid,
                "schedule_type": sched_type,
                "db_id": t_rec.get("db_id"), "enh_id": t_rec.get("enh_id"),
                "label": t_title, "card": "task",
            }
        for fidx, fld in enumerate(t_rec.get("folders") or []):
            fid = f"{tid}_fld_{fidx}"
            fname = Path(fld).name or fld
            self.hierarchy_tree.insert(tid, "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
            self._node_meta[fid] = {"kind": "folder", "parent": tid, "index": fidx, "path": fld, "label": fname, "card": "task"}
        self._insert_hidden_leaves(tid)
        self._insert_tasks_under(tid, _ico)

    def _insert_tasks_under(self, parent_iid: str, _ico) -> None:
        """Render One-Off tasks directly under parent_iid and group Scheduled tasks under a separate Scheduled Tasks sub-group."""
        matching = [
            t_rec for t_rec in list(self._tasks)
            if str(t_rec.get("parent_iid") or "project") == parent_iid
            and ((not bool(t_rec.get("hidden"))) or self._show_hidden)
            and (
                bool(t_rec.get("hidden"))
                or self._show_closed
                or str(t_rec.get("status") or "").strip() not in ("Closed", "Completed")
            )
        ]
        one_off = [t for t in matching if str(t.get("schedule_type") or "one_off").strip().lower() != "scheduled"]
        scheduled = [t for t in matching if str(t.get("schedule_type") or "one_off").strip().lower() == "scheduled"]
        for t_rec in one_off:
            self._insert_one_task_node(parent_iid, parent_iid, t_rec, _ico)
        if scheduled:
            grp_iid = "scheduled_tasks" if parent_iid == "project" else f"{parent_iid}_scheduled"
            self.hierarchy_tree.insert(
                parent_iid, "end", iid=grp_iid,
                text=f" Scheduled Tasks ({len(scheduled)})",
                values=("Scheduled",), tags=("branch_task",), open=True, **_ico("task"),
            )
            self._node_meta[grp_iid] = {
                "kind": "scheduled_group", "parent": parent_iid,
                "label": "Scheduled Tasks", "card": ("project" if parent_iid == "project" else "workspace"),
            }
            for t_rec in scheduled:
                self._insert_one_task_node(grp_iid, parent_iid, t_rec, _ico)

    def refresh_hierarchy_tree(self, *, select_id: str | None = None) -> None:
        if not hasattr(self, "hierarchy_tree") or not self.hierarchy_tree.winfo_exists():
            return
        cur_sel = select_id or self._selected_node_id or self._default_initial_node()
        prev_sup = self._suppress_tree_select
        self._suppress_tree_select = True
        try:
            self._populate_hierarchy_tree_nodes()
        finally:
            self._suppress_tree_select = prev_sup

        self._update_hidden_btn_caption()
        fallback = "project" if self.hierarchy_tree.exists("project") else (
            next(iter(self.hierarchy_tree.get_children()), "llm")
        )
        self.select_node(
            cur_sel if (cur_sel == "llm" or self.hierarchy_tree.exists(cur_sel)) else fallback,
            load_form=False,
        )
        self._apply_key_field_locks()

    def _populate_hierarchy_tree_nodes(self) -> None:
        self.hierarchy_tree.delete(*self.hierarchy_tree.get_children())
        self._node_meta.clear()

        def _fmt_status(s_txt: str) -> str:
            return {"Verified": "Verified", "Pending": "Pending", "Locked": "Locked"}.get(s_txt, s_txt)

        def _ico(name: str) -> dict[str, Any]:
            ic = self._tree_icons.get(name)
            return {"image": ic} if ic is not None else {}

        proj_hidden = "project" in self._hidden_branches
        if (not proj_hidden) or self._show_hidden:
            pr_name = self.pn_v.get().strip() or "(New Project)"
            pr_lbl = f" Project: {pr_name}  [{self.pt_v.get().strip() or 'IT Services'}]"
            if proj_hidden:
                hidx, hrec = self._find_hidden_record("project")
                self.hierarchy_tree.insert("", "end", iid="project", text=f"{pr_lbl}  [Hidden]", values=("Hidden",), tags=("branch_proj", "hidden_item"), open=True, **_ico("hidden"))
                self._node_meta["project"] = {"kind": "project", "card": "project", "label": pr_name, "hidden": True, "hidden_index": hidx, "record": hrec or {"kind": "project", "label": pr_name}}
            else:
                st_p, tg_p = self._node_status_tag("project")
                self.hierarchy_tree.insert("", "end", iid="project", text=pr_lbl, values=(_fmt_status(st_p),), tags=("branch_proj", tg_p), open=True, **_ico("project"))
                self._node_meta["project"] = {"kind": "project", "card": "project", "label": pr_name}

            for idx, sp in enumerate(self._subprojects):
                sp_id = f"subproj_{sp.get('id') or idx}"
                sp_lbl = f" Sub-Project: {sp.get('title') or 'Sub-Project'}  [{sp.get('platform') or 'Project'}]"
                self.hierarchy_tree.insert("project", "end", iid=sp_id, text=sp_lbl, values=("Sub-Project",), tags=("branch_proj",), **_ico("project"))
                self._node_meta[sp_id] = {"kind": "subproject", "parent": "project", "card": "project", "folder_path": str(sp.get("folder_path") or ""), "label": str(sp.get("title") or "")}

            for idx, fld in enumerate(self._split_folders(self.pf_extra_v.get())):
                fid = f"pfld_{idx}"
                fname = Path(fld).name or fld
                self.hierarchy_tree.insert("project", "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
                self._node_meta[fid] = {"kind": "folder", "parent": "project", "index": idx, "path": fld, "label": fname, "card": "project"}
            self._insert_hidden_leaves("project", "folder")

            ws_hidden = "workspace" in self._hidden_branches
            if (not ws_hidden) or self._show_hidden:
                ws_name = self.wn_v.get().strip() or "localhost"
                ws_lbl = f" Workspace: {ws_name} ({self.wo_v.get().strip() or 'OS'})"
                if ws_hidden:
                    hidx, hrec = self._find_hidden_record("workspace")
                    self.hierarchy_tree.insert("project", "end", iid="workspace", text=f"{ws_lbl}  [Hidden]", values=("Hidden",), tags=("branch_ws", "hidden_item"), open=True, **_ico("hidden"))
                    self._node_meta["workspace"] = {"kind": "workspace", "parent": "project", "label": ws_name, "card": "workspace", "hidden": True, "hidden_index": hidx, "record": hrec or {"kind": "workspace", "label": ws_name}}
                else:
                    st_w, tg_w = self._node_status_tag("workspace")
                    self.hierarchy_tree.insert("project", "end", iid="workspace", text=ws_lbl, values=(_fmt_status(st_w),), tags=("branch_ws", tg_w), open=True, **_ico("workspace"))
                    self._node_meta["workspace"] = {"kind": "workspace", "parent": "project", "label": ws_name, "card": "workspace"}

                for idx, conn in enumerate(self._connections):
                    cid = f"conn_{idx}"
                    cname = hpb.format_connection_entry(conn)
                    self.hierarchy_tree.insert("workspace", "end", iid=cid, text=f" Connection: {cname}", values=("Connection",), tags=("child",), **_ico("workspace"))
                    self._node_meta[cid] = {"kind": "connection", "parent": "workspace", "index": idx, "connection": dict(conn), "label": cname, "card": "workspace"}
                self._insert_hidden_leaves("workspace", "connection")

                for idx, svc in enumerate(self._services):
                    sid = f"svc_{idx}"
                    sname = hpb.format_service_entry(svc)
                    self.hierarchy_tree.insert("workspace", "end", iid=sid, text=f" Service: {sname}", values=("Service",), tags=("child",), **_ico("service"))
                    self._node_meta[sid] = {"kind": "service", "parent": "workspace", "index": idx, "service": dict(svc), "label": sname, "card": "workspace"}
                self._insert_hidden_leaves("workspace", "service")

                for idx, fld in enumerate(self._split_folders(self.wf_v.get())):
                    fid = f"wsfld_{idx}"
                    fname = Path(fld).name or fld
                    self.hierarchy_tree.insert("workspace", "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
                    self._node_meta[fid] = {"kind": "folder", "parent": "workspace", "index": idx, "path": fld, "label": fname, "card": "workspace"}
                self._insert_hidden_leaves("workspace", "folder")
                self._insert_tasks_under("workspace", _ico)

            if not self._tasks:
                tk_hidden = "task" in self._hidden_branches
                if (not tk_hidden) or self._show_hidden:
                    tk_name = self.tt_v.get().strip() or "(New Task)"
                    if tk_hidden:
                        hidx, hrec = self._find_hidden_record("task")
                        self.hierarchy_tree.insert("project", "end", iid="task", text=f" Task: {tk_name}  [Hidden]", values=("Hidden",), tags=("branch_task", "hidden_item"), open=True, **_ico("hidden"))
                        self._node_meta["task"] = {"kind": "task", "parent": "project", "label": tk_name, "card": "task", "hidden": True, "hidden_index": hidx, "record": hrec or {"kind": "task", "label": tk_name}}
                    else:
                        st_t, tg_t = self._node_status_tag("task")
                        self.hierarchy_tree.insert("project", "end", iid="task", text=f" Task: {tk_name}", values=(_fmt_status(st_t),), tags=("branch_task", tg_t), open=True, **_ico("task"))
                        self._node_meta["task"] = {"kind": "task", "parent": "project", "label": tk_name, "card": "task"}
                    for idx, fld in enumerate(self._split_folders(self.tf_v.get())):
                        fid = f"tfld_{idx}"
                        fname = Path(fld).name or fld
                        self.hierarchy_tree.insert("task", "end", iid=fid, text=f" Folder: {fname}", values=("Folder",), tags=("child",), **_ico("folder"))
                        self._node_meta[fid] = {"kind": "folder", "parent": "task", "index": idx, "path": fld, "label": fname, "card": "task"}
                    self._insert_hidden_leaves("task", "folder")
            else:
                self._insert_tasks_under("project", _ico)

    def _sync_task_ui_elements_for_area(self) -> None:
        if not hasattr(self, "task_elem_cb"):
            return
        area = self.t_area_v.get().strip()
        elems = tuple(sorted(bk.ENHANCEMENT_AREA_ELEMENTS.get(area, ("General",)), key=lambda s: s.lower())) if area else ("",)
        self.task_elem_cb.configure(values=elems)
        if area:
            if not self.t_elem_v.get().strip() or self.t_elem_v.get().strip() not in elems:
                self.t_elem_v.set(elems[0])
        elif self.t_elem_v.get().strip():
            self.t_elem_v.set("")

    def _sync_task_schedule_row(self, *, auto_status: bool = False) -> None:
        """Show Cadence/Time inputs only when Task Mode is 'Scheduled' (keeps One-Off tasks simple)."""
        if not hasattr(self, "_task_sched_opts") or not self._task_sched_opts.winfo_exists():
            return
        is_sched = self.t_sched_type_v.get().strip().lower() == "scheduled"
        try:
            if is_sched:
                if not self._task_sched_opts.winfo_manager():
                    self._task_sched_opts.pack(side="left", fill="x")
                if not self.t_sched_cad_v.get().strip():
                    self.t_sched_cad_v.set("Daily")
                if auto_status and self.t_status_v.get().strip() in ("", "Open"):
                    self.t_status_v.set("Scheduled")
            else:
                if self._task_sched_opts.winfo_manager():
                    self._task_sched_opts.pack_forget()
                if auto_status and self.t_status_v.get().strip() == "Scheduled":
                    self.t_status_v.set("Open")
        except tk.TclError:
            pass
        if auto_status and not self._loading:
            self._mark_dirty("task")

    def _sync_task_card_header(self) -> None:
        if not hasattr(self, "_task_card") or not self._task_card.winfo_exists():
            return
        it = self.t_type_v.get().strip() or "Task"
        cap_map = {
            "Task": "Task Details",
            "Issue": "Issue Details",
            "Error Report": "Error Details",
            "Enhancement Request": "Enhancement Details",
        }
        try:
            self._task_card.configure(text=cap_map.get(it, "Task Details"))
        except tk.TclError:
            pass
        if hasattr(self, "task_close_reopen_btn") and self.task_close_reopen_btn.winfo_exists():
            is_closed = self.t_status_v.get().strip() in ("Closed", "Completed")
            self.task_close_reopen_btn.configure(text=("Reopen" if is_closed else "Mark Closed"))
        if hasattr(self, "send_to_cline_btn") and self.send_to_cline_btn.winfo_exists():
            is_issue = it in ("Issue", "Error Report")
            self.send_to_cline_btn.configure(text=("Diagnose & Repair" if is_issue else "Send to Cline"))

    def _load_task_record_into_form(self, t_rec: dict[str, Any]) -> None:
        prev_l = self._loading
        self._loading = True
        try:
            self._active_task_uid = str(t_rec.get("uid") or "")
            _pd, _ct = bk.split_task_date_prefix(str(t_rec.get("title") or ""))
            self.tt_v.set(_ct)
            it = str(t_rec.get("item_type") or "Task").strip()
            self.t_type_v.set(it if it in WORK_ITEM_TYPES else "Task")
            pr = str(t_rec.get("priority") or "Medium").strip()
            self.t_prio_v.set(pr if pr in WORK_ITEM_PRIORITIES else "Medium")
            st = str(t_rec.get("status") or "Open").strip()
            if st == "Not Started":
                st = "Open"
            elif st == "Blocked":
                st = "Failed"
            self.t_status_v.set(st if st in WORK_ITEM_STATUSES else "Open")
            st_mode = "Scheduled" if str(t_rec.get("schedule_type") or "").strip().lower() == "scheduled" else "One-Off"
            self.t_sched_type_v.set(st_mode)
            cad_val = str(t_rec.get("schedule_cadence") or "Daily").strip()
            self.t_sched_cad_v.set(cad_val if cad_val in TASK_SCHEDULE_CADENCES else "Daily")
            self.t_sched_time_v.set(str(t_rec.get("schedule_time") or "").strip())
            self._sync_task_schedule_row(auto_status=False)
            area = str(t_rec.get("app_area") or "").strip()
            self.t_area_v.set(area)
            self._sync_task_ui_elements_for_area()
            self.t_elem_v.set(str(t_rec.get("ui_element") or "").strip())
            c_dt = str(t_rec.get("created_date") or t_rec.get("created_at") or "").strip()[:16] or "(auto)"
            cl_dt = str(t_rec.get("actual_date") or t_rec.get("closed_at") or "").strip()[:16] or "—"
            self.t_dates_v.set(f"Created: {c_dt}  |  Closed: {cl_dt}")
            self.tf_v.set("; ".join(str(x).strip() for x in (t_rec.get("folders") or []) if str(x).strip()))
            if hasattr(self, "task_desc_txt"):
                self.task_desc_txt.delete("1.0", "end")
                desc_val = str(t_rec.get("description") or "").strip()
                if desc_val:
                    self.task_desc_txt.insert("1.0", desc_val)
            if hasattr(self, "task_notes_txt"):
                self.task_notes_txt.delete("1.0", "end")
                notes_val = str(
                    t_rec.get("check_test") or t_rec.get("how_to_check_test") or t_rec.get("comments") or t_rec.get("notes") or ""
                ).strip()
                if notes_val:
                    self.task_notes_txt.insert("1.0", notes_val)
            p_iid = str(t_rec.get("parent_iid") or "project")
            p_kind = str(t_rec.get("parent_kind") or "project")
            p_lbl = str((self._node_meta.get(p_iid) or {}).get("label") or p_kind.title())
            self._task_parent_ctx = {"kind": p_kind, "iid": p_iid, "label": p_lbl, "db_id": t_rec.get("parent_task_id")}
            if hasattr(self, "task_parent_var"):
                self.task_parent_var.set(f"Attached Parent: {p_kind.title()} '{p_lbl}'")
            self._task_saved_values = dict(t_rec.get("fields") or {})
            tpl_t = str(t_rec.get("template_title") or "").strip()
            if tpl_t and tpl_t in self._task_tpl_map:
                self.tpl_v.set(tpl_t)
                self._active_task_tpl = self._task_tpl_map[tpl_t]
            else:
                self.tpl_v.set(STANDARD_ITEM_TEMPLATE)
                self._active_task_tpl = None
            self._render_template_fields("task", self._active_task_tpl)
            self._sync_task_card_header()
        finally:
            self._loading = prev_l

    def select_node(self, node_id: str, *, load_form: bool = True) -> None:
        if not hasattr(self, "hierarchy_tree"):
            return
        if load_form:
            self._creating_new_task = False
        self._selected_node_id = node_id
        if node_id == "llm":
            if self.hierarchy_tree.selection():
                self._ignore_tree_select_iid = ""
                self.hierarchy_tree.selection_remove(*self.hierarchy_tree.selection())
            card_key = "llm"
        else:
            if not self.hierarchy_tree.exists(node_id):
                return
            if self.hierarchy_tree.selection() != (node_id,):
                # ttk.Treeview.selection_set queues <<TreeviewSelect>> asynchronously on idle;
                # record the programmatic target so _on_tree_select does not overwrite unsaved form edits.
                self._ignore_tree_select_iid = node_id
                self.hierarchy_tree.selection_set(node_id)
                self.hierarchy_tree.focus(node_id)
            meta = self._node_meta.get(node_id) or {"kind": "project", "card": "project"}
            card_key = "task" if self._creating_new_task else str(meta.get("card") or "project")
            if load_form and (not self._creating_new_task) and meta.get("kind") == "task" and meta.get("task_uid"):
                t_rec = next((t for t in self._tasks if t.get("uid") == meta["task_uid"]), None)
                if t_rec is not None:
                    self._load_task_record_into_form(t_rec)
        if self._visible_card_key != card_key:
            for k, card in self._detail_cards.items():
                if k != card_key and card.winfo_manager():
                    card.pack_forget()
            target_card = self._detail_cards.get(card_key)
            if target_card is not None and not target_card.winfo_manager():
                target_card.pack(fill="both", expand=True, padx=4, pady=2)
            self._visible_card_key = card_key
        self._sync_tree_toolbar()

    def _on_tree_double_click(self, _e=None) -> None:
        sel = self.hierarchy_tree.selection()
        if not sel:
            return
        meta = self._node_meta.get(sel[0]) or {}
        if meta.get("kind") == "subproject" and meta.get("folder_path") and callable(self._on_open_subproject):
            self._on_open_subproject(str(meta["folder_path"]))

    def _on_tree_select(self, _e=None) -> None:
        if self._suppress_tree_select:
            return
        sel = self.hierarchy_tree.selection()
        if not sel:
            return
        nid = sel[0]
        if self._ignore_tree_select_iid is not None and nid == self._ignore_tree_select_iid:
            self._ignore_tree_select_iid = None
            return
        self._ignore_tree_select_iid = None
        if nid == self._selected_node_id:
            meta = self._node_meta.get(nid) or {}
            if meta.get("kind") == "task" and meta.get("task_uid") == self._active_task_uid and not self._creating_new_task:
                return
        self.select_node(nid)

    def _update_closed_btn_caption(self) -> None:
        if not hasattr(self, "tree_closed_btn"):
            return
        closed_cnt = sum(
            1 for t in self._tasks
            if (not bool(t.get("hidden"))) and str(t.get("status") or "").strip() in ("Closed", "Completed")
        )
        lbl = "Hide Closed" if self._show_closed else "Show Closed"
        self._set_tree_btn(self.tree_closed_btn, text=lbl, state=("normal" if (closed_cnt > 0 or self._show_closed) else "disabled"))

    def _toggle_show_closed(self) -> None:
        self._show_closed = not self._show_closed
        self.refresh_hierarchy_tree(select_id=self._selected_node_id)

    def _update_hidden_btn_caption(self) -> None:
        if hasattr(self, "tree_hidden_btn"):
            cnt = len(self._hidden_items)
            lbl = "Hide Hidden" if self._show_hidden else "Show Hidden"
            self._set_tree_btn(self.tree_hidden_btn, text=lbl, state=("normal" if (cnt > 0 or self._show_hidden) else "disabled"))
        if hasattr(self, "tree_perm_del_btn"):
            if self._show_hidden:
                self.tree_perm_del_btn.grid()
            else:
                self.tree_perm_del_btn.grid_remove()
        self._update_closed_btn_caption()

    def _toggle_show_hidden(self) -> None:
        self._show_hidden = not self._show_hidden
        self.refresh_hierarchy_tree(select_id=self._selected_node_id)

    def _add_task_to_selected(self, default_item_type: str = "Task") -> None:
        """Create a new Task, Error Report, or Enhancement Request attached to the currently selected parent."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if meta.get("hidden"):
            return
        kind = str(meta.get("kind") or "project")
        default_sched_mode = "Scheduled" if kind == "scheduled_group" else "One-Off"
        if kind in ("project", "workspace", "task"):
            parent_iid = self._selected_node_id
            parent_kind = kind
            parent_lbl = str(meta.get("label") or kind.title())
            parent_db_id = meta.get("db_id")
        else:
            parent_iid = str(meta.get("parent") or "project")
            pmeta = self._node_meta.get(parent_iid) or {"kind": "project", "label": self.pn_v.get().strip() or "Project"}
            parent_kind = str(pmeta.get("kind") or "project")
            parent_lbl = str(pmeta.get("label") or parent_kind.title())
            parent_db_id = pmeta.get("db_id")

        norm_type = default_item_type if default_item_type in WORK_ITEM_TYPES else "Task"
        self._active_task_uid = None
        self._creating_new_task = True
        self._task_parent_ctx = {
            "kind": parent_kind, "iid": parent_iid, "label": parent_lbl,
            "db_id": parent_db_id if parent_kind == "task" else None,
        }
        prev_l = self._loading
        self._loading = True
        try:
            self.tt_v.set("")
            self.t_type_v.set(norm_type)
            self.t_prio_v.set("High" if norm_type in ("Issue", "Error Report") else "Medium")
            self.t_sched_type_v.set(default_sched_mode)
            self.t_sched_cad_v.set("Daily")
            self.t_sched_time_v.set("")
            self.t_status_v.set("Scheduled" if default_sched_mode == "Scheduled" else "Open")
            self._sync_task_schedule_row(auto_status=False)
            areas = tuple(bk.ENHANCEMENT_AREA_ELEMENTS.keys())
            self.t_area_v.set(areas[0] if norm_type != "Task" and areas else "")
            self._sync_task_ui_elements_for_area()
            self.t_dates_v.set("Created: (auto)  |  Closed: —")
            self.tf_v.set("")
            if hasattr(self, "task_desc_txt"):
                self.task_desc_txt.delete("1.0", "end")
            if hasattr(self, "task_notes_txt"):
                self.task_notes_txt.delete("1.0", "end")
            self._task_saved_values = {}
            self.tpl_v.set(STANDARD_ITEM_TEMPLATE)
            self._active_task_tpl = None
            self._render_template_fields("task", None)
            self._panel_errors.pop("task", None)
            self._panel_success.pop("task", None)
            if hasattr(self, "task_parent_var"):
                self.task_parent_var.set(f"Attached Parent: {parent_kind.title()} '{parent_lbl}'")
            self._sync_task_card_header()
        finally:
            self._loading = prev_l
        for k, card in self._detail_cards.items():
            card.pack_forget()
            if k == "task":
                card.pack(fill="both", expand=True, padx=4, pady=2)
        self._set_subtree_enabled(getattr(self, "_task_card", None), True)
        self._set_panel_badge("task", f"New {norm_type} under {parent_kind.title()} '{parent_lbl}' — enter Title & click Verify / Save", "amber")
        try:
            if hasattr(self, "task_title_ent"):
                self.task_title_ent.focus_set()
        except tk.TclError:
            pass

    def _sync_tree_toolbar(self) -> None:
        meta = self._node_meta.get(self._selected_node_id) or {}
        is_hidden = bool(meta.get("hidden"))
        kind = meta.get("kind", "")
        parent_scope = meta.get("parent") or kind
        has_sel = self._selected_node_id in self._node_meta

        can_svc = (not is_hidden) and (kind in ("workspace", "service") or parent_scope == "workspace")
        can_fld = (not is_hidden) and (kind in ("project", "workspace", "task", "service", "folder"))
        can_task = (not is_hidden) and (
            kind in ("project", "workspace", "task", "service", "folder", "scheduled_group") or self.hierarchy_tree.exists("project")
        )
        self._set_tree_btn(self.tree_add_ws_btn, state=("normal" if not is_hidden else "disabled"))
        self._set_tree_btn(self.tree_add_svc_btn, state=("normal" if can_svc else "disabled"))
        self._set_tree_btn(self.tree_add_fld_btn, state=("normal" if can_fld else "disabled"))
        self._set_tree_btn(self.tree_add_task_btn, state=("normal" if can_task else "disabled"))
        if hasattr(self, "tree_add_enh_btn"):
            self._set_tree_btn(self.tree_add_enh_btn, state=("normal" if can_task else "disabled"))

        if is_hidden and has_sel:
            self._set_tree_btn(self.tree_remove_btn, text="Restore", state="normal")
            self._set_tree_btn(self.tree_perm_del_btn, text="Delete Forever", state="normal")
        elif has_sel and kind in ("project", "workspace", "task", "service", "folder"):
            self._set_tree_btn(self.tree_remove_btn, text="Remove", state="normal")
            self._set_tree_btn(self.tree_perm_del_btn, text="Delete Forever", state="disabled")
        else:
            self._set_tree_btn(self.tree_remove_btn, text="Remove", state="disabled")
            self._set_tree_btn(self.tree_perm_del_btn, text="Delete Forever", state="disabled")
        self._update_hidden_btn_caption()

    def _attach_service_to_active(self) -> None:
        if not self.verified.get("llm"):
            return
        self.select_node("workspace")
        self.svc_cb.focus_set()

    def _attach_folder_to_active(self) -> None:
        meta = self._node_meta.get(self._selected_node_id) or {}
        kind = meta.get("kind") or "project"
        scope = kind if kind in ("workspace", "project", "task") else (meta.get("parent") or "project")
        if scope == "project":
            self._append_folder_to(self.pf_extra_v, "Attach Folder to Active Project", "project")
        elif scope == "task":
            self._append_folder_to(self.tf_v, "Attach Folder to Active Task", "task")
        else:
            self._append_folder_to(self.wf_v, "Attach Folder to Active Workspace", "workspace")
        self.refresh_hierarchy_tree(select_id=self._selected_node_id)

    def _remove_selected_child(self, *, confirm: bool = True) -> bool:
        """Soft-delete (hide) ANY selected branch or leaf with a confirmation warning, or restore a selected hidden item."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if not meta:
            return False
        if meta.get("hidden"):
            return self._restore_selected_hidden()
        kind = str(meta.get("kind") or "")
        if kind not in ("project", "workspace", "task", "service", "folder"):
            return False
        label = str(meta.get("label") or kind)
        is_branch = kind in ("project", "workspace", "task")
        if confirm and not getattr(self._app, "_start_hidden", False):
            branch_note = "\nAll child items under this branch will also be hidden." if is_branch else ""
            ans = messagebox.askyesno(
                "Confirm Remove",
                f"Do you really want to remove {kind.title()} '{label}'?{branch_note}\n\n"
                "Removed items are hidden (not permanently deleted) and can be recovered later via 'Show Hidden'.",
                parent=self._app,
            )
            if not ans:
                return False

        now_iso = _dt.datetime.now().isoformat(timespec="seconds")
        parent = str(meta.get("parent") or "project")
        if kind in ("project", "workspace", "task"):
            task_uid = str(meta.get("task_uid") or "")
            if kind == "task" and task_uid:
                for t_item in self._tasks:
                    if t_item.get("uid") == task_uid:
                        t_item["hidden"] = True
                        break
                rec = {
                    "kind": "task", "parent": parent, "task_uid": task_uid,
                    "db_id": meta.get("db_id"), "enh_id": meta.get("enh_id"),
                    "item_type": meta.get("item_type", "Task"),
                    "label": label, "card": "task",
                    "hidden_at": now_iso, "title": label,
                }
                self._hidden_items = [x for x in self._hidden_items if x.get("task_uid") != task_uid]
                self._hidden_items.append(rec)
            else:
                self._hidden_branches.add(kind)
                rec = {
                    "kind": kind, "parent": ("" if kind == "project" else "project"),
                    "label": label, "card": kind, "hidden_at": now_iso,
                    "folder": self.pd_v.get().strip() if kind == "project" else "",
                    "host": self.wh_v.get().strip() if kind == "workspace" else "",
                    "title": self.tt_v.get().strip() if kind == "task" else "",
                }
                self._hidden_items = [x for x in self._hidden_items if not (x.get("kind") == kind and not x.get("task_uid"))]
                self._hidden_items.append(rec)
            if callable(self._on_soft_delete):
                try:
                    self._on_soft_delete(kind, rec)
                except Exception:
                    pass
            next_sel = "project" if kind != "project" and "project" not in self._hidden_branches else "llm"
            self.refresh_hierarchy_tree(select_id=next_sel)
            return True

        idx = int(meta.get("index", -1))
        if kind == "connection" and 0 <= idx < len(self._connections):
            conn_copy = dict(self._connections[idx])
            self._remove_connection(idx)
            rec = {"kind": "connection", "parent": "workspace", "label": label, "connection": conn_copy, "card": "workspace", "hidden_at": now_iso}
            self._hidden_items.append(rec)
            if callable(self._on_soft_delete):
                try:
                    self._on_soft_delete("connection", rec)
                except Exception:
                    pass
            self.refresh_hierarchy_tree(select_id="workspace")
            return True

        if kind == "service" and 0 <= idx < len(self._services):
            svc_copy = dict(self._services[idx])
            self._remove_service(idx)
            rec = {"kind": "service", "parent": "workspace", "label": label, "service": svc_copy, "card": "workspace", "hidden_at": now_iso}
            self._hidden_items.append(rec)
            if callable(self._on_soft_delete):
                try:
                    self._on_soft_delete("service", rec)
                except Exception:
                    pass
            self.refresh_hierarchy_tree(select_id="workspace")
            return True

        if kind == "folder":
            var_map = {"workspace": self.wf_v, "project": self.pf_extra_v, "task": self.tf_v}
            v = var_map.get(parent)
            if v is not None:
                cur = self._split_folders(v.get())
                if 0 <= idx < len(cur):
                    removed_path = cur.pop(idx)
                    v.set("; ".join(cur))
                    self._mark_dirty(parent)
                    rec = {"kind": "folder", "parent": parent, "label": label, "path": removed_path, "card": parent, "hidden_at": now_iso}
                    self._hidden_items.append(rec)
                    if callable(self._on_soft_delete):
                        try:
                            self._on_soft_delete("folder", rec)
                        except Exception:
                            pass
                    self.refresh_hierarchy_tree(select_id=parent)
                    return True
        return False

    def _restore_selected_hidden(self) -> bool:
        """Recover the currently selected hidden branch or leaf back into the Project Hierarchy tree."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if not meta.get("hidden"):
            return False
        hidx = meta.get("hidden_index")
        if hidx is None or not (0 <= int(hidx) < len(self._hidden_items)):
            rec = dict(meta.get("record") or {"kind": meta.get("kind"), "label": meta.get("label")})
        else:
            rec = self._hidden_items.pop(int(hidx))
        kind = str(rec.get("kind") or meta.get("kind") or "")
        parent = str(rec.get("parent") or meta.get("parent") or "project")
        task_uid = str(rec.get("task_uid") or meta.get("task_uid") or "")
        if kind == "task" and task_uid:
            for t_item in self._tasks:
                if t_item.get("uid") == task_uid:
                    t_item["hidden"] = False
                    break
            target_sel = task_uid
        elif kind in ("project", "workspace", "task"):
            self._hidden_branches.discard(kind)
            if kind != "project":
                self._hidden_branches.discard("project")
                self._hidden_items = [x for x in self._hidden_items if not (x.get("kind") == "project" and not x.get("task_uid"))]
            target_sel = kind
        elif kind == "connection":
            self._hidden_branches.discard("project")
            self._hidden_branches.discard("workspace")
            conn = rec.get("connection")
            if isinstance(conn, dict):
                self._connections.append(dict(conn))
                self._render_connections_list()
                self._mark_dirty("workspace")
            target_sel = "workspace"
        elif kind == "service":
            self._hidden_branches.discard("project")
            self._hidden_branches.discard("workspace")
            svc = rec.get("service")
            if isinstance(svc, dict):
                self._services.append(dict(svc))
                self._render_services_list()
                self._mark_dirty("workspace")
            target_sel = "workspace"
        elif kind == "folder":
            self._hidden_branches.discard("project")
            if parent in ("workspace", "task"):
                self._hidden_branches.discard(parent)
            var_map = {"workspace": self.wf_v, "project": self.pf_extra_v, "task": self.tf_v}
            v = var_map.get(parent)
            rpath = str(rec.get("path") or "").strip()
            if v is not None and rpath:
                cur = self._split_folders(v.get())
                if rpath not in cur:
                    cur.append(rpath)
                    v.set("; ".join(cur))
                    self._mark_dirty(parent)
            target_sel = parent
        else:
            target_sel = "project"
        if callable(self._on_restore_deleted):
            try:
                self._on_restore_deleted(kind, rec)
            except Exception:
                pass
        if not self._hidden_items:
            self._show_hidden = False
        self.refresh_hierarchy_tree(select_id=target_sel)
        return True

    def _permanently_delete_selected_hidden(self, *, confirm: bool = True) -> bool:
        """Permanently delete a previously removed/hidden item after explicit user confirmation."""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if not meta.get("hidden"):
            return False
        kind = str(meta.get("kind") or "item")
        label = str(meta.get("label") or kind)
        if confirm and not getattr(self._app, "_start_hidden", False):
            ans = messagebox.askyesno(
                "Permanent Delete",
                f"Permanently delete hidden {kind.title()} '{label}'?\n\n"
                "WARNING: This action is irreversible and cannot be undone.",
                icon="warning",
                parent=self._app,
            )
            if not ans:
                return False
        hidx = meta.get("hidden_index")
        if hidx is not None and 0 <= int(hidx) < len(self._hidden_items):
            rec = self._hidden_items.pop(int(hidx))
        else:
            rec = dict(meta.get("record") or {"kind": kind, "label": label, "db_id": meta.get("db_id")})
        task_uid = str(rec.get("task_uid") or meta.get("task_uid") or "")
        if kind == "task" and task_uid:
            self._tasks = [t for t in self._tasks if t.get("uid") != task_uid and t.get("parent_iid") != task_uid]
        elif kind in ("project", "workspace", "task"):
            self._hidden_branches.discard(kind)
            if kind == "task":
                prev_l = self._loading
                self._loading = True
                try:
                    self.tt_v.set("")
                    self.tf_v.set("")
                finally:
                    self._loading = prev_l
        if callable(self._on_permanent_delete):
            try:
                self._on_permanent_delete(kind, rec)
            except Exception:
                pass
        if not self._hidden_items:
            self._show_hidden = False
        next_sel = "project" if self.hierarchy_tree.exists("project") and kind != "project" else "llm"
        self.refresh_hierarchy_tree(select_id=next_sel)
        return True

    def _add_panel_footer(
        self,
        card: tk.Misc,
        key: str,
        row: int,
        verify_cmd: Callable[[], None],
        *,
        pro_label: str = "",
        pro_cmd: Callable[[], None] | None = None,
    ) -> ttk.Button:
        foot = ttk.Frame(card)
        foot.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        badge = tk.Label(foot, text="Not Verified", bg=UI_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        badge.pack(side="left", fill="x", expand=True)
        self._badge_lbls[key] = badge
        vbtn = ttk.Button(foot, text="Verify / Save", command=verify_cmd, width=14)
        vbtn.pack(side="right")
        if pro_label and pro_cmd is not None:
            ttk.Button(foot, text=pro_label, command=pro_cmd).pack(side="right", padx=(0, 8))
        self._refresh_panel_badge(key)
        return vbtn

    def _build_llm_card(self, parent: tk.Misc) -> None:
        c1 = ttk.LabelFrame(parent, text="AI Model", padding=8)
        self._llm_card = c1
        c1.columnconfigure(1, weight=1)
        c1.columnconfigure(3, weight=1)
        ttk.Label(c1, text="Provider *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        pcb = ttk.Combobox(c1, textvariable=self.pv, values=("openai", "gemini"), state="readonly", width=16)
        pcb.grid(row=0, column=1, sticky="w", padx=(6, 12), pady=3)
        ttk.Label(c1, text="LLM Model *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", pady=3)
        mrow = ttk.Frame(c1)
        mrow.grid(row=0, column=3, sticky="ew", padx=(6, 0), pady=3)
        self.llm_model_cb = ttk.Combobox(mrow, textvariable=self.mv, values=([self.mv.get()] if self.mv.get() else []), state="normal", width=24)
        self.llm_model_cb.pack(side="left", fill="x", expand=True)
        ttk.Button(mrow, text="Refresh", command=self._refresh_models_now, width=8).pack(side="left", padx=(4, 0))
        ttk.Button(mrow, text="Best Local", command=self._pick_best_local, width=10).pack(side="left", padx=(4, 0))
        ttk.Label(c1, text="Base URL:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=3)
        u_ent = ttk.Entry(c1, textvariable=self.uv, width=34)
        u_ent.grid(row=1, column=1, sticky="ew", padx=(6, 12), pady=3)
        ttk.Label(c1, text="API Key:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=3)
        k_ent = ttk.Entry(c1, textvariable=self.kv, show="*", width=28)
        k_ent.grid(row=1, column=3, sticky="ew", padx=(6, 0), pady=3)
        ttk.Label(c1, textvariable=self.mst_v, font=("Segoe UI", 8)).grid(row=2, column=0, columnspan=4, sticky="w", pady=(3, 0))
        self.verify_llm_btn = self._add_panel_footer(
            c1, "llm", 3, self._verify_save_llm,
            pro_label="Manage AI Models", pro_cmd=self._on_open_admin_llm,
        )
        pcb.bind("<<ComboboxSelected>>", self._schedule_refresh)
        self.uv.trace_add("write", self._schedule_refresh)
        self.kv.trace_add("write", self._schedule_refresh)
        u_ent.bind("<FocusOut>", self._schedule_refresh)
        k_ent.bind("<FocusOut>", self._schedule_refresh)

    def _build_workspace_card(self, parent: tk.Misc) -> None:
        col0_w = self._spx(136)
        col2_w = self._spx(116)
        ws_caps = ["This PC", "Add Connection", "Add Service", "Add Folder", "Check / Test", "Verify / Save"]
        if self._on_open_admin_workspaces is not None:
            ws_caps.append("Manage Workspaces")
        w_bw, w_bh = self._measure_uniform_btn_size(ws_caps, min_w=116, min_h=30)
        c2 = ttk.LabelFrame(parent, text="Workspace Details", padding=(16, 14))
        self._ws_card = c2
        c2.columnconfigure(0, minsize=col0_w)
        c2.columnconfigure(1, weight=2)
        c2.columnconfigure(2, minsize=col2_w)
        c2.columnconfigure(3, weight=3)
        c2.rowconfigure(5, weight=1)

        self._ws_lock_bar, self._ws_lock_lbl, self.ws_unlock_btn = self._build_lock_banner(c2, "workspace")
        self._ws_lock_bar.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self._ws_lock_bar.grid_remove()

        self._mk_wrapped_caption(c2, "Workspace Name *:").grid(row=1, column=0, sticky="w", pady=7)
        self.ws_name_ent = ttk.Entry(c2, textvariable=self.wn_v, width=22)
        self.ws_name_ent.grid(row=1, column=1, sticky="ew", padx=(8, 18), pady=7)
        self._mk_wrapped_caption(c2, "Host / IP *:", wrap=self._spx(110)).grid(row=1, column=2, sticky="w", pady=7)
        self.ws_host_ent = ttk.Entry(c2, textvariable=self.wh_v, width=22)
        self.ws_host_ent.grid(row=1, column=3, sticky="ew", padx=(8, 0), pady=7)
        self.ws_host_ent.bind("<FocusOut>", lambda _e: self._on_workspace_host_change())
        self.wh_v.trace_add("write", lambda *_a: self._on_workspace_host_change())

        self._mk_wrapped_caption(c2, "Workspace OS *:").grid(row=2, column=0, sticky="w", pady=7)
        self.ws_os_cb = ttk.Combobox(
            c2, textvariable=self.wo_v,
            values=("Linux", "macOS", "Network Device", "Printer / Peripheral", "Router / Switch / Firewall", "Windows 10", "Windows 11", "Windows Server"),
            state="readonly", width=22,
        )
        self.ws_os_cb.grid(row=2, column=1, sticky="ew", padx=(8, 18), pady=7)
        self.ws_os_cb.bind("<<ComboboxSelected>>", self._on_workspace_os_change)
        self._mk_wrapped_caption(c2, "Protocol / Port:", wrap=self._spx(110)).grid(row=2, column=2, sticky="w", pady=7)
        pr_f = ttk.Frame(c2)
        pr_f.grid(row=2, column=3, sticky="ew", padx=(8, 0), pady=7)
        w_this_pc, self.ws_this_pc_btn = self._make_fixed_action_btn(pr_f, "This PC", self._set_this_pc, px_w=w_bw, px_h=w_bh)
        w_this_pc.pack(side="right", padx=(8, 0))
        self.ws_proto_cb = ttk.Combobox(pr_f, textvariable=self.wp_v, values=("http", "https", "local", "rdp", "ssh-dpapi", "vnc", "winrm", "winrm-https"), state="readonly", width=10)
        self.ws_proto_cb.pack(side="left", fill="x", expand=True)
        self.ws_proto_cb.bind("<<ComboboxSelected>>", self._on_workspace_protocol_change)
        self.ws_port_ent = ttk.Entry(pr_f, textvariable=self.wpt_v, width=7)
        self.ws_port_ent.pack(side="left", padx=(6, 0))

        self._mk_wrapped_caption(c2, "Site / App URL:").grid(row=3, column=0, sticky="w", pady=7)
        self.ws_url_ent = ttk.Entry(c2, textvariable=self.wu_v, width=26)
        self.ws_url_ent.grid(row=3, column=1, sticky="ew", padx=(8, 18), pady=7)
        self._mk_wrapped_caption(c2, "Login Credentials:", wrap=self._spx(110)).grid(row=3, column=2, sticky="w", pady=7)
        cred_f = ttk.Frame(c2)
        cred_f.grid(row=3, column=3, sticky="ew", padx=(8, 0), pady=7)
        self.ws_creds_btn = tk.Button(
            cred_f, text="Login Credentials...", command=self._open_workspace_credentials_dialog,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", padx=8, pady=2,
        )
        self.ws_creds_btn.pack(side="right", padx=(6, 0))
        self._ws_creds_lbl = tk.Label(cred_f, text="Local (Not Needed)", bg=PANE_EN_BG, fg="#555555", font=("Segoe UI", 8, "bold"), anchor="w")
        self._ws_creds_lbl.pack(side="left", fill="x", expand=True)

        # Row 4: OS-Aware Workspace Connections (SSH, RDP, WinRM, VNC, Open Interpreter — distinct from Services)
        self._mk_wrapped_caption(c2, "Connections:").grid(row=4, column=0, sticky="nw", pady=(10, 6))
        conn_col = ttk.Frame(c2)
        conn_col.grid(row=4, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=6)
        self._ws_connections_col = conn_col
        cn_top = ttk.Frame(conn_col)
        cn_top.pack(fill="x")
        self.ws_deploy_oi_btn = tk.Button(
            cn_top, text="Deploy Open Interpreter", command=self._open_deploy_oi_dialog,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#dbeafe", fg="#0c2d57", activebackground="#bfdbfe", padx=8, pady=2,
        )
        self.ws_deploy_oi_btn.pack(side="right", padx=(6, 0))
        w_add_conn, self.add_conn_btn = self._make_fixed_action_btn(cn_top, "Add Connection", self._add_selected_connection, px_w=w_bw, px_h=w_bh)
        w_add_conn.pack(side="right", padx=(8, 0))
        self.conn_port_ent = ttk.Entry(cn_top, textvariable=self.conn_port_v, width=7)
        self.conn_port_ent.pack(side="right", padx=(4, 0))
        ttk.Label(cn_top, text="Port:", font=("Segoe UI", 8, "bold")).pack(side="right", padx=(8, 0))
        self.conn_cb = ttk.Combobox(cn_top, textvariable=self.conn_choice_v, state="readonly", width=26)
        self.conn_cb.pack(side="left", fill="x", expand=True)
        self.conn_cb.bind("<<ComboboxSelected>>", self._on_connection_combo_change)
        self._conn_list_frame = tk.Frame(conn_col, bg=UI_CARD_BG, bd=1, relief="sunken", padx=8, pady=4)
        self._conn_list_frame._keep_bg = True
        self._conn_list_frame.pack(fill="x", pady=(6, 0))

        self._mk_wrapped_caption(c2, "Services:").grid(row=5, column=0, sticky="nw", pady=(10, 7))
        svc_col = ttk.Frame(c2)
        svc_col.grid(row=5, column=1, columnspan=3, sticky="nsew", padx=(8, 0), pady=7)
        self._ws_services_col = svc_col
        s_top = ttk.Frame(svc_col)
        s_top.pack(fill="x")
        w_add_svc, self.add_svc_btn = self._make_fixed_action_btn(s_top, "Add Service", self._add_selected_service, px_w=w_bw, px_h=w_bh)
        w_add_svc.pack(side="right", padx=(8, 0))
        self.svc_port_ent = ttk.Entry(s_top, textvariable=self.svc_port_v, width=7)
        self.svc_port_ent.pack(side="right", padx=(4, 0))
        ttk.Label(s_top, text="Port:", font=("Segoe UI", 8, "bold")).pack(side="right", padx=(8, 0))
        self.svc_cb = ttk.Combobox(s_top, textvariable=self.svc_choice_v, state="readonly", width=28)
        self.svc_cb.pack(side="left", fill="x", expand=True)
        self.svc_cb.bind("<<ComboboxSelected>>", self._on_service_combo_change)

        self._other_svc_row = ttk.Frame(svc_col)
        ttk.Label(self._other_svc_row, text="Name / Brief Description:", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.other_svc_name_ent = ttk.Entry(self._other_svc_row, textvariable=self.other_svc_name_v, width=26)
        self.other_svc_name_ent.pack(side="left", fill="x", expand=True, padx=(6, 10))
        ttk.Label(self._other_svc_row, text="Port:", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.other_svc_port_ent = ttk.Entry(self._other_svc_row, textvariable=self.other_svc_port_v, width=7)
        self.other_svc_port_ent.pack(side="left", padx=(6, 0))
        self._svc_list_frame = tk.Frame(svc_col, bg=UI_CARD_BG, bd=1, relief="sunken", padx=8, pady=6)
        self._svc_list_frame._keep_bg = True
        self._svc_list_frame.pack(fill="both", expand=True, pady=(8, 0))

        self._mk_wrapped_caption(c2, "Workspace Folders:").grid(row=6, column=0, sticky="w", pady=7)
        fr_f = ttk.Frame(c2)
        fr_f.grid(row=6, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=7)
        w_ws_addf, self.ws_add_folder_btn = self._make_fixed_action_btn(
            fr_f, "Add Folder", lambda: self._append_folder_to(self.wf_v, "Add Workspace Folder", "workspace"), px_w=w_bw, px_h=w_bh,
        )
        w_ws_addf.pack(side="right", padx=(8, 0))
        self.ws_folders_ent = ttk.Entry(fr_f, textvariable=self.wf_v, width=40)
        self.ws_folders_ent.pack(side="left", fill="x", expand=True)

        self._build_deployed_capabilities_bar(c2, "workspace", row=7)

        ws_foot = ttk.Frame(c2)
        ws_foot.grid(row=8, column=0, columnspan=4, sticky="ew", pady=(10, 2))
        w_ws_save, self.verify_ws_btn = self._make_fixed_action_btn(ws_foot, "Verify / Save", self._verify_save_workspace, px_w=w_bw, px_h=w_bh, accent=True)
        w_ws_save.pack(side="right")
        w_ws_chk, self.check_ws_btn = self._make_fixed_action_btn(ws_foot, "Check / Test", self._check_test_workspace, px_w=w_bw, px_h=w_bh)
        w_ws_chk.pack(side="right", padx=(0, 8))
        ws_wraps: list[tk.Frame] = [w_this_pc, w_add_conn, w_add_svc, w_ws_addf, w_ws_chk]
        if self._on_open_admin_workspaces is not None:
            w_ws_mgr, self.ws_manage_btn = self._make_fixed_action_btn(ws_foot, "Manage Workspaces", self._on_open_admin_workspaces, px_w=w_bw, px_h=w_bh)
            w_ws_mgr.pack(side="right", padx=(0, 8))
            ws_wraps.append(w_ws_mgr)
        ws_wraps.append(w_ws_save)
        ws_badge = tk.Label(ws_foot, text="Not Verified", bg=PANE_EN_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        ws_badge.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self._badge_lbls["workspace"] = ws_badge

        self.ws_action_btn_wraps: list[tk.Frame] = ws_wraps
        self._refresh_panel_badge("workspace")
        self._refresh_connection_dropdown()
        self._render_connections_list()
        self._refresh_service_dropdown()
        self._render_services_list()

    def _spx(self, logical_px: int) -> int:
        fn = getattr(self._app, "_px", None)
        if callable(fn):
            try:
                return max(1, int(fn(logical_px)))
            except Exception:
                pass
        return int(logical_px)

    def _btn_font(self) -> tkfont.Font:
        if not hasattr(self, "_action_btn_font"):
            self._action_btn_font = tkfont.Font(root=self._app, family="Segoe UI", size=9, weight="bold")
        return self._action_btn_font

    def _measure_uniform_btn_size(
        self,
        captions: list[str] | tuple[str, ...],
        *,
        min_w: int = 116,
        min_h: int = 30,
    ) -> tuple[int, int]:
        """Compute DPI-aware uniform (width, height) guaranteed to fit every caption without clipping."""
        fnt = self._btn_font()
        pad_x = self._spx(22)
        pad_y = self._spx(10)
        widest = max((fnt.measure(str(c)) for c in captions if c), default=0)
        w = max(self._spx(min_w), widest + pad_x)
        h = max(self._spx(min_h), int(fnt.metrics("linespace")) + pad_y)
        return int(w), int(h)

    def _mk_wrapped_caption(self, parent: tk.Misc, text: str, *, wrap: int | None = None) -> ttk.Label:
        eff_wrap = self._spx(130) if wrap is None else int(wrap)
        return ttk.Label(
            parent,
            text=text,
            font=("Segoe UI", 9, "bold"),
            wraplength=eff_wrap,
            justify="left",
            anchor="w",
        )

    def _build_deployed_capabilities_bar(self, parent: ttk.LabelFrame, scope_kind: str, row: int) -> ttk.Frame:
        """Render wrapped 'Skills, Tools and Templates:' caption (col 0) + left-aligned dropdowns & '+ Add / Request' (col 1..3)."""
        cap_lbl = self._mk_wrapped_caption(parent, "Skills, Tools and Templates:")
        cap_lbl.grid(row=row, column=0, sticky="w", pady=(6, 4))
        bar = ttk.Frame(parent)
        bar.grid(row=row, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(4, 4))
        for ci in range(3):
            bar.columnconfigure(ci, weight=1, uniform=f"cap_{scope_kind}")
        bar.columnconfigure(3, weight=0)
        entry: dict[str, Any] = {"frame": bar, "caption_lbl": cap_lbl, "descriptions": {}}
        for idx, (key, label) in enumerate((("skills", "Skills"), ("tools", "Tools"), ("templates", "Templates"))):
            lbl = ttk.Label(bar, text=f"{label} (0)", font=("Segoe UI", 8))
            lbl.grid(row=0, column=idx, sticky="w", padx=(0, 6))
            var = tk.StringVar(value="")
            cb = ttk.Combobox(bar, textvariable=var, values=(), state="readonly", width=15)
            cb.grid(row=1, column=idx, sticky="ew", padx=(0, 6), pady=(1, 0))
            cb.bind("<<ComboboxSelected>>", lambda _e, sk=scope_kind, ak=key, v=var: self._on_capability_selected(sk, ak, v.get()))
            entry[f"{key}_lbl"] = lbl
            entry[f"{key}_v"] = var
            entry[f"{key}_cb"] = cb
        add_btn = tk.Button(
            bar, text="+ Add / Request", font=("Segoe UI", 8, "bold"),
            bg="#e6e6e6", fg="#000000", relief="raised", bd=1, padx=8, pady=2, cursor="hand2",
            command=lambda sk=scope_kind: self._open_capability_request_dialog(sk),
        )
        add_btn.grid(row=1, column=3, sticky="e", padx=(2, 0), pady=(1, 0))
        entry["add_btn"] = add_btn
        self._cap_bars[scope_kind] = entry
        pfx = {"project": "proj", "workspace": "ws", "task": "task"}[scope_kind]
        setattr(self, f"{pfx}_cap_caption_lbl", cap_lbl)
        setattr(self, f"{pfx}_skills_cb", entry["skills_cb"])
        setattr(self, f"{pfx}_tools_cb", entry["tools_cb"])
        setattr(self, f"{pfx}_templates_cb", entry["templates_cb"])
        setattr(self, f"{pfx}_cap_add_btn", add_btn)
        return bar

    def _on_capability_selected(self, scope_kind: str, bucket: str, name: str) -> None:
        if bucket in ("skills", "tools"):
            self._apply_capability_filter(scope_kind)
        info = self._cap_bars.get(scope_kind) or {}
        prefix = {"skills": "skill", "tools": "tool", "templates": "template"}.get(bucket, "skill")
        desc = (info.get("descriptions") or {}).get(f"{prefix}:{name}", "")
        if desc:
            self._set_panel_badge(scope_kind, f"{prefix.title()} '{name}': {desc[:110]}", "blue")

    def _apply_capability_filter(self, scope_kind: str) -> dict[str, Any]:
        """Dynamically filter Tools by the active Skill, and Templates by active Skill + Tool."""
        bar = self._cap_bars.get(scope_kind)
        caps = self._cap_data.get(scope_kind)
        if not bar or not caps:
            return {}
        sel_sk = bar["skills_v"].get().strip()
        sel_tl = bar["tools_v"].get().strip()
        filt = bk.filter_capabilities_for_selection(caps, selected_skill=sel_sk, selected_tool=sel_tl)
        disp_tools = list(filt.get("display_tools") or [])
        disp_tpls = list(filt.get("display_templates") or [])
        tool_opts = (["All Tools"] + disp_tools) if disp_tools else ["(none)"]
        bar["tools_lbl"].configure(text=f"Tools ({len(disp_tools)})")
        bar["tools_cb"].configure(values=tool_opts)
        if bar["tools_v"].get() not in tool_opts:
            bar["tools_v"].set("All Tools" if disp_tools else "(none)")
            if sel_tl and sel_tl != "All Tools":
                filt = bk.filter_capabilities_for_selection(caps, selected_skill=sel_sk, selected_tool="")
                disp_tpls = list(filt.get("display_templates") or [])
        bar["templates_lbl"].configure(text=f"Templates ({len(disp_tpls)})")
        bar["templates_cb"].configure(values=disp_tpls or ["(none)"])
        if bar["templates_v"].get() not in disp_tpls:
            bar["templates_v"].set(disp_tpls[0] if disp_tpls else "(none)")
        return filt

    def _capability_context_for(self, scope_kind: str) -> dict[str, Any]:
        hi_pt, subs = proj.normalize_project_type_and_subcategories(
            self.pt_v.get().strip() or "IT Services", self.get_selected_subcategories(),
        )
        pdir = self.pd_v.get().strip()
        wname = self.wn_v.get().strip() or "This PC"
        trec = self._active_task_record() if hasattr(self, "_active_task_record") else None
        tdir = str((trec or {}).get("task_dir") or "")
        scope_key = pdir if scope_kind == "project" else (wname if scope_kind == "workspace" else (tdir or self.tt_v.get().strip()))
        scope_label = self.pn_v.get().strip() if scope_kind == "project" else (wname if scope_kind == "workspace" else (self.tt_v.get().strip() or "Task"))
        return {
            "project_type": hi_pt,
            "subcategories": subs,
            "workspace_os": self.wo_v.get().strip() or "Windows",
            "connections": list(self._connections or []),
            "services": [str(s.get("name") or s.get("service_name") or "") for s in (self._services or [])],
            "scope_key": scope_key,
            "scope_label": scope_label or scope_kind.title(),
            "project_dir": pdir,
        }

    def refresh_deployed_capabilities(self, scope_kind: str | None = None) -> dict[str, dict[str, Any]]:
        """Populate plain-English Skills / Tools / Templates dropdowns with dynamic Skill -> Tool -> Template filtering."""
        targets = [scope_kind] if scope_kind else list(self._cap_bars.keys())
        out: dict[str, dict[str, Any]] = {}
        for sk in targets:
            bar = self._cap_bars.get(sk)
            if not bar:
                continue
            caps = bk.get_deployed_capabilities(sk, self._capability_context_for(sk), app_root=self._app_root)
            pend = self._pending_attachments.get(sk) or {}
            bar["descriptions"] = dict(caps.get("descriptions") or {})
            for key, kind_s in (("skills", "skill"), ("tools", "tool"), ("templates", "template")):
                vals = list(caps.get(key) or [])
                for extra in pend.get(key) or []:
                    if extra not in vals:
                        vals.append(extra)
                caps[key] = vals
                caps[f"display_{key}"] = [bk.capability_friendly_label(kind_s, v) for v in vals]
            self._cap_data[sk] = caps
            disp_sk = list(caps.get("display_skills") or [])
            sk_opts = (["All Skills"] + disp_sk) if disp_sk else ["(none)"]
            bar["skills_lbl"].configure(text=f"Skills ({len(disp_sk)})")
            bar["skills_cb"].configure(values=sk_opts)
            if bar["skills_v"].get() not in sk_opts:
                bar["skills_v"].set("All Skills" if disp_sk else "(none)")
            self._apply_capability_filter(sk)
            out[sk] = caps
        return out

    def request_capability_for(self, scope_kind: str, asset_kind: str, query: str) -> dict[str, Any]:
        """Attach an existing app Skill/Tool/Template or send a FOSS sourcing request to Cline."""
        ctx = self._capability_context_for(scope_kind)
        res = bk.attach_or_request_capability(
            scope_kind, asset_kind, query,
            scope_key=str(ctx.get("scope_key") or ""), context=ctx, app_root=self._app_root,
        )
        self._last_capability_request = res
        if res.get("action") == "attached":
            bucket = {"skill": "skills", "tool": "tools", "template": "templates"}.get(asset_kind.strip().lower(), "skills")
            aname = str(res.get("asset_name") or "").strip()
            if aname and aname not in self._pending_attachments[scope_kind][bucket]:
                self._pending_attachments[scope_kind][bucket].append(aname)
            self.refresh_deployed_capabilities(scope_kind)
            bar = self._cap_bars.get(scope_kind)
            if bar and aname:
                flbl = bk.capability_friendly_label(asset_kind.strip().lower(), aname)
                if bucket == "skills":
                    bar["skills_v"].set(flbl)
                    self._apply_capability_filter(scope_kind)
                elif bucket == "tools":
                    bar["skills_v"].set("All Skills")
                    self._apply_capability_filter(scope_kind)
                    bar["tools_v"].set(flbl)
                    self._apply_capability_filter(scope_kind)
                else:
                    bar["templates_v"].set(flbl)
            self._set_panel_badge(scope_kind, str(res.get("summary") or "Attached."), "green")
        elif res.get("action") == "ai_request":
            self._set_panel_badge(scope_kind, str(res.get("summary") or "Sent to Cline."), "amber")
            if (not getattr(self._app, "_start_hidden", False)) and callable(self._on_send_to_cline):
                self._on_send_to_cline({
                    "item_type": "Task",
                    "title": f"Deploy FOSS {asset_kind}: {query}",
                    "project_name": self.pn_v.get().strip() or "Project",
                    "project_type": ctx.get("project_type") or "IT Services",
                    "project_folder": ctx.get("project_dir") or str(self._app_root),
                    "description": str(res.get("prompt") or ""),
                    "how_to_check_test": f"Confirm FOSS {asset_kind} '{query}' is deployed, verified, and listed in the {scope_kind.title()} dropdown.",
                })
        return res

    def _open_capability_request_dialog(self, scope_kind: str) -> None:
        """Compact dialog to attach an existing Skill/Tool/Template or request a FOSS AI deployment."""
        dlg = tk.Toplevel(self._app)
        dlg.title(f"Add / Request Skill, Tool, or Template — {scope_kind.title()}")
        dlg.transient(self._app)
        dlg.grab_set()
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm,
            text="Pick an existing Skill, Tool, or Template to attach instantly — or type any new need\nand AI will source/create and deploy a Free & Open Source (FOSS) solution.",
            font=("Segoe UI", 8), justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        cat = bk.list_catalog_assets(self._app_root)
        def _friendly_vals(k_name: str) -> list[str]:
            bkey = {"Skill": "skills", "Tool": "tools", "Template": "templates"}[k_name]
            ak = k_name.lower()
            return sorted({bk.capability_friendly_label(ak, cid) for cid in cat[bkey].keys()}, key=lambda s: s.lower())
        kind_v = tk.StringVar(value="Skill")
        query_v = tk.StringVar(value="")
        ttk.Label(frm, text="Type:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        k_cb = ttk.Combobox(frm, textvariable=kind_v, values=("Skill", "Tool", "Template"), state="readonly", width=18)
        k_cb.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(frm, text="Select or Describe:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
        q_cb = ttk.Combobox(frm, textvariable=query_v, values=_friendly_vals("Skill"), width=44)
        q_cb.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)
        k_cb.bind("<<ComboboxSelected>>", lambda _e: q_cb.configure(values=_friendly_vals(kind_v.get())))
        btns = ttk.Frame(frm)
        btns.grid(row=3, column=0, columnspan=2, sticky="e", pady=(12, 0))
        def _submit() -> None:
            q = query_v.get().strip()
            if not q:
                return
            dlg.destroy()
            self.request_capability_for(scope_kind, kind_v.get(), q)
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Attach / Request", command=_submit).pack(side="right")
        q_cb.focus_set()


    def _build_project_card(self, parent: tk.Misc) -> None:
        col0_w = self._spx(136)
        col2_w = self._spx(136)
        p_bw, p_bh = self._measure_uniform_btn_size(
            ("Browse...", "Sync to GitHub", "GitHub Desktop", "Check / Test", "Verify / Save"),
            min_w=116,
            min_h=30,
        )
        c3 = ttk.LabelFrame(parent, text="Project Details", padding=(16, 12))
        self._proj_card = c3
        c3.columnconfigure(0, minsize=col0_w)
        c3.columnconfigure(1, weight=1, uniform="pcol")
        c3.columnconfigure(2, minsize=col2_w)
        c3.columnconfigure(3, weight=1, uniform="pcol")
        c3.rowconfigure(9, weight=1)

        self._proj_lock_bar, self._proj_lock_lbl, self.proj_unlock_btn = self._build_lock_banner(c3, "project")
        self._proj_lock_bar.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self._proj_lock_bar.grid_remove()

        self._mk_wrapped_caption(c3, "Project Name *:").grid(row=1, column=0, sticky="w", pady=8)
        self.proj_name_ent = ttk.Entry(c3, textvariable=self.pn_v, width=26)
        self.proj_name_ent.grid(row=1, column=1, sticky="ew", padx=(8, 18), pady=8)
        self._mk_wrapped_caption(c3, "Project Type *:").grid(row=1, column=2, sticky="w", pady=8)
        pt_row = ttk.Frame(c3)
        pt_row.grid(row=1, column=3, sticky="ew", padx=(8, 0), pady=8)
        pt_vals = proj.list_project_types(self._custom_project_types)
        if self.pt_v.get().strip() and self.pt_v.get().strip() not in pt_vals:
            pt_vals.append(self.pt_v.get().strip())
        pt_cb = ttk.Combobox(pt_row, textvariable=self.pt_v, values=pt_vals, state="readonly", width=20)
        pt_cb.pack(side="left", fill="x", expand=True)
        self.proj_add_type_btn = tk.Button(
            pt_row, text="+", command=self._add_custom_project_type,
            font=self._btn_font(), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", width=3,
        )
        self.proj_add_type_btn.pack(side="right", padx=(4, 0))
        self.proj_type_cb = pt_cb

        self._mk_wrapped_caption(c3, "Project Folder *:").grid(row=2, column=0, sticky="w", pady=8)
        pd_row = ttk.Frame(c3)
        pd_row.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=8)
        w_p_browse, self.proj_browse_btn = self._make_fixed_action_btn(
            pd_row, "Browse...", self._pick_project_dir, px_w=p_bw, px_h=p_bh,
        )
        w_p_browse.pack(side="right", padx=(8, 0))
        self.proj_dir_ent = ttk.Entry(pd_row, textvariable=self.pd_v, width=42)
        self.proj_dir_ent.pack(side="left", fill="x", expand=True)

        self._mk_wrapped_caption(c3, "Project Template:").grid(row=3, column=0, sticky="w", pady=8)
        self.ptpl_cb = ttk.Combobox(c3, textvariable=self.ptpl_v, state="readonly", width=44)
        self.ptpl_cb.grid(row=3, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=8)
        self.ptpl_cb.bind("<<ComboboxSelected>>", lambda _e: None if self.is_key_fields_locked("project") else self._on_template_selected("project"))

        # Row 4: Skills, Tools and Templates bar directly under Project Template (left edge of Skills aligned with col 1)
        self._build_deployed_capabilities_bar(c3, "project", row=4)

        # Row 5: Compact 3-column Focus Areas (starter bundles driving Skills, Tools & Templates above)
        self._mk_wrapped_caption(c3, "Project Focus Areas:").grid(row=5, column=0, sticky="nw", pady=(6, 4))
        self._proj_subcats_frame = ttk.Frame(c3)
        self._proj_subcats_frame.grid(row=5, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(4, 4))
        for _ci in range(3):
            self._proj_subcats_frame.columnconfigure(_ci, weight=1)

        # Row 6: User-Friendly Project Summary (multi-line, readable) + Clear Plain-English Options
        self._proj_scope_caption_lbl = self._mk_wrapped_caption(c3, "Project Summary & Options:")
        self._proj_scope_caption_lbl.grid(row=6, column=0, sticky="nw", pady=(4, 4))
        scope_box = ttk.Frame(c3)
        scope_box.grid(row=6, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(4, 4))
        sc_top = ttk.Frame(scope_box)
        sc_top.pack(fill="x")
        sc_txt_wrap = ttk.Frame(sc_top)
        sc_txt_wrap.pack(side="left", fill="x", expand=True)
        self.proj_scope_txt = tk.Text(
            sc_txt_wrap, height=3, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
        )
        sc_sb = ttk.Scrollbar(sc_txt_wrap, orient="vertical", command=self.proj_scope_txt.yview)
        self.proj_scope_txt.configure(yscrollcommand=sc_sb.set)
        self.proj_scope_txt.pack(side="left", fill="both", expand=True)
        sc_sb.pack(side="right", fill="y")
        self.proj_scope_ent = self.proj_scope_txt
        init_scope_txt = self._format_scope_for_display(self.p_scope_v.get())
        if init_scope_txt:
            self.proj_scope_txt.insert("1.0", init_scope_txt)
        self.proj_scope_txt.bind("<KeyRelease>", self._on_scope_text_key)
        self.p_scope_v.trace_add("write", self._on_scope_var_changed)

        sc_btns = ttk.Frame(sc_top)
        sc_btns.pack(side="right", fill="y", padx=(6, 0))
        self.proj_ai_provision_btn = tk.Button(
            sc_btns, text="Auto-Setup Tools", command=self._run_ai_scope_provisioning,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#dbeafe", fg="#0c2d57", activebackground="#bfdbfe", padx=8, pady=2,
        )
        self.proj_ai_provision_btn.pack(fill="x", pady=(0, 3))
        self.proj_add_sub_btn = tk.Button(
            sc_btns, text="+ Sub-Project", command=lambda: self._on_add_subproject() if callable(self._on_add_subproject) else None,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", padx=8, pady=2,
        )
        if callable(self._on_add_subproject):
            self.proj_add_sub_btn.pack(fill="x")
        sc_opt = ttk.Frame(scope_box)
        sc_opt.pack(fill="x", pady=(5, 0))
        self.proj_standalone_chk = ttk.Checkbutton(
            sc_opt, text="Package as Standalone Windows App",
            variable=self.p_standalone_v, command=self._on_standalone_toggle,
        )
        self.proj_standalone_chk.pack(side="left")
        self.proj_build_exe_btn = tk.Button(
            sc_opt, text="Build Windows App (.exe)", command=self._trigger_build_standalone_exe,
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#dcfce7", fg="#14532d", activebackground="#bbf7d0", padx=8, pady=1,
        )
        if callable(self._on_build_standalone_exe):
            self.proj_build_exe_btn.pack(side="left", padx=(8, 0))
            self._sync_build_exe_btn()
        self._proj_ide_wrap = ttk.Frame(sc_opt)
        ttk.Label(self._proj_ide_wrap, text="Code Editor:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(12, 4))
        self.proj_ide_cb = ttk.Combobox(
            self._proj_ide_wrap, textvariable=self.p_ide_v, values=list(proj.PREFERRED_IDES), state="readonly", width=18,
        )
        self.proj_ide_cb.pack(side="left")
        self._render_project_subcategories()

        self._proj_ai_row = ttk.Frame(c3)
        self._mk_wrapped_caption(self._proj_ai_row, "Describe Project:").pack(side="left")
        w_p_gen, self.proj_ai_gen_btn = self._make_fixed_action_btn(
            self._proj_ai_row, "Generate Template", lambda: self._run_ai_template("project"), px_w=p_bw, px_h=p_bh,
        )
        w_p_gen.pack(side="right", padx=(6, 0))
        self.proj_ai_save_chk = ttk.Checkbutton(self._proj_ai_row, text="Save", variable=self.proj_ai_save_v)
        self.proj_ai_save_chk.pack(side="right", padx=(6, 0))
        self.proj_ai_desc_ent = ttk.Entry(self._proj_ai_row, textvariable=self.proj_ai_desc_v, width=32)
        self.proj_ai_desc_ent.pack(side="left", fill="x", expand=True, padx=(8, 0))

        self._proj_ai_status_lbl = ttk.Label(c3, textvariable=self.proj_ai_status_v, font=("Segoe UI", 8))
        self._proj_fields_frame = ttk.Frame(c3)
        self._proj_fields_frame.grid(row=9, column=0, columnspan=4, sticky="nsew", pady=(4, 6))
        self._proj_fields_frame.columnconfigure(0, minsize=col0_w)
        self._proj_fields_frame.columnconfigure(1, weight=1, uniform="pcol")
        self._proj_fields_frame.columnconfigure(2, minsize=col2_w)
        self._proj_fields_frame.columnconfigure(3, weight=1, uniform="pcol")
        self._build_project_github_and_footer(c3, pt_cb, [w_p_browse], btn_w=p_bw, btn_h=p_bh)

    def _build_project_github_and_footer(
        self,
        c3: ttk.LabelFrame,
        pt_cb: ttk.Combobox,
        leading_wraps: list[tk.Frame],
        *,
        btn_w: int = 160,
        btn_h: int = 34,
    ) -> None:
        # GitHub Repository rows placed directly on the same 4-column grid (no nested frame offset, no hide/unhide)
        gh_hdr = ttk.Frame(c3)
        gh_hdr.grid(row=10, column=0, columnspan=4, sticky="ew", pady=(10, 4))
        ttk.Label(gh_hdr, text="GitHub Repository", font=("Segoe UI", 9, "bold"), foreground="#0c2d57").pack(side="left")
        ttk.Separator(gh_hdr, orient="horizontal").pack(side="left", fill="x", expand=True, padx=(10, 0))
        self._gh_box = gh_hdr

        self._mk_wrapped_caption(c3, "GitHub Repo URL:").grid(row=11, column=0, sticky="w", pady=7)
        self.proj_gh_url_ent = ttk.Entry(c3, textvariable=self.pg_url_v, width=48)
        self.proj_gh_url_ent.grid(row=11, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=7)

        self._mk_wrapped_caption(c3, "GitHub Folder:").grid(row=12, column=0, sticky="w", pady=7)
        gh_dir_row = ttk.Frame(c3)
        gh_dir_row.grid(row=12, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=7)
        w_gh_browse, self.proj_gh_browse_btn = self._make_fixed_action_btn(
            gh_dir_row, "Browse...", self._pick_github_dir, px_w=btn_w, px_h=btn_h,
        )
        w_gh_browse.pack(side="right", padx=(8, 0))
        self.proj_gh_dir_ent = ttk.Entry(gh_dir_row, textvariable=self.pg_dir_v, width=40)
        self.proj_gh_dir_ent.pack(side="left", fill="x", expand=True)

        # Row 13: Full-width GitHub status text (never collides with or crushes action buttons)
        self._mk_wrapped_caption(c3, "GitHub Status:").grid(row=13, column=0, sticky="w", pady=(7, 3))
        self.proj_gh_status_lbl = tk.Label(
            c3, textvariable=self.pg_status_v, bg=PANE_EN_BG, fg="#334155",
            font=("Segoe UI", 8), anchor="w", justify="left",
        )
        self.proj_gh_status_lbl.grid(row=13, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(7, 3))

        # Row 14: Right-aligned GitHub action buttons — Sync to GitHub (auto-audits) | GitHub Desktop
        gh_act = ttk.Frame(c3)
        gh_act.grid(row=14, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=(2, 6))
        self._gh_act_bar = gh_act
        w_gh_desk, self.proj_gh_desktop_btn = self._make_fixed_action_btn(
            gh_act, "GitHub Desktop", self._open_project_github_desktop, px_w=btn_w, px_h=btn_h,
        )
        w_gh_desk.pack(side="right")
        w_gh_sync, self.proj_gh_sync_btn = self._make_fixed_action_btn(
            gh_act, "Sync to GitHub", self._sync_project_to_github, px_w=btn_w, px_h=btn_h,
        )
        w_gh_sync.pack(side="right", padx=(0, 8))

        # Row 15: Clean Footer Action Bar (pack right-side buttons BEFORE expanding status badge so buttons never shrink)
        p_foot = ttk.Frame(c3)
        p_foot.grid(row=15, column=0, columnspan=4, sticky="ew", pady=(8, 2))
        w_p_save, self.verify_proj_btn = self._make_fixed_action_btn(
            p_foot, "Verify / Save", self._verify_save_project, px_w=btn_w, px_h=btn_h, accent=True,
        )
        w_p_save.pack(side="right")
        w_p_chk, self.check_proj_btn = self._make_fixed_action_btn(
            p_foot, "Check / Test", self._check_test_project_folders, px_w=btn_w, px_h=btn_h,
        )
        w_p_chk.pack(side="right", padx=(0, 8))
        p_badge = tk.Label(p_foot, text="Not Verified", bg=PANE_EN_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        p_badge.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self._badge_lbls["project"] = p_badge

        self.proj_action_btn_wraps: list[tk.Frame] = list(leading_wraps) + [
            w_gh_browse, w_gh_sync, w_gh_desk, w_p_chk, w_p_save,
        ]
        self._refresh_panel_badge("project")
        pt_cb.bind("<<ComboboxSelected>>", self._on_project_type_change)
        self._refresh_github_status_label()
        self._sync_github_button_states()

    def _pick_github_dir(self) -> None:
        init_d = self.pg_dir_v.get().strip() or r"C:\Development\GitHub"
        d = filedialog.askdirectory(parent=self._app, title="Select Local GitHub Repository Folder", initialdir=init_d if Path(init_d).is_dir() else str(self._app_root))
        if d:
            self.pg_dir_v.set(d)
            self._refresh_github_status_label()
            self._sync_github_button_states()
            self._mark_dirty("project")

    @staticmethod
    def _set_action_btn_enabled(btn: tk.Button | None, enabled: bool) -> None:
        if btn is None or not btn.winfo_exists():
            return
        target_st = "normal" if enabled else "disabled"
        try:
            if str(btn.cget("state")) != target_st:
                btn.configure(state=target_st)
            btn.configure(
                bg=("#e6e6e6" if enabled else "#f4f4f4"),
                fg=("#000000" if enabled else "#888888"),
                relief=("raised" if enabled else "flat"),
                cursor=("hand2" if enabled else "arrow"),
            )
        except tk.TclError:
            pass

    def _sync_github_button_states(self) -> None:
        gdir = self.pg_dir_v.get().strip() if hasattr(self, "pg_dir_v") else ""
        sync_ok = bool(gdir) and Path(gdir).is_dir()
        ghd_ok = bool(bk.find_github_desktop_exe())
        self._set_action_btn_enabled(getattr(self, "proj_gh_sync_btn", None), sync_ok)
        self._set_action_btn_enabled(getattr(self, "proj_gh_desktop_btn", None), ghd_ok)

    def _refresh_github_status_label(self) -> None:
        gdir = self.pg_dir_v.get().strip()
        if not gdir:
            self.pg_status_v.set("Optional: set GitHub Repo URL & local GitHub Desktop folder.")
            self._sync_github_button_states()
            return
        try:
            st = bk.get_github_repo_status(gdir, app_root=self._app_root)
            self.pg_status_v.set(st.get("summary") or "Ready")
        except Exception as ex:
            self.pg_status_v.set(f"Git check: {ex}")
        self._sync_github_button_states()

    def _sync_project_to_github(self) -> dict[str, Any] | None:
        pdir = self.pd_v.get().strip()
        gdir = self.pg_dir_v.get().strip()
        gurl = self.pg_url_v.get().strip()
        if not pdir or not gdir:
            self._report_panel_validation("project", False, "Set both Project Folder and an existing GitHub Folder before syncing.")
            return None
        if not Path(gdir).is_dir():
            self._report_panel_validation("project", False, f"GitHub Folder does not exist: {gdir}")
            return None
        res = bk.sync_workspace_to_github_folder(
            pdir, gdir, remote_url=gurl, app_root=self._app_root, require_existing_dest=True,
        )
        self.pg_status_v.set(str(res.get("summary") or ""))
        self._report_panel_validation("project", bool(res.get("ok")), str(res.get("summary") or ""))
        return res

    def _open_project_github_desktop(self) -> None:
        if not bk.find_github_desktop_exe():
            self._sync_github_button_states()
            return
        target = self.pg_dir_v.get().strip() or self.pd_v.get().strip()
        ok, msg = bk.open_in_github_desktop(target)
        self.pg_status_v.set(msg)
        if not ok:
            self._report_panel_validation("project", False, msg)

    def _make_fixed_action_btn(
        self,
        parent: tk.Misc,
        text: str,
        cmd: Callable[[], Any],
        *,
        px_w: int = 120,
        px_h: int = 34,
        accent: bool = False,
    ) -> tuple[tk.Frame, tk.Button]:
        fnt = self._btn_font()
        eff_w = max(int(px_w), fnt.measure(text) + self._spx(22))
        eff_h = max(int(px_h), int(fnt.metrics("linespace")) + self._spx(10))
        wrap = tk.Frame(parent, width=eff_w, height=eff_h, bg=PANE_EN_BG)
        wrap.pack_propagate(False)
        bg = "#dbeafe" if accent else "#e6e6e6"
        fg = "#0c2d57" if accent else "#000000"
        act = "#bfdbfe" if accent else "#d6d6d6"
        btn = tk.Button(
            wrap, text=text, command=cmd,
            font=fnt, relief="raised", bd=1, cursor="hand2",
            bg=bg, fg=fg, activebackground=act, activeforeground=fg,
        )
        btn.pack(fill="both", expand=True)
        return wrap, btn

    def _build_task_card(self, parent: tk.Misc) -> None:
        col0_w = self._spx(136)
        c4 = ttk.LabelFrame(parent, text="Task Details", padding=(14, 10))
        self._task_card = c4
        c4.columnconfigure(0, minsize=col0_w)
        c4.columnconfigure(1, weight=1)
        c4.columnconfigure(3, weight=1)
        c4.rowconfigure(7, weight=2)
        c4.rowconfigure(9, weight=1)

        top_bar = ttk.Frame(c4)
        top_bar.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self.task_parent_var = tk.StringVar(value="Attached Parent: Project")
        self.task_parent_lbl = tk.Label(
            top_bar, textvariable=self.task_parent_var, bg="#e8eef6", fg="#0c2d57",
            font=("Segoe UI", 10, "bold"), anchor="w", padx=8, pady=4,
        )
        self.task_parent_lbl._keep_bg = True
        self.task_parent_lbl.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(
            top_bar, textvariable=self.t_dates_v, bg=PANE_EN_BG, fg="#495057",
            font=("Segoe UI", 9), anchor="e",
        ).pack(side="right")

        meta_row = ttk.Frame(c4)
        meta_row.grid(row=1, column=0, columnspan=4, sticky="ew", pady=4)
        meta_row.columnconfigure(0, minsize=col0_w)
        for ci in (1, 3, 5):
            meta_row.columnconfigure(ci, weight=1)
        self._mk_wrapped_caption(meta_row, "Item Type *:").grid(row=0, column=0, sticky="w")
        self.task_type_cb = ttk.Combobox(
            meta_row, textvariable=self.t_type_v, values=WORK_ITEM_TYPES, state="readonly", width=20,
        )
        self.task_type_cb.grid(row=0, column=1, sticky="ew", padx=(8, 12))
        self.task_type_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_card_header())

        ttk.Label(meta_row, text="Priority:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w")
        self.task_prio_cb = ttk.Combobox(
            meta_row, textvariable=self.t_prio_v, values=WORK_ITEM_PRIORITIES, state="readonly", width=11,
        )
        self.task_prio_cb.grid(row=0, column=3, sticky="ew", padx=(6, 12))

        ttk.Label(meta_row, text="Status:", font=("Segoe UI", 9, "bold")).grid(row=0, column=4, sticky="w")
        self.task_status_cb = ttk.Combobox(
            meta_row, textvariable=self.t_status_v, values=WORK_ITEM_STATUSES, state="readonly", width=13,
        )
        self.task_status_cb.grid(row=0, column=5, sticky="ew", padx=(6, 0))
        self.task_status_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_card_header())

        self._mk_wrapped_caption(c4, "Title / Summary *:").grid(row=2, column=0, sticky="w", pady=5)
        self.task_title_ent = ttk.Entry(c4, textvariable=self.tt_v, width=48)
        self.task_title_ent.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=5)

        self._mk_wrapped_caption(c4, "Application Area:").grid(row=3, column=0, sticky="w", pady=4)
        areas = ("",) + tuple(sorted(bk.ENHANCEMENT_AREA_ELEMENTS.keys(), key=lambda s: s.lower()))
        self.task_area_cb = ttk.Combobox(
            c4, textvariable=self.t_area_v, values=areas, state="readonly", width=22,
        )
        self.task_area_cb.grid(row=3, column=1, sticky="ew", padx=(8, 12), pady=4)
        self.task_area_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_ui_elements_for_area())

        ttk.Label(c4, text="UI Element:", font=("Segoe UI", 9, "bold")).grid(row=3, column=2, sticky="w", pady=4)
        self.task_elem_cb = ttk.Combobox(
            c4, textvariable=self.t_elem_v, values=("",), state="readonly", width=22,
        )
        self.task_elem_cb.grid(row=3, column=3, sticky="ew", padx=(6, 0), pady=4)

        self._mk_wrapped_caption(c4, "Template:").grid(row=4, column=0, sticky="w", pady=4)
        self.tpl_cb = ttk.Combobox(c4, textvariable=self.tpl_v, state="readonly", width=44)
        self.tpl_cb.grid(row=4, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=4)
        self.tpl_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_template_selected("task"))

        # Compact Schedule row: One-Off vs. Scheduled (Cadence + optional Time shown only when Scheduled)
        self._mk_wrapped_caption(c4, "Task Mode:").grid(row=5, column=0, sticky="w", pady=4)
        sched_row = ttk.Frame(c4)
        sched_row.grid(row=5, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=4)
        self.task_sched_type_cb = ttk.Combobox(
            sched_row, textvariable=self.t_sched_type_v, values=TASK_SCHEDULE_TYPES, state="readonly", width=13,
        )
        self.task_sched_type_cb.pack(side="left")
        self.task_sched_type_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_task_schedule_row(auto_status=True))
        self._task_sched_opts = ttk.Frame(sched_row)
        ttk.Label(self._task_sched_opts, text="Cadence:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 6))
        self.task_sched_cad_cb = ttk.Combobox(
            self._task_sched_opts, textvariable=self.t_sched_cad_v, values=TASK_SCHEDULE_CADENCES, state="readonly", width=12,
        )
        self.task_sched_cad_cb.pack(side="left")
        ttk.Label(self._task_sched_opts, text="At (opt):", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 6))
        self.task_sched_time_ent = ttk.Entry(self._task_sched_opts, textvariable=self.t_sched_time_v, width=12)
        self.task_sched_time_ent.pack(side="left")
        self._sync_task_schedule_row(auto_status=False)

        t_bw, t_bh = self._measure_uniform_btn_size(
            ("Add Folder", "Check / Test", "Verify / Save", "Mark Closed", "Reopen", "Send to Cline", "Diagnose & Repair"),
            min_w=116,
            min_h=30,
        )
        self._task_ai_row = ttk.Frame(c4)
        ttk.Label(self._task_ai_row, text="Describe Item:", font=("Segoe UI", 8, "bold")).pack(side="left")
        w_t_gen, self.task_ai_gen_btn = self._make_fixed_action_btn(
            self._task_ai_row, "Generate Template", lambda: self._run_ai_template("task"), px_w=t_bw, px_h=t_bh,
        )
        w_t_gen.pack(side="right", padx=(6, 0))
        ttk.Checkbutton(self._task_ai_row, text="Save", variable=self.task_ai_save_v).pack(side="right", padx=(6, 0))
        ttk.Entry(self._task_ai_row, textvariable=self.task_ai_desc_v, width=36).pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._task_ai_status_lbl = ttk.Label(c4, textvariable=self.task_ai_status_v, font=("Segoe UI", 8))

        self._build_task_card_body(c4, col0_w=col0_w, btn_w=t_bw, btn_h=t_bh)

    def _build_task_card_body(self, c4: ttk.LabelFrame, *, col0_w: int = 180, btn_w: int = 140, btn_h: int = 34) -> None:
        self._mk_wrapped_caption(c4, "Details / Description:").grid(row=7, column=0, sticky="nw", pady=5)
        desc_wrap = ttk.Frame(c4)
        desc_wrap.grid(row=7, column=1, columnspan=3, sticky="nsew", padx=(8, 0), pady=5)
        desc_wrap.columnconfigure(0, weight=1)
        desc_wrap.rowconfigure(0, weight=1)
        self.task_desc_txt = tk.Text(
            desc_wrap, height=3, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
        )
        desc_sb = ttk.Scrollbar(desc_wrap, orient="vertical", command=self.task_desc_txt.yview)
        self.task_desc_txt.configure(yscrollcommand=desc_sb.set)
        self.task_desc_txt.grid(row=0, column=0, sticky="nsew")
        desc_sb.grid(row=0, column=1, sticky="ns")
        self.task_desc_txt.bind("<KeyRelease>", lambda _e: self._mark_dirty("task"))

        self._task_fields_frame = ttk.Frame(c4)
        self._task_fields_frame.grid(row=8, column=0, columnspan=4, sticky="ew", pady=(2, 2))
        self._task_fields_frame.columnconfigure(0, minsize=col0_w)
        self._task_fields_frame.columnconfigure(1, weight=1)

        self.task_check_test_lbl = self._mk_wrapped_caption(c4, "How to Check / Test:")
        self.task_check_test_lbl.grid(row=9, column=0, sticky="nw", pady=5)
        notes_wrap = ttk.Frame(c4)
        notes_wrap.grid(row=9, column=1, columnspan=3, sticky="nsew", padx=(8, 0), pady=5)
        notes_wrap.columnconfigure(0, weight=1)
        notes_wrap.rowconfigure(0, weight=1)
        self.task_notes_txt = tk.Text(
            notes_wrap, height=2, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
        )
        self.task_check_test_txt = self.task_notes_txt
        notes_sb = ttk.Scrollbar(notes_wrap, orient="vertical", command=self.task_notes_txt.yview)
        self.task_notes_txt.configure(yscrollcommand=notes_sb.set)
        self.task_notes_txt.grid(row=0, column=0, sticky="nsew")
        notes_sb.grid(row=0, column=1, sticky="ns")
        self.task_notes_txt.bind("<KeyRelease>", lambda _e: self._mark_dirty("task"))

        self._mk_wrapped_caption(c4, "Attached Folders:").grid(row=10, column=0, sticky="w", pady=5)
        tf_row = ttk.Frame(c4)
        tf_row.grid(row=10, column=1, columnspan=3, sticky="ew", padx=(8, 0), pady=5)
        w_add_fld, self.task_add_folder_btn = self._make_fixed_action_btn(
            tf_row, "Add Folder", lambda: self._append_folder_to(self.tf_v, "Add Folder", "task"), px_w=btn_w, px_h=btn_h,
        )
        w_add_fld.pack(side="right", padx=(8, 0))
        self.task_folders_ent = ttk.Entry(tf_row, textvariable=self.tf_v, width=42)
        self.task_folders_ent.pack(side="left", fill="x", expand=True)

        self._build_deployed_capabilities_bar(c4, "task", row=11)

        foot = ttk.Frame(c4)
        foot.grid(row=12, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        w_send, self.send_to_cline_btn = self._make_fixed_action_btn(foot, "Send to Cline", self._send_active_task_to_cline, px_w=btn_w, px_h=btn_h, accent=True)
        w_send.pack(side="right")
        w_close, self.task_close_reopen_btn = self._make_fixed_action_btn(foot, "Mark Closed", self._toggle_task_closed, px_w=btn_w, px_h=btn_h)
        w_close.pack(side="right", padx=(0, 6))
        w_tchk, self.check_task_btn = self._make_fixed_action_btn(foot, "Check / Test", self._check_test_task, px_w=btn_w, px_h=btn_h)
        w_tchk.pack(side="right", padx=(0, 6))
        w_save, self.verify_task_btn = self._make_fixed_action_btn(foot, "Verify / Save", self._verify_save_task, px_w=btn_w, px_h=btn_h)
        w_save.pack(side="right", padx=(0, 6))
        badge = tk.Label(foot, text="Not Verified", bg=PANE_EN_BG, fg=BRAG_HEX["amber"], font=("Segoe UI", 8, "bold"), anchor="w")
        badge.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._badge_lbls["task"] = badge
        self.task_action_btn_wraps: list[tk.Frame] = [w_add_fld, w_save, w_tchk, w_close, w_send]
        self.t_type_v.trace_add("write", lambda *_a: self._sync_task_card_header())
        self._refresh_panel_badge("task")
        self._sync_templates_for_context()
        self._sync_task_card_header()

    # --- Sequential Pane Lock & Shading Helpers (i: LLM -> ii: Workspace -> iii: Project -> Task) ---
    @staticmethod
    def _set_subtree_enabled(widget: tk.Misc | None, enabled: bool) -> None:
        if widget is None or not widget.winfo_exists():
            return
        prefix = "EnabledPane" if enabled else "DisabledPane"
        bg_hex = PANE_EN_BG if enabled else PANE_DIS_BG
        if isinstance(widget, ttk.LabelFrame):
            try:
                widget.configure(style=f"{prefix}.TLabelframe")
            except tk.TclError:
                pass
        for ch in widget.winfo_children():
            if isinstance(ch, ttk.Frame):
                try:
                    ch.configure(style=f"{prefix}.TFrame")
                except tk.TclError:
                    pass
            elif isinstance(ch, ttk.Label):
                try:
                    ch.configure(style=f"{prefix}.TLabel")
                except tk.TclError:
                    pass
            elif isinstance(ch, ttk.Checkbutton):
                try:
                    ch.configure(style=f"{prefix}.TCheckbutton")
                except tk.TclError:
                    pass
            elif isinstance(ch, tk.Label) and not getattr(ch, "_keep_bg", False):
                try:
                    ch.configure(bg=bg_hex)
                except tk.TclError:
                    pass
            if isinstance(ch, (ttk.Entry, ttk.Combobox, ttk.Button, ttk.Checkbutton, tk.Entry, tk.Text, tk.Button)):
                if not hasattr(ch, "_enabled_state"):
                    cur_st = str(ch.cget("state"))
                    ch._enabled_state = "readonly" if cur_st == "readonly" else "normal"
                target_st = ch._enabled_state if enabled else "disabled"
                try:
                    if str(ch.cget("state")) != target_st:
                        ch.configure(state=target_st)
                    if isinstance(ch, tk.Text):
                        t_bg = "#ffffff" if enabled else "#e8e8e8"
                        t_fg = PANE_EN_FG if enabled else PANE_DIS_FG
                        if str(ch.cget("bg")) != t_bg or str(ch.cget("fg")) != t_fg:
                            ch.configure(bg=t_bg, fg=t_fg)
                except tk.TclError:
                    pass
            SharedConsoleSetupForm._set_subtree_enabled(ch, enabled)

    def _build_lock_banner(self, parent: tk.Misc, card_key: str) -> tuple[tk.Frame, tk.Label, tk.Button]:
        bar = tk.Frame(parent, bg="#fff8e6", bd=1, relief="solid", padx=8, pady=4)
        bar._keep_bg = True
        lbl = tk.Label(bar, text="", bg="#fff8e6", fg="#7c4a03", font=("Segoe UI", 8, "bold"), anchor="w", justify="left")
        lbl._keep_bg = True
        btn = tk.Button(
            bar, text="Unlock Key Fields",
            command=lambda k=card_key: self._toggle_key_fields_lock(k),
            font=("Segoe UI", 8, "bold"), relief="raised", bd=1, cursor="hand2",
            bg="#e6e6e6", fg="#000000", activebackground="#d6d6d6", activeforeground="#000000", padx=8, pady=1,
        )
        btn._keep_bg = True
        btn.pack(side="right", padx=(8, 0))
        lbl.pack(side="left", fill="x", expand=True)
        return bar, lbl, btn

    def _active_tasks(self) -> list[dict[str, Any]]:
        by_uid = {str(t.get("uid") or ""): t for t in self._tasks}
        out: list[dict[str, Any]] = []
        for t in self._tasks:
            cur: dict[str, Any] | None = t
            seen: set[str] = set()
            is_hid = False
            while cur is not None:
                if cur.get("hidden"):
                    is_hid = True
                    break
                p_iid = str(cur.get("parent_iid") or "")
                if p_iid in by_uid and p_iid not in seen:
                    seen.add(p_iid)
                    cur = by_uid[p_iid]
                else:
                    break
            if not is_hid:
                out.append(t)
        return out

    def has_active_tasks(self) -> bool:
        return bool(self._active_tasks())

    def is_key_fields_locked(self, card_key: str) -> bool:
        return self.has_active_tasks() and not bool(self._key_fields_unlocked.get(card_key, False))

    def _key_widgets_for(self, card_key: str) -> list[tk.Widget]:
        attrs = (
            ("proj_name_ent", "proj_type_cb", "proj_dir_ent", "proj_browse_btn", "ptpl_cb", "proj_ai_desc_ent", "proj_ai_save_chk", "proj_ai_gen_btn")
            if card_key == "project"
            else ("ws_name_ent", "ws_host_ent", "ws_os_cb", "ws_proto_cb", "ws_port_ent", "ws_this_pc_btn", "ws_url_ent")
        )
        return [w for a in attrs if (w := getattr(self, a, None)) is not None and w.winfo_exists()]

    def _toggle_key_fields_lock(self, card_key: str, *, confirm: bool = True) -> bool:
        if not self.has_active_tasks():
            self._key_fields_unlocked[card_key] = False
            self._apply_key_field_locks()
            return False
        if not self._key_fields_unlocked.get(card_key, False):
            if confirm:
                label = "Project" if card_key == "project" else "Workspace"
                ok = messagebox.askyesno(
                    f"Unlock Key {label} Details?",
                    f"This project already has active Task(s).\n\n"
                    f"Changing key {label} details (Name, Type, Folder, Template, Host, or OS) "
                    f"may affect existing task links or templates.\n\n"
                    f"Unlock key {label} fields for intentional editing?",
                    parent=self._app,
                )
                if not ok:
                    return False
            self._key_fields_unlocked[card_key] = True
        else:
            self._key_fields_unlocked[card_key] = False
        self._apply_key_field_locks()
        return True

    def _apply_key_field_locks(self) -> None:
        n_tasks = len(self._active_tasks())
        has_tasks = n_tasks > 0
        if not has_tasks:
            self._key_fields_unlocked["project"] = False
            self._key_fields_unlocked["workspace"] = False
        for card_key, label, bar_attr, lbl_attr, btn_attr in (
            ("project", "Project", "_proj_lock_bar", "_proj_lock_lbl", "proj_unlock_btn"),
            ("workspace", "Workspace", "_ws_lock_bar", "_ws_lock_lbl", "ws_unlock_btn"),
        ):
            bar, lbl, btn = getattr(self, bar_attr, None), getattr(self, lbl_attr, None), getattr(self, btn_attr, None)
            locked = has_tasks and not bool(self._key_fields_unlocked.get(card_key, False))
            if bar is not None and bar.winfo_exists():
                if not has_tasks:
                    bar.grid_remove()
                else:
                    bar.grid()
                    bg, fg = ("#fff8e6", "#7c4a03") if locked else ("#e8eef6", "#0c2d57")
                    s_pl = "s" if n_tasks != 1 else ""
                    msg = (
                        f"Key {label} fields locked ({n_tasks} active task{s_pl}) — click 'Unlock Key Fields' to edit."
                        if locked else f"Key {label} fields unlocked — click 'Verify / Save' to save and re-lock."
                    )
                    bar.configure(bg=bg)
                    if lbl is not None and lbl.winfo_exists():
                        lbl.configure(text=msg, bg=bg, fg=fg)
                    if btn is not None and btn.winfo_exists():
                        btn.configure(text=("Unlock Key Fields" if locked else "Re-Lock"), state="normal")
            for w in self._key_widgets_for(card_key):
                if not hasattr(w, "_enabled_state"):
                    w._enabled_state = "readonly" if str(w.cget("state")) == "readonly" else "normal"
                target_st = "disabled" if locked else w._enabled_state
                try:
                    if str(w.cget("state")) != target_st:
                        w.configure(state=target_st)
                    if isinstance(w, tk.Button):
                        w.configure(
                            bg=("#f4f4f4" if locked else "#e6e6e6"),
                            fg=("#888888" if locked else "#000000"),
                            relief=("flat" if locked else "raised"),
                            cursor=("arrow" if locked else "hand2"),
                        )
                except tk.TclError:
                    pass

    def _sync_panel_locks(self) -> None:
        # Keep all four panels usable and NEVER overwrite an explicit red validation error or green save confirmation!
        self._set_subtree_enabled(getattr(self, "_llm_card", None), True)
        self._set_subtree_enabled(getattr(self, "_ws_card", None), True)
        self._set_subtree_enabled(getattr(self, "_proj_card", None), True)
        self._set_subtree_enabled(getattr(self, "_task_card", None), True)
        self._apply_key_field_locks()
        self._sync_github_button_states()
        self._sync_oi_deploy_btn_state()
        self._sync_ws_add_btn_states()

        for key in ("llm", "workspace", "project", "task"):
            if self._panel_errors.get(key):
                self._set_panel_badge(key, self._panel_errors[key], "red")
            elif self.verified.get(key):
                self._set_panel_badge(key, self._panel_success.get(key) or "Verified & Saved", "green")
            else:
                self._set_panel_badge(key, "Not Verified — click Verify / Save", "amber")

    # --- Project Summary Formatter & Workspace Connections (OS-aware, Local/Remote) ---
    @staticmethod
    def _format_scope_for_display(raw: str) -> str:
        """Convert long single-line comma/semicolon-delimited technical strings into readable lines."""
        txt = str(raw or "").strip()
        if not txt or "\n" in txt or len(txt) <= 110:
            return txt
        lead, rest = ("", txt)
        if ":" in txt and txt.index(":") < 90:
            lead, rest = [x.strip() for x in txt.split(":", 1)]
        parts = [p.strip().rstrip(".") for p in re.split(r"\s*[;,]\s*", rest) if p.strip()]
        if len(parts) < 3:
            return txt
        lines = ([f"{lead}:"] if lead else []) + [f"• {p}" for p in parts]
        return "\n".join(lines)

    def _on_scope_text_key(self, *_a) -> None:
        if self._syncing_scope_txt or not hasattr(self, "proj_scope_txt"):
            return
        self._syncing_scope_txt = True
        try:
            self.p_scope_v.set(self.proj_scope_txt.get("1.0", "end-1c").strip())
        finally:
            self._syncing_scope_txt = False
        self._mark_dirty("project")

    def _on_scope_var_changed(self, *_a) -> None:
        if self._syncing_scope_txt or not hasattr(self, "proj_scope_txt") or not self.proj_scope_txt.winfo_exists():
            return
        self._syncing_scope_txt = True
        try:
            disp = self._format_scope_for_display(self.p_scope_v.get())
            if disp != self.proj_scope_txt.get("1.0", "end-1c").strip():
                self.proj_scope_txt.delete("1.0", "end")
                if disp:
                    self.proj_scope_txt.insert("1.0", disp)
        finally:
            self._syncing_scope_txt = False

    def _is_remote_workspace(self) -> bool:
        return hpb.is_remote_workspace_host(self.wh_v.get(), self.wp_v.get())

    def _on_workspace_host_change(self, *_a) -> None:
        if self._loading or not hasattr(self, "conn_cb"):
            return
        self._refresh_connection_dropdown()

    def _ws_vault_path(self) -> Path | None:
        return getattr(self._app, "_vault_path", None)

    def _sync_workspace_creds_ui(self) -> None:
        """Update the encrypted DPAPI Login Credentials button and badge for Local vs. Remote Workspace."""
        btn = getattr(self, "ws_creds_btn", None)
        lbl = getattr(self, "_ws_creds_lbl", None)
        if btn is None or not btn.winfo_exists():
            return
        remote = self._is_remote_workspace()
        try:
            if not remote:
                btn.configure(state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
                if lbl is not None and lbl.winfo_exists():
                    lbl.configure(text="Local (Not Needed)", fg="#555555")
                return
            btn.configure(state="normal", bg="#e6e6e6", fg="#000000", relief="raised", cursor="hand2")
            proto, port = self._best_deploy_connection()
            cred = bk.get_target_credential(self.wh_v.get().strip(), port, proto, vault_path=self._ws_vault_path())
            if lbl is not None and lbl.winfo_exists():
                if cred.get("has_credential"):
                    mode_lbl = {"password": "DPAPI Encrypted", "ssh_key": "SSH Key", "sso": "Windows SSO"}.get(str(cred.get("auth_mode") or "password"), "DPAPI")
                    u_tag = f" ({cred['user']})" if cred.get("user") else ""
                    lbl.configure(text=f"Saved ({mode_lbl}){u_tag}", fg=BRAG_HEX["green"])
                else:
                    lbl.configure(text="Login Required (Not Set)", fg=BRAG_HEX["amber"])
        except tk.TclError:
            pass

    def save_workspace_credentials(
        self, username: str, password: str = "", *, auth_mode: str = "password", key_path: str = "",
    ) -> dict[str, Any]:
        """Encrypt and save remote Workspace login credentials strictly in per-user Windows DPAPI vault."""
        host = self.wh_v.get().strip()
        proto, port = self._best_deploy_connection()
        res = bk.save_target_credential(
            host, port, proto, username, password,
            auth_mode=auth_mode, key_path=key_path, vault_path=self._ws_vault_path(),
        )
        self._sync_workspace_creds_ui()
        self._set_panel_badge("workspace", f"Login credentials encrypted & saved in Windows DPAPI vault for {host}.", "green")
        return res

    def _open_workspace_credentials_dialog(self) -> None:
        """Modal dialog to save/clear remote Workspace login credentials encrypted via Windows DPAPI."""
        if not self._is_remote_workspace():
            return
        host = self.wh_v.get().strip()
        proto, port = self._best_deploy_connection()
        cur = bk.get_target_credential(host, port, proto, vault_path=self._ws_vault_path())
        dlg = tk.Toplevel(self._app)
        dlg.title(f"Encrypted Login Credentials — {host}")
        dlg.transient(self._app)
        dlg.grab_set()
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        ttk.Label(
            frm,
            text="Credentials are encrypted with Windows DPAPI (your Windows account only)\n"
                 "in Data\\vault.dpapi. Plaintext passwords are NEVER written to Project files, SQLite, or logs.",
            font=("Segoe UI", 8), justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        mode_map = {"Password (Encrypted DPAPI)": "password", "SSH Private Key File": "ssh_key", "Current Windows Login (SSO)": "sso"}
        rev_map = {v: k for k, v in mode_map.items()}
        mode_v = tk.StringVar(value=rev_map.get(str(cur.get("auth_mode") or "password"), "Password (Encrypted DPAPI)"))
        user_v = tk.StringVar(value=str(cur.get("user") or ""))
        pw_v = tk.StringVar(value="")
        key_v = tk.StringVar(value=str(cur.get("key_path") or ""))
        ttk.Label(frm, text="Login Method:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        ttk.Combobox(frm, textvariable=mode_v, values=list(mode_map.keys()), state="readonly", width=34).grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(frm, text="Username:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=user_v, width=34).grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(frm, text="Password:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4)
        ttk.Entry(frm, textvariable=pw_v, show="•", width=34).grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=4)
        pw_hint = "(Encrypted password already saved — leave blank to keep existing)" if cur.get("password") else "(Encrypted via Windows DPAPI on save)"
        ttk.Label(frm, text=pw_hint, font=("Segoe UI", 7)).grid(row=4, column=1, sticky="w", padx=(8, 0))
        ttk.Label(frm, text="SSH Key File:", font=("Segoe UI", 9, "bold")).grid(row=5, column=0, sticky="w", pady=4)
        kf = ttk.Frame(frm)
        kf.grid(row=5, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Entry(kf, textvariable=key_v, width=26).pack(side="left", fill="x", expand=True)
        ttk.Button(kf, text="Browse...", command=lambda: key_v.set(filedialog.askopenfilename(parent=dlg, title="Select SSH Private Key") or key_v.get())).pack(side="right", padx=(4, 0))

        def _do_save() -> None:
            am = mode_map.get(mode_v.get(), "password")
            u = user_v.get().strip()
            if am != "sso" and not u:
                messagebox.showwarning("Username Required", "Enter a remote Username before saving.", parent=dlg)
                return
            self.save_workspace_credentials(u, pw_v.get(), auth_mode=am, key_path=key_v.get().strip())
            dlg.destroy()

        def _do_clear() -> None:
            bk.delete_target_credential(host, port, proto, vault_path=self._ws_vault_path())
            self._sync_workspace_creds_ui()
            self._set_panel_badge("workspace", f"Cleared saved DPAPI credentials for {host}.", "amber")
            dlg.destroy()

        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Save Encrypted", command=_do_save).pack(side="right")
        if cur.get("has_credential"):
            ttk.Button(btns, text="Clear Saved", command=_do_clear).pack(side="left")

    def detect_workspace_open_interpreter(self, *, refresh: bool = False) -> dict[str, Any]:
        """Detect whether Open Interpreter is already installed on this Workspace (auto-probed locally, cached for remote)."""
        host = self.wh_v.get().strip() or "127.0.0.1"
        ws_os = self.wo_v.get().strip() or self._detect_os()
        remote = self._is_remote_workspace()
        ckey = (host.lower(), ws_os.lower())
        if not hpb.supports_open_interpreter(ws_os):
            return {"ok": False, "installed": False, "supported": False, "summary": f"Not supported on {ws_os}"}
        if not remote:
            if refresh or ckey not in self._oi_probe_cache:
                self._oi_probe_cache[ckey] = bk.probe_oi_workspace(
                    "localhost", os_type=ws_os, protocol="local",
                    app_root=self._app_root, include_version=bool(refresh),
                )
            res = dict(self._oi_probe_cache[ckey])
            res["supported"] = True
            return res
        if refresh:
            proto, port = self._best_deploy_connection()
            self._oi_probe_cache[ckey] = bk.probe_oi_workspace(
                host, os_type=ws_os, protocol=proto, port=port,
                app_root=self._app_root, vault_path=self._ws_vault_path(),
            )
        if ckey in self._oi_probe_cache:
            res = dict(self._oi_probe_cache[ckey])
            res["supported"] = True
            return res
        listed = any("open interpreter" in str(c.get("name") or "").lower() for c in self._connections)
        return {"ok": listed, "installed": listed, "supported": True, "summary": ("Open Interpreter listed in Connections" if listed else "Not checked yet")}

    def _sync_oi_deploy_btn_state(self) -> None:
        """Enable/label Open Interpreter button based on OS support AND live installed detection."""
        self._sync_workspace_creds_ui()
        btn = getattr(self, "ws_deploy_oi_btn", None)
        if btn is None or not btn.winfo_exists():
            return
        ws_os = self.wo_v.get()
        if not hpb.supports_open_interpreter(ws_os):
            try:
                btn.configure(text="Deploy Open Interpreter", state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
            except tk.TclError:
                pass
            return
        oi_info = self.detect_workspace_open_interpreter(refresh=False)
        installed = bool(oi_info.get("installed"))
        if installed and (not self._is_remote_workspace()) and not any("open interpreter" in str(c.get("name") or "").lower() for c in self._connections):
            self._connections.append({
                "name": "Open Interpreter (Local)", "protocol": "open-interpreter", "port": 0,
                "description": str(oi_info.get("summary") or "Already installed locally"),
            })
            self._sync_ws_add_btn_states()
        try:
            if installed:
                btn.configure(text="Open Interpreter (Installed)", state="normal", bg="#dcfce7", fg="#14532d", relief="raised", cursor="hand2")
            else:
                btn.configure(text="Deploy Open Interpreter", state="normal", bg="#dbeafe", fg="#0c2d57", relief="raised", cursor="hand2")
        except tk.TclError:
            pass

    def _refresh_connection_dropdown(self) -> None:
        if not hasattr(self, "conn_cb"):
            return
        labels, mapping = hpb.connection_display_options(self.wo_v.get(), is_remote=self._is_remote_workspace())
        self._conn_map = mapping
        self.conn_cb.configure(values=labels)
        if self.conn_choice_v.get() not in labels and labels:
            self.conn_choice_v.set(labels[0])
        elif not labels:
            self.conn_choice_v.set("")
        self._on_connection_combo_change()
        self._sync_oi_deploy_btn_state()

    def _sync_ws_add_btn_states(self) -> None:
        """Enable 'Add Connection' and 'Add Service' ONLY when the currently selected dropdown item is not yet deployed."""
        def _set_btn(btn: Any, enabled: bool) -> None:
            if btn is None or not btn.winfo_exists():
                return
            try:
                if enabled:
                    btn.configure(state="normal", bg="#e6e6e6", fg="#000000", relief="raised", cursor="hand2")
                else:
                    btn.configure(state="disabled", bg="#f4f4f4", fg="#888888", relief="flat", cursor="arrow")
            except tk.TclError:
                pass

        # 1) Connections: enabled only if current dropdown item (+ port) is NOT already in self._connections
        conn_en = False
        cat_c = self._conn_map.get(self.conn_choice_v.get().strip()) if hasattr(self, "_conn_map") else None
        if cat_c:
            raw_cp = (self.conn_port_v.get() or "").strip()
            try:
                c_port = max(0, min(65535, int(raw_cp))) if raw_cp else int(cat_c.get("port") or 0)
            except ValueError:
                c_port = -1
            c_key = (str(cat_c["name"]).lower(), c_port)
            conn_en = not any((str(c.get("name") or "").lower(), int(c.get("port") or 0)) == c_key for c in (self._connections or []))
        _set_btn(getattr(self, "add_conn_btn", None), conn_en)

        # 2) Services: enabled only if current dropdown item (+ port) is NOT already in self._services
        svc_en = False
        choice_s = self.svc_choice_v.get().strip() if hasattr(self, "svc_choice_v") else ""
        if choice_s == hpb.OTHER_SERVICE_OPTION:
            raw_nm = (self.other_svc_name_v.get() or "").strip()
            if not raw_nm:
                svc_en = True
            else:
                nm_s = raw_nm.split(" - ", 1)[0].strip() if " - " in raw_nm else raw_nm
                try:
                    s_port = max(0, min(65535, int((self.other_svc_port_v.get() or "0").strip() or "0")))
                except ValueError:
                    s_port = -1
                s_key = (nm_s.lower(), s_port)
                svc_en = not any((str(s.get("name") or "").lower(), int(s.get("port") or 0)) == s_key for s in (self._services or []))
        else:
            cat_s = self._svc_map.get(choice_s) if hasattr(self, "_svc_map") else None
            if cat_s:
                raw_sp = (self.svc_port_v.get() or "").strip()
                try:
                    s_port = max(0, min(65535, int(raw_sp))) if raw_sp else int(cat_s.get("port") or 0)
                except ValueError:
                    s_port = -1
                s_key = (str(cat_s["name"]).lower(), s_port)
                svc_en = not any((str(s.get("name") or "").lower(), int(s.get("port") or 0)) == s_key for s in (self._services or []))
        _set_btn(getattr(self, "add_svc_btn", None), svc_en)

    def _on_connection_combo_change(self, *_a) -> None:
        cat = self._conn_map.get(self.conn_choice_v.get()) or {}
        def_p = int(cat.get("port") or 0)
        self.conn_port_v.set(str(def_p) if def_p > 0 else "")
        self._sync_ws_add_btn_states()

    def _add_selected_connection(self) -> None:
        cat = self._conn_map.get(self.conn_choice_v.get().strip())
        if not cat:
            return
        raw_p = (self.conn_port_v.get() or "").strip()
        if raw_p:
            try:
                p_int = max(0, min(65535, int(raw_p)))
            except ValueError:
                self._set_panel_badge("workspace", "Connection Port must be a number (0-65535).", "red")
                return
        else:
            p_int = int(cat.get("port") or 0)
        entry = {"name": cat["name"], "protocol": cat.get("protocol", "local"), "port": p_int, "description": cat.get("description", "")}
        key = (entry["name"].lower(), int(entry["port"]))
        if not any((c["name"].lower(), int(c.get("port") or 0)) == key for c in self._connections):
            self._connections.append(entry)
        self._render_connections_list()
        self._mark_dirty("workspace")
        self.refresh_hierarchy_tree(select_id="workspace")

    def _remove_connection(self, idx: int) -> None:
        if 0 <= idx < len(self._connections):
            self._connections.pop(idx)
            self._render_connections_list()
            self._mark_dirty("workspace")
            self.refresh_hierarchy_tree(select_id="workspace")

    def _render_connections_list(self) -> None:
        if not hasattr(self, "_conn_list_frame") or not self._conn_list_frame.winfo_exists():
            return
        for ch in self._conn_list_frame.winfo_children():
            ch.destroy()
        if not self._connections:
            ttk.Label(self._conn_list_frame, text="No connections added — pick an OS connection above and click Add Connection.", font=("Segoe UI", 8)).pack(anchor="w")
            self.refresh_deployed_capabilities("workspace")
            self._sync_ws_add_btn_states()
            return
        for idx, conn in enumerate(self._connections):
            row = ttk.Frame(self._conn_list_frame)
            row.pack(fill="x", pady=1)
            desc = str(conn.get("description") or "").strip()
            lbl = hpb.format_connection_entry(conn) + (f" — {desc}" if desc else "")
            ttk.Label(row, text=f"• {lbl}", font=("Segoe UI", 8)).pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="Remove", command=lambda i=idx: self._remove_connection(i), width=8).pack(side="right")
        self.refresh_deployed_capabilities("workspace")
        self._sync_ws_add_btn_states()
        if not self._loading:
            self._sync_panel_locks()

    def _best_deploy_connection(self) -> tuple[str, int]:
        """Pick the best command-capable connection (Local, WinRM, or SSH) for Open Interpreter deployment."""
        if not self._is_remote_workspace():
            return "local", 0
        for c in self._connections:
            pr = str(c.get("protocol") or "").strip().lower()
            if pr in ("winrm", "winrm-https", "ssh", "ssh-dpapi", "ssh-key", "powershell"):
                return pr, int(c.get("port") or 0)
        pr0 = self.wp_v.get().strip().lower()
        try:
            pt0 = int((self.wpt_v.get() or "0").strip() or "0")
        except ValueError:
            pt0 = 0
        if pr0 in ("winrm", "winrm-https", "ssh", "ssh-dpapi", "ssh-key", "powershell"):
            return pr0, pt0
        return ("winrm", 5985) if "win" in (self.wo_v.get() or "").strip().lower() else ("ssh-dpapi", 22)

    def deploy_open_interpreter_for_workspace(
        self, *, user: str = "", model: str = "", base_url: str = "",
        repair: bool = False, dry_run: bool = False,
    ) -> dict[str, Any]:
        """Deploy Open Interpreter into the current local or remote Workspace and attach it to Connections on success."""
        host = self.wh_v.get().strip() or "127.0.0.1"
        ws_os = self.wo_v.get().strip() or self._detect_os()
        proto, port = self._best_deploy_connection()
        eff_model = (model or self.mv.get().strip() or "qwen3:32b-q4_K_M").strip()
        eff_url = (base_url or self.uv.get().strip() or "http://127.0.0.1:11434/v1").strip()
        res = bk.deploy_oi_to_workspace(
            host, os_type=ws_os, protocol=proto, port=port, user=user,
            model=eff_model, base_url=eff_url, repair=repair, dry_run=dry_run,
            app_root=self._app_root, vault_path=self._ws_vault_path(),
        )
        self._last_oi_deploy_result = res
        if res.get("ok") and not dry_run:
            self._oi_probe_cache[(host.lower(), ws_os.lower())] = {"ok": True, "installed": True, "summary": res.get("summary", "")}
            cname = "Open Interpreter (Remote Agent)" if self._is_remote_workspace() else "Open Interpreter (Local)"
            if not any("open interpreter" in str(c.get("name") or "").lower() for c in self._connections):
                self._connections.append({"name": cname, "protocol": "open-interpreter", "port": 0, "description": "AI assistant deployed on this Workspace"})
                self._render_connections_list()
                self._mark_dirty("workspace")
                self.refresh_hierarchy_tree(select_id="workspace")
            self._sync_oi_deploy_btn_state()
        self._set_panel_badge("workspace", str(res.get("summary") or "Deploy checked."), ("green" if res.get("ok") else "red"))
        return res

    def _open_deploy_oi_dialog(self) -> None:
        """Dialog to check status, preview plan (dry run), or deploy Open Interpreter into this Workspace."""
        ws_os = self.wo_v.get().strip() or self._detect_os()
        if not hpb.supports_open_interpreter(ws_os):
            self._set_panel_badge(
                "workspace",
                f"Open Interpreter deploy is only supported on Windows 11, macOS, and Linux Servers/Workstations (not '{ws_os}').",
                "amber",
            )
            return
        host = self.wh_v.get().strip() or "127.0.0.1"
        proto, port = self._best_deploy_connection()
        remote = self._is_remote_workspace()
        dlg = tk.Toplevel(self._app)
        dlg.title(f"Open Interpreter — {self.wn_v.get().strip() or host}")
        dlg.transient(self._app)
        dlg.grab_set()
        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        ttk.Label(frm, text="Target Workspace:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4)
        ttk.Label(frm, text=f"{self.wn_v.get().strip() or host} ({host} | {ws_os} | {proto.upper()}{f':{port}' if port else ''})", font=("Segoe UI", 9)).grid(row=0, column=1, sticky="w", padx=(8, 0), pady=4)
        cred_row = ttk.Frame(frm)
        cred_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=4)
        cred_lbl = tk.Label(cred_row, text="", bg=PANE_EN_BG, font=("Segoe UI", 8, "bold"), anchor="w")
        cred_lbl.pack(side="left", fill="x", expand=True)
        def _refresh_cred_lbl() -> None:
            if not remote:
                cred_lbl.configure(text="Credentials: Local PC (no remote login needed)", fg="#555555")
            else:
                cr = bk.get_target_credential(host, port, proto, vault_path=self._ws_vault_path())
                if cr.get("has_credential"):
                    cred_lbl.configure(text=f"Credentials: Encrypted DPAPI login saved ({cr.get('user') or 'SSO'})", fg=BRAG_HEX["green"])
                else:
                    cred_lbl.configure(text="Credentials: Not set — click 'Login Credentials...' to save encrypted login", fg=BRAG_HEX["amber"])
        if remote:
            ttk.Button(cred_row, text="Login Credentials...", command=lambda: (self._open_workspace_credentials_dialog(), _refresh_cred_lbl())).pack(side="right")
        _refresh_cred_lbl()
        url_v = tk.StringVar(value=self.uv.get().strip() or "http://192.168.0.16:11434/v1")
        mdl_v = tk.StringVar(value=self.mv.get().strip() or "qwen3:32b-q4_K_M")
        rep_v = tk.BooleanVar(value=False)
        for r_i, (cap, var) in enumerate((("LLM Server URL:", url_v), ("LLM Model:", mdl_v)), start=2):
            ttk.Label(frm, text=cap, font=("Segoe UI", 9, "bold")).grid(row=r_i, column=0, sticky="w", pady=4)
            ttk.Entry(frm, textvariable=var, width=40).grid(row=r_i, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Checkbutton(frm, text="Repair / update existing Open Interpreter configuration", variable=rep_v).grid(row=4, column=1, sticky="w", padx=(8, 0), pady=4)
        out_txt = tk.Text(frm, height=6, width=64, wrap="word", font=("Consolas", 8), bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken")
        out_txt.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 6))

        def _show(txt: str) -> None:
            if out_txt.winfo_exists():
                out_txt.delete("1.0", "end")
                out_txt.insert("1.0", txt)

        def _run_action(mode: str) -> None:
            if mode == "deploy" and remote:
                if not messagebox.askyesno("Confirm Remote Deployment", f"Deploy/configure Open Interpreter on remote Workspace '{host}' ({ws_os}) via {proto.upper()}?", parent=dlg):
                    return
            _show("Checking..." if mode == "probe" else "Working...")
            def _bg() -> None:
                if mode == "probe":
                    r = self.detect_workspace_open_interpreter(refresh=True)
                    inst_s = "ALREADY INSTALLED" if r.get("installed") else "Not Installed"
                    extra = f"\nBinary: {r.get('binary')}" if r.get("binary") else ""
                    if r.get("llm") and isinstance(r["llm"], dict) and r["llm"].get("model"):
                        extra += f"\nConfigured Model: {r['llm']['model']} ({r['llm'].get('base_url', '')})"
                    msg = f"Status: {inst_s}\n{r.get('summary') or r.get('error') or ''}{extra}"
                    try:
                        self._app.after(0, self._sync_oi_deploy_btn_state)
                    except Exception:
                        pass
                else:
                    r = self.deploy_open_interpreter_for_workspace(model=mdl_v.get().strip(), base_url=url_v.get().strip(), repair=bool(rep_v.get()), dry_run=(mode == "dry"))
                    msg = f"{r.get('summary', '')}\n\n{r.get('stdout', '')}" + (f"\nErrors:\n{r.get('stderr', '')}" if r.get("stderr") else "")
                try:
                    self._app.after(0, lambda m=msg: _show(m))
                except Exception:
                    pass
            threading.Thread(target=_bg, daemon=True).start()

        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Button(btns, text="Close", command=dlg.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Deploy / Configure", command=lambda: _run_action("deploy")).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Preview Plan", command=lambda: _run_action("dry")).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Check Status", command=lambda: _run_action("probe")).pack(side="left")
        _run_action("probe")

    # --- Workspace Services Dropdown + Other (Name/Description + Port) & Folders ---
    def _set_this_pc(self) -> None:
        if self.is_key_fields_locked("workspace"):
            return
        self.wn_v.set("localhost")
        self.wh_v.set("127.0.0.1")
        self.wo_v.set(self._detect_os())
        self.wp_v.set("local")
        self.wpt_v.set("0")
        self._connections = hpb.default_connections_for_workspace(self.wo_v.get(), is_remote=False)
        self._refresh_connection_dropdown()
        self._render_connections_list()
        self._on_workspace_os_change()

    def _on_workspace_protocol_change(self, *_a) -> None:
        if self.is_key_fields_locked("workspace"):
            return
        proto = self.wp_v.get().strip().lower()
        cur = (self.wpt_v.get() or "").strip()
        defaults = {str(v) for v in bk.PROTOCOL_DEFAULT_PORTS.values()} | {"", "0"}
        # Auto-fill default port only when blank/0 or still at another protocol's default (never overwrite custom ports!)
        if cur in defaults:
            self.wpt_v.set(str(bk.PROTOCOL_DEFAULT_PORTS.get(proto, 0)))
        self._refresh_connection_dropdown()
        self._mark_dirty("workspace")

    def _on_workspace_os_change(self, *_a) -> None:
        if self.is_key_fields_locked("workspace"):
            return
        self._refresh_connection_dropdown()
        self._refresh_service_dropdown()
        self._sync_templates_for_context()
        self._mark_dirty("workspace")

    def get_selected_subcategories(self) -> list[str]:
        if not getattr(self, "_proj_subcat_vars", None):
            return list(getattr(self, "_proj_selected_subcats", []) or [])
        return [name for name, var in self._proj_subcat_vars.items() if bool(var.get())]

    def _sync_build_exe_btn(self) -> None:
        if hasattr(self, "proj_build_exe_btn"):
            on = bool(self.p_standalone_v.get())
            self.proj_build_exe_btn.configure(state=("normal" if on else "disabled"))

    def _on_standalone_toggle(self) -> None:
        self._mark_dirty("project")
        self._sync_build_exe_btn()

    def _trigger_build_standalone_exe(self) -> None:
        if not bool(self.p_standalone_v.get()) or not callable(self._on_build_standalone_exe):
            return
        self._verify_save_project()
        self._on_build_standalone_exe({
            "name": self.pn_v.get().strip(),
            "folder": self.pd_v.get().strip(),
            "project_type": self.pt_v.get().strip(),
        })

    def _render_project_subcategories(self) -> None:
        if not hasattr(self, "_proj_subcats_frame") or not self._proj_subcats_frame.winfo_exists():
            return
        cur_sel = set(self.get_selected_subcategories())
        raw_pt = self.pt_v.get().strip() or "IT Services"
        hi_pt, norm_subs = proj.normalize_project_type_and_subcategories(raw_pt, list(cur_sel))
        cur_sel |= set(norm_subs)
        for ch in list(self._proj_subcats_frame.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass
        self._proj_subcat_vars.clear()
        opts = proj.list_subcategories_for_type(hi_pt)
        for idx, name in enumerate(opts):
            v = tk.BooleanVar(value=(name in cur_sel))
            self._proj_subcat_vars[name] = v
            cb = ttk.Checkbutton(
                self._proj_subcats_frame, text=name, variable=v,
                command=lambda: (self._sync_templates_for_context(), self.refresh_deployed_capabilities("project"), self._mark_dirty("project")),
            )
            cb.grid(row=idx // 3, column=idx % 3, sticky="w", padx=(0, 8), pady=1)
        if hasattr(self, "_proj_ide_wrap"):
            try:
                if hi_pt == "Software Application":
                    if not self._proj_ide_wrap.winfo_manager():
                        self._proj_ide_wrap.pack(side="left")
                elif self._proj_ide_wrap.winfo_manager():
                    self._proj_ide_wrap.pack_forget()
            except tk.TclError:
                pass

    def _add_custom_project_type(self, custom_name: str | None = None) -> str:
        """Allow the user to add a new custom high-level Project Type."""
        if custom_name is None:
            from tkinter import simpledialog
            custom_name = simpledialog.askstring(
                "Add Custom Project Type",
                "Enter a new high-level Project Type (e.g. Data & AI, IoT & Automation):",
                parent=self._app,
            ) or ""
        clean = str(custom_name or "").strip()
        if not clean:
            return ""
        self._custom_project_types = bk.add_custom_project_type_db(
            clean, db_path=getattr(self._app, "_db_path", None),
        )
        vals = proj.list_project_types(self._custom_project_types)
        self.proj_type_cb.configure(values=vals)
        self.pt_v.set(clean)
        self._on_project_type_change()
        return clean

    def _run_ai_scope_provisioning(self) -> dict[str, Any]:
        """Run onboarding discovery for Type/Sub-Categories/Scope, write app_profile.json & build Workflow C prompt."""
        import hub_child_builder as hcb

        pname = self.pn_v.get().strip() or "Project"
        pdir = self.pd_v.get().strip() or str(self._app_root)
        hi_pt, subs = proj.normalize_project_type_and_subcategories(
            self.pt_v.get().strip() or "IT Services", self.get_selected_subcategories(),
        )
        scope = self.p_scope_v.get().strip()
        is_sa = bool(self.p_standalone_v.get())
        ide = self.p_ide_v.get().strip() if hi_pt == "Software Application" else ""
        profile = hcb.build_app_profile(
            pname, hi_pt, pdir,
            subcategories=subs, scope_description=scope,
            is_standalone_app=is_sa, preferred_ide=ide,
            include_remote_access=(hi_pt in ("IT Services", "WordPress & Websites")),
        )
        if Path(pdir).is_dir():
            try:
                hcb.save_app_profile(pdir, profile)
            except Exception:
                pass
        brief = hcb.build_ai_provisioning_brief(profile)
        res = {"ok": True, "profile": profile, "brief": brief}
        self._last_provisioning_result = res
        self._set_panel_badge(
            "project",
            f"Framework baseline ready ({len(profile['skills'])} skills, {len(profile['tools'])} tools) — AI Provisioning brief prepared.",
            "green",
        )
        if (not getattr(self._app, "_start_hidden", False)) and callable(self._on_send_to_cline):
            self._on_send_to_cline({
                "item_type": "Task",
                "title": f"Provision Project Scope: {pname}",
                "project_name": pname,
                "project_type": hi_pt,
                "project_folder": pdir,
                "description": brief,
                "how_to_check_test": "Confirm all required project-scoped skills, tools, MCPs, and templates are deployed and documented.",
            })
        return res

    def _on_project_type_change(self, *_a) -> None:
        if self.is_key_fields_locked("project"):
            return
        self._render_project_subcategories()
        self._refresh_service_dropdown()
        self._sync_templates_for_context()
        self._mark_dirty("project")
        self._mark_dirty("task")

    def _refresh_service_dropdown(self) -> None:
        labels, mapping = hpb.service_display_options(self._effective_playbook_platform(), self.wo_v.get())
        self._svc_map = mapping
        self.svc_cb.configure(values=labels)
        if self.svc_choice_v.get() not in labels and labels:
            self.svc_choice_v.set(labels[0])
        self._on_service_combo_change()

    def _on_service_combo_change(self, *_a) -> None:
        choice = self.svc_choice_v.get()
        if choice == hpb.OTHER_SERVICE_OPTION:
            self.svc_port_v.set("")
            if not self._other_svc_row.winfo_manager():
                self._other_svc_row.pack(fill="x", pady=(3, 0), before=self._svc_list_frame)
        else:
            if self._other_svc_row.winfo_manager():
                self._other_svc_row.pack_forget()
            cat = self._svc_map.get(choice) or {}
            def_p = int(cat.get("port") or 0)
            self.svc_port_v.set(str(def_p) if def_p > 0 else "")
        self._sync_ws_add_btn_states()

    def _add_selected_service(self) -> None:
        choice = self.svc_choice_v.get().strip()
        if choice == hpb.OTHER_SERVICE_OPTION:
            raw_nm = self.other_svc_name_v.get().strip()
            if not raw_nm:
                self._set_panel_badge("workspace", "Enter a Service Name / Brief Description for Other.", "red")
                return
            try:
                p_int = max(0, min(65535, int((self.other_svc_port_v.get() or "0").strip())))
            except ValueError:
                self._set_panel_badge("workspace", "Service Port must be a number (0-65535).", "red")
                return
            if " - " in raw_nm:
                nm, desc = [x.strip() for x in raw_nm.split(" - ", 1)]
            elif ":" in raw_nm and not raw_nm.lower().startswith("http"):
                nm, desc = [x.strip() for x in raw_nm.split(":", 1)]
            else:
                nm, desc = raw_nm, ""
            entry = {"name": nm, "description": desc, "port": p_int}
            self.other_svc_name_v.set("")
            self.other_svc_port_v.set("0")
        else:
            cat = self._svc_map.get(choice)
            if not cat:
                return
            raw_sp = (self.svc_port_v.get() or "").strip()
            if raw_sp:
                try:
                    p_int = max(0, min(65535, int(raw_sp)))
                except ValueError:
                    self._set_panel_badge("workspace", "Service Port override must be a number (0-65535).", "red")
                    return
            else:
                p_int = int(cat.get("port") or 0)
            entry = {"name": cat["name"], "description": cat.get("description", ""), "port": p_int}
        key = (entry["name"].lower(), int(entry["port"]))
        if not any((s["name"].lower(), int(s.get("port") or 0)) == key for s in self._services):
            self._services.append(entry)
        self._render_services_list()
        self._mark_dirty("workspace")
        self.refresh_hierarchy_tree(select_id="workspace")

    def _remove_service(self, idx: int) -> None:
        if 0 <= idx < len(self._services):
            self._services.pop(idx)
            self._render_services_list()
            self._mark_dirty("workspace")
            self.refresh_hierarchy_tree(select_id="workspace")

    def _render_services_list(self) -> None:
        for ch in self._svc_list_frame.winfo_children():
            ch.destroy()
        if not self._services:
            ttk.Label(self._svc_list_frame, text="No services attached yet — pick a Service above and click Add Service.", font=("Segoe UI", 8)).pack(anchor="w")
            self.refresh_deployed_capabilities("workspace")
            self._sync_ws_add_btn_states()
            return
        for idx, svc in enumerate(self._services):
            row = ttk.Frame(self._svc_list_frame)
            row.pack(fill="x", pady=1)
            ttk.Label(row, text=f"• {hpb.format_service_entry(svc)}", font=("Segoe UI", 8)).pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="Remove", command=lambda i=idx: self._remove_service(i), width=8).pack(side="right")
        self._sync_ws_add_btn_states()
        if not self._loading:
            self._sync_panel_locks()

    def _append_folder_to(self, var: tk.StringVar, title: str, panel_key: str) -> None:
        d = filedialog.askdirectory(parent=self._app, title=title)
        if d:
            cur = [x.strip() for x in var.get().split(";") if x.strip()]
            if d not in cur:
                cur.append(d)
            var.set("; ".join(cur))
            self._mark_dirty(panel_key)
            self.refresh_hierarchy_tree(select_id=panel_key)

    def _pick_project_dir(self) -> None:
        if self.is_key_fields_locked("project"):
            return
        d = filedialog.askdirectory(parent=self._app, title="Select Project Folder", initialdir=self.pd_v.get() or str(self._app_root))
        if d:
            self.pd_v.set(d)
            if not self.pn_v.get().strip():
                self.pn_v.set(Path(d).name)
            self._mark_dirty("project")

    # --- OS-Aware Project & Task Templates + Dynamic Fields ---
    def _effective_playbook_platform(self) -> str:
        raw_pt = self.pt_v.get().strip() or "IT Services"
        if raw_pt == "Software Application":
            subs = self.get_selected_subcategories()
            sub_map = {
                "Python": "Python", "PowerShell": "PowerShell", "PHP": "PHP",
                "C / C++": "C / C++", "C# / VB.NET": "C# / VB.NET",
                "Excel VBA & Office Automation": "Excel VBA",
            }
            for s in subs:
                if s in sub_map:
                    return sub_map[s]
            return "Python"
        return raw_pt

    def _sync_templates_for_context(self) -> None:
        pt = self._effective_playbook_platform()
        wos = self.wo_v.get().strip()
        for kind in ("project", "task"):
            plist = hpb.list_playbooks(platform=pt, entity_type=kind, workspace_os=wos, app_root=self._app_root)
            tmap = {p["title"]: p for p in plist}
            if kind == "project":
                default_tpl = plist[0]["title"] if plist else hpb.AI_GENERATE_OPTION
                names = sorted(tmap.keys(), key=lambda s: s.lower()) + [hpb.AI_GENERATE_OPTION]
                self._proj_tpl_map = tmap
                self.ptpl_cb.configure(values=names)
                if self.ptpl_v.get() not in names or (self.ptpl_v.get() == hpb.AI_GENERATE_OPTION and default_tpl != hpb.AI_GENERATE_OPTION):
                    self.ptpl_v.set(default_tpl if default_tpl in names else names[0])
                self._on_template_selected("project")
            else:
                names = [STANDARD_ITEM_TEMPLATE] + sorted(tmap.keys(), key=lambda s: s.lower()) + [hpb.AI_GENERATE_OPTION]
                self._task_tpl_map = tmap
                self.tpl_cb.configure(values=names)
                if self.tpl_v.get() not in names:
                    self.tpl_v.set(STANDARD_ITEM_TEMPLATE)
                self._on_template_selected("task")
        self.refresh_deployed_capabilities()

    def _on_template_selected(self, kind: str) -> None:
        is_proj = kind == "project"
        choice = self.ptpl_v.get() if is_proj else self.tpl_v.get()
        ai_row = self._proj_ai_row if is_proj else self._task_ai_row
        st_lbl = self._proj_ai_status_lbl if is_proj else self._task_ai_status_lbl
        if choice == hpb.AI_GENERATE_OPTION:
            ai_row.grid(row=(7 if is_proj else 5), column=0, columnspan=4, sticky="ew", pady=(4, 0))
            st_lbl.grid(row=(8 if is_proj else 6), column=0, columnspan=4, sticky="w", pady=(1, 0))
            tpl = self._active_proj_tpl if is_proj else self._active_task_tpl
            self._render_template_fields(kind, tpl if (tpl and tpl.get("is_ai_generated")) else None)
        elif (not is_proj) and choice == STANDARD_ITEM_TEMPLATE:
            ai_row.grid_forget()
            st_lbl.grid_forget()
            self._active_task_tpl = None
            self._render_template_fields("task", None)
        else:
            ai_row.grid_forget()
            st_lbl.grid_forget()
            tpl = (self._proj_tpl_map if is_proj else self._task_tpl_map).get(choice)
            if is_proj:
                self._active_proj_tpl = tpl
            else:
                self._active_task_tpl = tpl
            self._render_template_fields(kind, tpl)
        if not self._loading:
            self._mark_dirty(kind)

    def _render_template_fields(self, kind: str, tpl: dict[str, Any] | None) -> None:
        is_proj = kind == "project"
        frame = self._proj_fields_frame if is_proj else self._task_fields_frame
        saved = self._proj_saved_values if is_proj else self._task_saved_values
        store = self._proj_field_widgets if is_proj else self._task_field_widgets
        for ch in frame.winfo_children():
            ch.destroy()
        store.clear()
        if not tpl:
            if is_proj or self.tpl_v.get() == hpb.AI_GENERATE_OPTION:
                ttk.Label(
                    frame,
                    text="Describe your requirements above and click 'Generate Template' so AI constructs structured fields.",
                    font=("Segoe UI", 8),
                ).grid(row=0, column=0, columnspan=2, sticky="w", pady=2)
            return

        pt = self._effective_playbook_platform()
        pdir_now = self.pd_v.get().strip()
        row_pad = 8 if is_proj else 5
        fields = list(tpl.get("fields") or [])
        if is_proj:
            # Place single-line fields cleanly in a 2-column (4-track) grid; span multi-line text fields across cols 1..3
            compact_fields: list[dict[str, Any]] = []
            text_fields: list[dict[str, Any]] = []
            for f in fields:
                k_f = str(f.get("key") or "")
                fk = str(f.get("kind") or "entry").lower()
                if fk == "text" and k_f not in ("runtime", "test_gate"):
                    text_fields.append(f)
                else:
                    compact_fields.append(f)
            ordered: list[tuple[dict[str, Any], int, int, int]] = []
            grid_r = 0
            for idx_c, f in enumerate(compact_fields):
                col_pair = (idx_c % 2) * 2
                if idx_c > 0 and col_pair == 0:
                    grid_r += 1
                ordered.append((f, grid_r, col_pair, 1))
            if compact_fields:
                grid_r += 1
            for f in text_fields:
                ordered.append((f, grid_r, 0, 3))
                grid_r += 1
        else:
            ordered = [(f, r_i, 0, 1) for r_i, f in enumerate(fields)]

        for r_idx, (f, g_row, g_col, g_span) in enumerate(ordered):
            key = str(f.get("key") or f"f{r_idx}")
            cap = str(f.get("caption") or key.title()) + (" *:" if f.get("required") else ":")
            self._mk_wrapped_caption(frame, cap).grid(row=g_row, column=g_col, sticky="nw", pady=row_pad)
            val = saved.get(key) if key in saved else str(f.get("default") or "")
            fkind = str(f.get("kind") or "entry").lower()
            opts = sorted(list(f.get("options") or []), key=lambda s: str(s).lower())
            if key == "runtime":
                fkind = "combo"
                opts = hpb.get_available_runtimes_for_platform(pt, app_root=self._app_root)
            elif key == "test_gate":
                fkind = "combo"
                opts = hpb.get_available_test_commands_for_platform(pt, app_root=self._app_root, project_dir=pdir_now or None)

            val_padx = (8, 18) if (is_proj and g_col == 0 and g_span == 1) else (8, 0)
            if fkind == "combo" and opts:
                if val and val not in opts:
                    opts = sorted(opts + [val], key=lambda s: str(s).lower())
                var = tk.StringVar(value=val if val in opts else opts[0])
                w = ttk.Combobox(frame, textvariable=var, values=opts, state="readonly", width=26 if g_span == 1 else 48)
                w.grid(row=g_row, column=g_col + 1, columnspan=g_span, sticky="ew", padx=val_padx, pady=row_pad)
                var.trace_add("write", lambda *_a, k=kind: self._mark_dirty(k))
                store[key] = (f, var)
            elif fkind == "text":
                t_wrap = ttk.Frame(frame)
                expand_row = is_proj and key == "objective"
                t_wrap.grid(row=g_row, column=g_col + 1, columnspan=g_span, sticky=("nsew" if expand_row else "ew"), padx=val_padx, pady=row_pad)
                if expand_row:
                    frame.rowconfigure(g_row, weight=1)
                t_wrap.columnconfigure(0, weight=1)
                t_wrap.rowconfigure(0, weight=1)
                h_lines = 5 if expand_row else 3
                w = tk.Text(
                    t_wrap, height=h_lines, wrap="word", font=("Segoe UI", 9),
                    bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken",
                )
                tsb = ttk.Scrollbar(t_wrap, orient="vertical", command=w.yview)
                w.configure(yscrollcommand=tsb.set)
                w.grid(row=0, column=0, sticky="nsew")
                tsb.grid(row=0, column=1, sticky="ns")
                if val:
                    w.insert("1.0", val)
                w.bind("<KeyRelease>", lambda _e, k=kind: self._mark_dirty(k))
                store[key] = (f, w)
            else:
                var = tk.StringVar(value=val)
                w = ttk.Entry(frame, textvariable=var, width=26 if g_span == 1 else 48)
                w.grid(row=g_row, column=g_col + 1, columnspan=g_span, sticky="ew", padx=val_padx, pady=row_pad)
                var.trace_add("write", lambda *_a, k=kind: self._mark_dirty(k))
                store[key] = (f, var)
        if not self._loading:
            self._sync_panel_locks()

    def get_template_values(self, kind: str) -> dict[str, str]:
        store = self._proj_field_widgets if kind == "project" else self._task_field_widgets
        out: dict[str, str] = {}
        for key, (_f, w) in store.items():
            if isinstance(w, tk.StringVar):
                out[key] = w.get().strip()
            elif isinstance(w, tk.Text):
                out[key] = w.get("1.0", "end-1c").strip()
        return out

    def set_template_field_value(self, kind: str, key: str, value: str) -> None:
        store = self._proj_field_widgets if kind == "project" else self._task_field_widgets
        if key not in store:
            return
        _f, w = store[key]
        if isinstance(w, tk.StringVar):
            w.set(value)
        elif isinstance(w, tk.Text):
            w.delete("1.0", "end")
            w.insert("1.0", value)
        self._mark_dirty(kind)

    def _run_ai_template(self, kind: str, *, synchronous: bool = False) -> dict[str, Any] | None:
        is_proj = kind == "project"
        desc = (self.proj_ai_desc_v if is_proj else self.task_ai_desc_v).get().strip()
        st_var = self.proj_ai_status_v if is_proj else self.task_ai_status_v
        btn = self.proj_ai_gen_btn if is_proj else self.task_ai_gen_btn
        save_flag = bool((self.proj_ai_save_v if is_proj else self.task_ai_save_v).get())
        llm_cfg = {"provider": self.pv.get().strip() or "openai", "base_url": self.uv.get().strip(), "model": self.mv.get().strip()}
        api_key = self.kv.get().strip()
        pt = self._effective_playbook_platform()
        wos = self.wo_v.get().strip() or self._detect_os()
        svcs = list(self._services)

        st_var.set("Generating structured template via verified LLM...")
        btn.configure(state="disabled")

        def _apply(res: dict[str, Any]) -> None:
            if not self.winfo_exists():
                return
            btn.configure(state="normal")
            tpl = res["template"]
            if save_flag:
                try:
                    tpl = hpb.save_custom_template(tpl, app_root=self._app_root)
                except Exception:
                    pass
            if is_proj:
                self._active_proj_tpl = tpl
                self._proj_tpl_map[tpl["title"]] = tpl
            else:
                self._active_task_tpl = tpl
                self._task_tpl_map[tpl["title"]] = tpl
            self._render_template_fields(kind, tpl)
            st_var.set(res.get("message", "Template ready."))
            self._mark_dirty(kind)

        def _work() -> dict[str, Any]:
            return hpb.generate_ai_template(
                llm_cfg=llm_cfg, api_key=api_key, entity_type=kind,
                project_type=pt, workspace_os=wos, services=svcs, user_description=desc,
            )

        if synchronous:
            res = _work()
            _apply(res)
            return res

        def _bg() -> None:
            res = _work()
            try:
                self._app.after(0, lambda r=res: _apply(r))
            except Exception:
                pass

        threading.Thread(target=_bg, daemon=True).start()
        return None

    # --- LLM Model Auto-Refresh ---
    def _refresh_models_now(self) -> None:
        self._fetch_gen += 1
        my_gen = self._fetch_gen
        p_val, u_val, k_val = self.pv.get().strip(), self.uv.get().strip(), self.kv.get().strip()
        self.mst_v.set("Fetching available models...")

        def _bg() -> None:
            _ok, mdls, msg = self._fetch_models(p_val, u_val, k_val, timeout=4.0)

            def _apply() -> None:
                if my_gen != self._fetch_gen or not self.winfo_exists():
                    return
                if mdls:
                    self.llm_model_cb.configure(values=mdls)
                    cur_m = self.mv.get().strip()
                    if not cur_m or cur_m not in mdls:
                        prev_l = self._loading
                        self._loading = True
                        try:
                            self.mv.set(mdls[0])
                        finally:
                            self._loading = prev_l
                self.mst_v.set(msg)
                if _ok and mdls and self.mv.get().strip() in mdls and not self.verified.get("llm"):
                    if callable(getattr(self._app, "_on_live_llm_detected", None)):
                        self._app._on_live_llm_detected(self.pv.get().strip(), self.uv.get().strip(), self.mv.get().strip())

            try:
                self._app.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_bg, daemon=True).start()

    def _schedule_refresh(self, *_a) -> None:
        if self._debounce_id:
            try:
                self._app.after_cancel(self._debounce_id)
            except Exception:
                pass
        self._debounce_id = self._app.after(450, self._refresh_models_now)

    def _pick_best_local(self) -> None:
        best = self._pick_best(self._app_root)
        if best:
            self.pv.set("openai")
            self.uv.set(best["base_url"])
            self.mv.set(best["model"])
            self.mst_v.set(best["reason"])
        else:
            self.mst_v.set("No .gguf models found in .\\LocalLLM\\models.")

    # --- Per-Object Verification, Save & Gate ---
    def _set_panel_badge(self, key: str, text: str, color: str) -> None:
        lbl = self._badge_lbls.get(key)
        if lbl is not None and lbl.winfo_exists():
            lbl.configure(text=text, fg=BRAG_HEX.get(color, "#000000"))

    def _refresh_panel_badge(self, key: str) -> None:
        if self.verified.get(key):
            self._set_panel_badge(key, "Verified & Saved", "green")
        else:
            self._set_panel_badge(key, "Not Verified — click Verify / Save", "amber")

    def _mark_dirty(self, key: str) -> None:
        if self._loading:
            return
        self._panel_errors.pop(key, None)
        self._panel_success.pop(key, None)
        if self.verified.get(key):
            self.verified[key] = False
        self._refresh_panel_badge(key)
        self._update_gate_state()

    def _split_folders(self, raw: str) -> list[str]:
        out: list[str] = []
        for x in (raw or "").split(";"):
            p = x.strip()
            if p and p not in out:
                out.append(p)
        return out

    def _validate_template_fields(self, kind: str) -> tuple[bool, str, dict[str, str]]:
        tpl = self._active_proj_tpl if kind == "project" else self._active_task_tpl
        vals = self.get_template_values(kind)
        missing: list[str] = []
        if tpl:
            for f in (tpl.get("fields") or []):
                if f.get("required") and not vals.get(str(f.get("key") or "")):
                    missing.append(str(f.get("caption") or f.get("key")))
        if missing:
            return False, f"Missing required template field(s): {', '.join(missing)}", vals
        return True, "", vals

    def _report_panel_validation(self, key: str, ok: bool, msg: str) -> bool:
        """Persist and display unmistakable red validation error or green save confirmation."""
        if ok:
            self._panel_errors.pop(key, None)
            self._panel_success[key] = msg or "Verified & Saved"
            self.verified[key] = True
            self._set_panel_badge(key, self._panel_success[key], "green")
        else:
            self._panel_success.pop(key, None)
            self._panel_errors[key] = msg or "Validation failed — check required fields marked *."
            self.verified[key] = False
            self._set_panel_badge(key, self._panel_errors[key], "red")
        if hasattr(self._app, "help_var"):
            try:
                self._app.help_var.set(self._panel_success.get(key) if ok else self._panel_errors.get(key, ""))
            except Exception:
                pass
        self._update_gate_state()
        return bool(ok)

    def _verify_save_llm(self) -> bool:
        prov = self.pv.get().strip().lower() or "openai"
        url = self.uv.get().strip()
        mdl = self.mv.get().strip()
        key = self.kv.get().strip()
        if not mdl:
            return self._report_panel_validation("llm", False, "Cannot save — LLM Model is required.")
        if prov == "gemini" and not key:
            return self._report_panel_validation("llm", False, "Cannot save — Gemini API Key is required.")
        if prov != "gemini" and not url:
            return self._report_panel_validation("llm", False, "Cannot save — Base URL is required.")

        llm_data = {"provider": prov, "base_url": url, "model": mdl}
        try:
            if self._on_verify_llm is not None:
                ok, msg = self._on_verify_llm(llm_data, key)
            else:
                ok_p, mdls, pmsg = self._fetch_models(prov, url, key, timeout=3.5)
                if not ok_p:
                    ok, msg = False, pmsg
                elif mdls and mdl not in mdls:
                    ok, msg = False, f"Model '{mdl}' not reported by server ({len(mdls)} available)."
                else:
                    ok, msg = True, f"Verified & Saved ({prov} / {mdl})"
        except Exception as ex:
            ok, msg = False, f"LLM verification failed: {ex}"
        res = self._report_panel_validation("llm", bool(ok), msg)
        if res and self._selected_node_id == "llm":
            self.select_node("project" if self.verified.get("workspace") else "workspace")
        return res

    def _check_test_workspace(self) -> dict[str, Any]:
        """Embedded Check / Test for Workspace: can the application connect/access this Workspace (honoring custom port)?"""
        try:
            p_int = max(0, min(65535, int((self.wpt_v.get() or "0").strip())))
        except ValueError:
            res = {"ok": False, "kind": "workspace", "summary": "[FAIL] Invalid Port: must be 0-65535.", "details": []}
            self._last_check_result = res
            self._set_panel_badge("workspace", res["summary"], "red")
            return res
        ws_data = {
            "name": self.wn_v.get().strip() or "localhost",
            "host": self.wh_v.get().strip() or "127.0.0.1",
            "os_type": self.wo_v.get().strip() or self._detect_os(),
            "protocol": self.wp_v.get().strip() or "local",
            "port": p_int,
            "url": self.wu_v.get().strip(),
            "connections": list(self._connections),
            "services": list(self._services),
            "folders": self._split_folders(self.wf_v.get()),
        }
        res = bk.check_test_workspace(ws_data)
        if res.get("ok") and hpb.supports_open_interpreter(ws_data["os_type"]):
            remote = self._is_remote_workspace()
            proto_d, port_d = self._best_deploy_connection()
            if (not remote) or bk.has_target_credential(ws_data["host"], port_d, proto_d, vault_path=self._ws_vault_path()):
                oi_r = self.detect_workspace_open_interpreter(refresh=True)
                res["open_interpreter"] = oi_r
                res.setdefault("details", []).append(oi_r.get("summary") or "")
                self._sync_oi_deploy_btn_state()
        self._last_check_result = res
        self._set_panel_badge("workspace", res["summary"], ("green" if res["ok"] else "red"))
        return res

    def _check_test_project_folders(self) -> dict[str, Any]:
        """Embedded Check / Test for Project & Attached Folders: can the application access (read/write) the folder(s)?"""
        meta = self._node_meta.get(self._selected_node_id) or {}
        if meta.get("kind") == "folder" and str(meta.get("path") or "").strip():
            res = bk.check_test_folder(str(meta["path"]))
            self._last_check_result = res
            self._set_panel_badge("project", res["summary"], ("green" if res["ok"] else "red"))
            return res
        pdir = self.pd_v.get().strip()
        extra = self._split_folders(self.pf_extra_v.get())
        folders = ([pdir] if pdir else []) + [f for f in extra if f != pdir]
        if not folders:
            res = {"ok": False, "kind": "folder", "checks": [], "summary": "[FAIL] Project Folder is blank."}
            self._last_check_result = res
            self._set_panel_badge("project", res["summary"], "red")
            return res
        checks = [bk.check_test_folder(f) for f in folders]
        ok_all = all(c["ok"] for c in checks)
        if ok_all:
            summary = checks[0]["summary"] if len(checks) == 1 else f"[PASS] All {len(checks)} folder(s) accessible (read/write OK)"
        else:
            first_bad = next(c for c in checks if not c["ok"])
            summary = first_bad["summary"]
        res = {"ok": ok_all, "kind": "folder", "checks": checks, "summary": summary}
        self._last_check_result = res
        self._set_panel_badge("project", summary, ("green" if ok_all else "red"))
        return res

    def _check_test_task(self) -> dict[str, Any]:
        """Embedded Check / Test for Task: uses explicit 'How to Check / Test' input or implicit wording in the Task."""
        payload = self._collect_task_form_payload()
        try:
            ws_port = max(0, min(65535, int((self.wpt_v.get() or "0").strip())))
        except ValueError:
            ws_port = 0
        ws_data = {
            "name": self.wn_v.get().strip() or "localhost",
            "host": self.wh_v.get().strip() or "127.0.0.1",
            "os_type": self.wo_v.get().strip() or self._detect_os(),
            "protocol": self.wp_v.get().strip() or "local",
            "port": ws_port,
            "url": self.wu_v.get().strip(),
            "folders": self._split_folders(self.wf_v.get()),
        }
        res = bk.check_test_task(payload, project_dir=payload.get("project_folder") or "", workspace=ws_data)
        self._last_check_result = res
        self._set_panel_badge("task", res["summary"], ("green" if res["ok"] else "red"))
        if res["ok"] and (not getattr(self._app, "_start_hidden", False)) and callable(self._on_send_to_cline):
            chk_payload = dict(payload)
            chk_payload["title"] = f"Check / Test: {payload.get('title') or 'Task'}"
            chk_payload["description"] = res["prompt"]
            self._on_send_to_cline(chk_payload)
        return res

    def _verify_save_workspace(self) -> bool:
        nm = self.wn_v.get().strip()
        host = self.wh_v.get().strip()
        os_t = self.wo_v.get().strip() or self._detect_os()
        missing: list[str] = []
        if not nm:
            missing.append("Workspace Name")
        if not host:
            missing.append("Host / IP")
        if missing:
            return self._report_panel_validation("workspace", False, f"Cannot save — missing required field(s): {', '.join(missing)}.")
        try:
            p_int = max(0, min(65535, int((self.wpt_v.get() or "0").strip())))
        except ValueError:
            return self._report_panel_validation("workspace", False, "Invalid Port: must be a whole number between 0 and 65535.")
        ws_data = {
            "name": nm, "host": host, "os_type": os_t, "protocol": self.wp_v.get().strip() or "local",
            "port": p_int, "url": self.wu_v.get().strip(),
            "connections": list(self._connections),
            "services": list(self._services),
            "folders": self._split_folders(self.wf_v.get()),
        }
        try:
            if self._on_verify_workspace is not None:
                ok, msg = self._on_verify_workspace(ws_data)
            else:
                ok, msg = True, f"Verified & Saved ({nm} / {os_t})"
        except Exception as ex:
            ok, msg = False, f"Workspace save failed: {ex}"
        if ok and self.has_active_tasks():
            self._key_fields_unlocked["workspace"] = False
        return self._report_panel_validation("workspace", bool(ok), msg)

    def _verify_save_project(self) -> bool:
        pname = self.pn_v.get().strip()
        pdir = self.pd_v.get().strip()
        raw_ptype = self.pt_v.get().strip() or "IT Services"
        hi_ptype, subs = proj.normalize_project_type_and_subcategories(raw_ptype, self.get_selected_subcategories())
        ptype = raw_ptype if raw_ptype in proj.PLATFORM_TEMPLATE_DIRS else hi_ptype
        self._proj_selected_subcats = list(subs)
        problems: list[str] = []
        if not pname:
            problems.append("Project Name")
        if not pdir:
            problems.append("Project Folder")
        ok_f, err_f, vals = self._validate_template_fields("project")
        if problems:
            extra = f" ({err_f})" if (not ok_f and err_f) else ""
            return self._report_panel_validation(
                "project", False, f"Cannot save — missing required field(s): {', '.join(problems)}{extra}.",
            )
        if not ok_f:
            return self._report_panel_validation("project", False, f"Cannot save — {err_f}.")
        self._proj_saved_values = dict(vals)
        extra_f = self._split_folders(self.pf_extra_v.get())
        tpl = self._active_proj_tpl
        proj_data = {
            "name": pname, "project_type": hi_ptype, "raw_project_type": ptype,
            "subcategories": list(subs),
            "scope_description": self.p_scope_v.get().strip(),
            "is_standalone_app": bool(self.p_standalone_v.get()),
            "preferred_ide": (self.p_ide_v.get().strip() if hi_ptype == "Software Application" else ""),
            "folder": pdir, "extra_folders": extra_f,
            "github_repo_url": self.pg_url_v.get().strip(),
            "github_local_dir": self.pg_dir_v.get().strip(),
            "template_id": str((tpl or {}).get("id") or ""),
            "template_title": str((tpl or {}).get("title") or self.ptpl_v.get().strip()),
            "template": tpl, "fields": vals,
            "workspace": {
                "name": self.wn_v.get().strip(), "host": self.wh_v.get().strip(),
                "os_type": self.wo_v.get().strip(), "services": list(self._services),
            },
        }
        try:
            if self._on_verify_project is not None:
                ok, msg = self._on_verify_project(proj_data)
            else:
                proj.create_project(pdir, ptype, project_name=pname)
                ok, msg = True, f"Verified & Saved ({pname} / {ptype})"
        except Exception as ex:
            ok, msg = False, f"Project save failed: {ex}"
        if ok and self.has_active_tasks():
            self._key_fields_unlocked["project"] = False
        return self._report_panel_validation("project", bool(ok), msg)

    def _collect_task_form_payload(self) -> dict[str, Any]:
        """Collect all current unified Task / Error / Enhancement form values into a clean dict."""
        vals = self.get_template_values("task")
        desc = self.task_desc_txt.get("1.0", "end-1c").strip() if hasattr(self, "task_desc_txt") else ""
        notes = self.task_notes_txt.get("1.0", "end-1c").strip() if hasattr(self, "task_notes_txt") else ""
        tpl = self._active_task_tpl
        pctx = dict(self._task_parent_ctx or {"kind": "project", "iid": "project", "label": self.pn_v.get().strip() or "Project"})
        existing = next((t for t in self._tasks if self._active_task_uid and t.get("uid") == self._active_task_uid), None)
        item_type = self.t_type_v.get().strip() or "Task"
        if item_type not in WORK_ITEM_TYPES:
            item_type = "Task"
        return {
            "uid": self._active_task_uid,
            "db_id": existing.get("db_id") if existing else None,
            "enh_id": existing.get("enh_id") if existing else None,
            "task_dir": str(existing.get("task_dir") or "") if existing else "",
            "item_type": item_type,
            "priority": self.t_prio_v.get().strip() or "Medium",
            "status": self.t_status_v.get().strip() or "Open",
            "schedule_type": ("scheduled" if self.t_sched_type_v.get().strip().lower() == "scheduled" else "one_off"),
            "schedule_cadence": (self.t_sched_cad_v.get().strip() if self.t_sched_type_v.get().strip().lower() == "scheduled" else ""),
            "schedule_time": (self.t_sched_time_v.get().strip() if self.t_sched_type_v.get().strip().lower() == "scheduled" else ""),
            "app_area": self.t_area_v.get().strip(),
            "ui_element": self.t_elem_v.get().strip(),
            "title": self.tt_v.get().strip(),
            "description": desc,
            "check_test": notes,
            "how_to_check_test": notes,
            "comments": notes,
            "project_name": self.pn_v.get().strip() or (Path(self.pd_v.get().strip()).name if self.pd_v.get().strip() else ""),
            "project_type": self.pt_v.get().strip() or "IT Services",
            "project_folder": self.pd_v.get().strip(),
            "workspace_name": self.wn_v.get().strip() or "localhost",
            "parent_kind": pctx.get("kind", "project"),
            "parent_iid": pctx.get("iid", "project"),
            "parent_label": f"{str(pctx.get('kind') or 'project').title()} '{pctx.get('label') or 'Project'}'",
            "parent_task_id": pctx.get("db_id") if pctx.get("kind") == "task" else None,
            "template_id": str((tpl or {}).get("id") or ""),
            "template_title": str((tpl or {}).get("title") or ("" if self.tpl_v.get().strip() == STANDARD_ITEM_TEMPLATE else self.tpl_v.get().strip())),
            "template": tpl,
            "fields": vals,
            "folders": self._split_folders(self.tf_v.get()),
            "workspace": {
                "name": self.wn_v.get().strip(), "host": self.wh_v.get().strip(),
                "os_type": self.wo_v.get().strip(), "services": list(self._services),
            },
        }

    def _toggle_task_closed(self) -> bool:
        """Mark the current Task / Error / Enhancement Closed (auto-stamping Closed date) or Reopen it."""
        cur_st = self.t_status_v.get().strip() or "Open"
        self.t_status_v.set("Open" if cur_st in ("Closed", "Completed") else "Closed")
        self._sync_task_card_header()
        return self._verify_save_task()

    def _send_active_task_to_cline(self) -> dict[str, Any] | None:
        """Save, export (.md + .json), enable Plan mode, switch to Cline view, and start processing automatically."""
        if not self._verify_save_task():
            return None
        payload = self._collect_task_form_payload()
        existing = next((t for t in self._tasks if self._active_task_uid and t.get("uid") == self._active_task_uid), None)
        if existing:
            payload["task_dir"] = str(existing.get("task_dir") or payload.get("task_dir") or "")
            payload["created_date"] = str(existing.get("created_date") or "")
            payload["actual_date"] = str(existing.get("actual_date") or "")
        if callable(self._on_send_to_cline):
            res = self._on_send_to_cline(payload)
        else:
            pdir = payload.get("project_folder") or str(self._app_root)
            out_dir = Path(payload["task_dir"]) if payload.get("task_dir") else (Path(pdir) / "Tasks")
            res = bk.export_work_item_for_cline(out_dir, payload)
        self._last_sent_export = res
        return res

    def _verify_save_task(self) -> bool:
        task_data = self._collect_task_form_payload()
        _pdt, title = bk.split_task_date_prefix(task_data["title"])
        task_data["title"] = title
        if _pdt and not str(task_data.get("created_date") or "").strip():
            task_data["created_date"] = _pdt
        if title != self.tt_v.get().strip():
            self.tt_v.set(title)
        pdir = task_data["project_folder"]
        item_type = task_data["item_type"]
        problems: list[str] = []
        if not title:
            problems.append("Title / Summary")
        if not pdir:
            problems.append("Project Folder (save Project Details first)")
        ok_f, err_f, vals = self._validate_template_fields("task")
        if problems:
            extra = f" ({err_f})" if (not ok_f and err_f) else ""
            return self._report_panel_validation(
                "task", False, f"Cannot save — missing required field(s): {', '.join(problems)}{extra}.",
            )
        if not ok_f:
            return self._report_panel_validation("task", False, f"Cannot save — {err_f}.")
        self._task_saved_values = dict(vals)
        self.tg_v.set(task_data["description"] or vals.get("objective") or vals.get("symptom") or vals.get("packages") or next(iter(vals.values()), ""))
        self.ta_v.set(vals.get("acceptance") or "")
        saved_meta: dict[str, Any] = {}
        try:
            if self._on_verify_task is not None:
                ret = self._on_verify_task(task_data)
                if isinstance(ret, tuple) and len(ret) >= 2:
                    ok, msg = bool(ret[0]), str(ret[1])
                    if len(ret) >= 3 and isinstance(ret[2], dict):
                        saved_meta = dict(ret[2])
                else:
                    ok, msg = bool(ret), f"Verified & Saved {item_type} '{title}'"
            else:
                ok, msg = True, f"Verified & Saved {item_type} '{title}'"
        except Exception as ex:
            ok, msg = False, f"Save failed: {ex}"
        if ok:
            today_s = _dt.date.today().isoformat()
            c_dt = str(saved_meta.get("created_date") or saved_meta.get("created_at") or today_s)
            cl_dt = str(saved_meta.get("actual_date") or saved_meta.get("closed_at") or (today_s if task_data["status"] in ("Closed", "Completed") else ""))
            self.t_dates_v.set(f"Created: {c_dt[:16]}  |  Closed: {cl_dt[:16] or '—'}")
            target_uid = self._active_task_uid
            existing = next((t for t in self._tasks if target_uid and t.get("uid") == target_uid), None)
            rec_update = {
                "title": title,
                "item_type": item_type,
                "priority": task_data["priority"],
                "status": task_data["status"],
                "schedule_type": task_data["schedule_type"],
                "schedule_cadence": task_data["schedule_cadence"],
                "schedule_time": task_data["schedule_time"],
                "app_area": task_data["app_area"],
                "ui_element": task_data["ui_element"],
                "description": task_data["description"],
                "comments": task_data["comments"],
                "created_date": c_dt,
                "actual_date": cl_dt,
                "template_title": task_data["template_title"],
                "folders": list(task_data["folders"]),
                "fields": dict(vals),
                "hidden": False,
            }
            if saved_meta.get("id") is not None:
                rec_update["db_id"] = saved_meta["id"]
            if saved_meta.get("enh_id") is not None:
                rec_update["enh_id"] = saved_meta["enh_id"]
            if saved_meta.get("task_dir"):
                rec_update["task_dir"] = str(saved_meta["task_dir"])
            if existing is not None:
                existing.update(rec_update)
            else:
                target_uid = f"task_{len(self._tasks)}_{int(_dt.datetime.now().timestamp())}"
                new_rec = {
                    "uid": target_uid,
                    "db_id": saved_meta.get("id"),
                    "enh_id": saved_meta.get("enh_id"),
                    "parent_kind": task_data["parent_kind"],
                    "parent_iid": task_data["parent_iid"],
                    "parent_task_id": task_data["parent_task_id"],
                    **rec_update,
                }
                self._tasks.append(new_rec)
                self._active_task_uid = target_uid
            self._creating_new_task = False
            self._selected_node_id = target_uid
            self._sync_task_card_header()
        return self._report_panel_validation("task", bool(ok), msg)

    def collect_missing(self) -> list[str]:
        labels = (("llm", "LLM Server/Model"), ("workspace", "Workspace"), ("project", "Project"), ("task", "Task"))
        return [lbl for k, lbl in labels if not self.verified.get(k)]

    def can_open_cline(self) -> bool:
        """Open in Cline is always available whenever at least one LLM is online."""
        if self._is_llm_online_fn is not None:
            try:
                return bool(self._is_llm_online_fn())
            except Exception:
                pass
        return bool(self.verified.get("llm"))

    def _update_gate_state(self) -> None:
        self._sync_panel_locks()
        if not self._loading:
            self.refresh_hierarchy_tree(select_id=self._selected_node_id)
        miss = self.collect_missing()
        ready = len(miss) == 0
        can_open = self.can_open_cline()
        if self.launch_cline_btn is not None:
            try:
                if self.launch_cline_btn.winfo_exists():
                    if hasattr(self._app, "_set_btn_state"):
                        self._app._set_btn_state(
                            self.launch_cline_btn, "normal" if can_open else "disabled",
                            tip=(
                                "Open in Embedded Cline Console."
                                if can_open else "Disabled: at least one LLM must be online to open in Cline."
                            ),
                        )
                    elif hasattr(self._app, "_set_inline_btn"):
                        self._app._set_inline_btn(self.launch_cline_btn, state=("normal" if can_open else "disabled"))
                    else:
                        self.launch_cline_btn.configure(state=("normal" if can_open else "disabled"))
            except tk.TclError:
                pass
        if self._on_gate_change is not None:
            try:
                self._on_gate_change(ready, miss)
            except Exception:
                pass

    def _open_cline_clicked(self) -> None:
        if not self.can_open_cline():
            self._update_gate_state()
            return
        self._on_open_cline()

