"""Inline Errors & Enhancements Panel for AI Primer Agent.

Mounts directly beneath the active Details form inside Project Explorer so every
recorded Error Report or Enhancement Request is automatically attached to the
currently selected Project, Workspace, and/or Task parent. Includes a compact
list, inline quick-entry form, automatic Created/Closed timestamps, and 1-click
'Export for Cline' packaging with regression-pack update instructions.
"""

from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import scrolledtext, ttk
from typing import Any

import hub_backend as bk
import hub_chat_ui as _hcui

messagebox = _hcui.centered_messagebox

UI_BG = "#f2f2f2"
UI_HDR_BG = "#e6e6e6"
UI_CARD_BG = "#ffffff"
BTN_EN_BG = "#e6e6e6"
BTN_EN_FG = "#000000"
BTN_EN_ACT = "#d6d6d6"


class InlineEnhancementsPanel(ttk.Frame):
    """Context-aware inline Errors & Enhancements tracker attached to the selected Project / Workspace / Task."""

    def __init__(self, parent: tk.Misc, app: Any) -> None:
        super().__init__(parent, padding=(4, 4, 4, 2))
        self.app = app
        self._selected_id: int | None = None
        self._items_by_id: dict[int, dict] = {}
        self._last_export: dict | None = None
        self._parent_ctx: dict[str, Any] = {
            "scope_kind": "project",
            "project_id": None,
            "workspace_id": None,
            "task_id": None,
            "project_name": "",
            "workspace_name": "",
            "task_title": "",
            "project_folder": "",
        }
        self._build_ui()
        self.refresh_list()

    def _db_path(self):
        return getattr(self.app, "_db_path", None)

    def _bind_hover(self, widget: tk.Misc, tip: str) -> None:
        fn = getattr(self.app, "_bind_hover", None)
        if callable(fn):
            fn(widget, tip)

    def _make_fixed_btn(self, parent: tk.Misc, text: str, cmd, tip: str, *, px_w: int = 114, px_h: int = 26) -> tuple[tk.Frame, tk.Button]:
        wrap = tk.Frame(parent, width=px_w, height=px_h, bg=UI_BG)
        wrap.pack_propagate(False)
        btn = tk.Button(
            wrap,
            text=text,
            command=cmd,
            font=("Segoe UI", 8, "bold"),
            relief="raised",
            bd=1,
            cursor="hand2",
            bg=BTN_EN_BG,
            fg=BTN_EN_FG,
            activebackground=BTN_EN_ACT,
            activeforeground=BTN_EN_FG,
        )
        btn.pack(fill="both", expand=True)
        self._bind_hover(btn, tip)
        return wrap, btn

    def _build_ui(self) -> None:
        card = ttk.LabelFrame(self, text="Errors and Enhancements", padding=6)
        card.pack(fill="both", expand=True)
        self._card = card

        top = ttk.Frame(card)
        top.pack(fill="x", pady=(0, 4))

        self.parent_badge_var = tk.StringVar(value="Attached to: (Active Project)")
        self.parent_badge_lbl = tk.Label(
            top,
            textvariable=self.parent_badge_var,
            bg="#e8eef6",
            fg="#0c2d57",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            padx=6,
            pady=2,
        )
        self.parent_badge_lbl.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ttk.Label(top, text="Scope:", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.flt_scope_var = tk.StringVar(value="Selected Parent")
        self.flt_scope_cb = ttk.Combobox(
            top,
            textvariable=self.flt_scope_var,
            state="readonly",
            width=15,
            values=("Selected Parent", "Whole Project", "All Items"),
        )
        self.flt_scope_cb.pack(side="left", padx=(3, 8))
        self.flt_scope_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh_list())

        ttk.Label(top, text="Status:", font=("Segoe UI", 8, "bold")).pack(side="left")
        self.flt_status_var = tk.StringVar(value="Outstanding (Open/In Progress)")
        self.flt_status_cb = ttk.Combobox(
            top,
            textvariable=self.flt_status_var,
            state="readonly",
            width=22,
            values=("Outstanding (Open/In Progress)", "All", "Open", "In Progress", "Closed"),
        )
        self.flt_status_cb.pack(side="left", padx=(3, 0))
        self.flt_status_cb.bind("<<ComboboxSelected>>", lambda _e: self.refresh_list())

        # Uniform fixed-size action buttons (never stretch when the application window resizes)
        btn_bar = ttk.Frame(card)
        btn_bar.pack(fill="x", pady=(0, 4))

        w_new, self.new_btn = self._make_fixed_btn(
            btn_bar, "New Item", self.new_item,
            "Start a new Error Report or Enhancement Request attached to the currently selected item.",
        )
        w_new.pack(side="left", padx=(0, 6))

        w_save, self.save_btn = self._make_fixed_btn(
            btn_bar, "Save Item", self.save_item,
            "Save this Error Report or Enhancement Request attached to the active parent (auto-stamps Created / Closed).",
        )
        w_save.pack(side="left", padx=(0, 6))

        w_close, self.close_reopen_btn = self._make_fixed_btn(
            btn_bar, "Mark Closed", self.toggle_selected_closed,
            "Mark the selected item Closed (auto-stamps Date Closed) or Reopen it.",
        )
        w_close.pack(side="left", padx=(0, 6))

        w_del, self.delete_btn = self._make_fixed_btn(
            btn_bar, "Delete Item", self.delete_selected,
            "Delete the selected Error Report or Enhancement Request.",
        )
        w_del.pack(side="left", padx=(0, 6))

        w_exp, self.export_btn = self._make_fixed_btn(
            btn_bar, "Send to Cline", self.export_for_cline,
            "Export items to Markdown + JSON and send to Cline in Plan mode automatically.",
        )
        w_exp.pack(side="left")
        self.action_btn_wraps: list[tk.Frame] = [w_new, w_save, w_close, w_del, w_exp]
        self.action_btns: list[tk.Button] = [self.new_btn, self.save_btn, self.close_reopen_btn, self.delete_btn, self.export_btn]

        fbody = ttk.Frame(card)
        fbody.pack(fill="x", pady=(0, 4))
        for col_i in (1, 3, 5):
            fbody.columnconfigure(col_i, weight=1)

        ttk.Label(fbody, text="Type *:", font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w", pady=2)
        self.type_var = tk.StringVar(value="Error Report")
        self.type_cb = ttk.Combobox(
            fbody, textvariable=self.type_var, state="readonly", values=bk.ENHANCEMENT_TYPES, width=18,
        )
        self.type_cb.grid(row=0, column=1, sticky="ew", padx=(4, 8), pady=2)

        ttk.Label(fbody, text="Priority *:", font=("Segoe UI", 8, "bold")).grid(row=0, column=2, sticky="w", pady=2)
        self.prio_var = tk.StringVar(value="Medium")
        self.prio_cb = ttk.Combobox(
            fbody, textvariable=self.prio_var, state="readonly", values=bk.ENHANCEMENT_PRIORITIES, width=10,
        )
        self.prio_cb.grid(row=0, column=3, sticky="ew", padx=(4, 8), pady=2)

        ttk.Label(fbody, text="Status:", font=("Segoe UI", 8, "bold")).grid(row=0, column=4, sticky="w", pady=2)
        self.status_var = tk.StringVar(value="Open")
        self.status_cb = ttk.Combobox(
            fbody, textvariable=self.status_var, state="readonly", values=bk.ENHANCEMENT_STATUSES, width=12,
        )
        self.status_cb.grid(row=0, column=5, sticky="ew", padx=(4, 0), pady=2)

        ttk.Label(fbody, text="Area:", font=("Segoe UI", 8, "bold")).grid(row=1, column=0, sticky="w", pady=2)
        areas = tuple(bk.ENHANCEMENT_AREA_ELEMENTS.keys())
        self.area_var = tk.StringVar(value=areas[0])
        self.area_cb = ttk.Combobox(
            fbody, textvariable=self.area_var, state="readonly", values=areas, width=22,
        )
        self.area_cb.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(4, 8), pady=2)
        self.area_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_ui_elements_for_area())

        ttk.Label(fbody, text="UI Element:", font=("Segoe UI", 8, "bold")).grid(row=1, column=3, sticky="w", pady=2)
        self.elem_var = tk.StringVar(value=bk.ENHANCEMENT_AREA_ELEMENTS[areas[0]][0])
        self.elem_cb = ttk.Combobox(
            fbody, textvariable=self.elem_var, values=bk.ENHANCEMENT_AREA_ELEMENTS[areas[0]], width=22,
        )
        self.elem_cb.grid(row=1, column=4, columnspan=2, sticky="ew", padx=(4, 0), pady=2)

        ttk.Label(fbody, text="Summary *:", font=("Segoe UI", 8, "bold")).grid(row=2, column=0, sticky="w", pady=2)
        self.title_var = tk.StringVar(value="")
        self.title_ent = ttk.Entry(fbody, textvariable=self.title_var)
        self.title_ent.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(4, 8), pady=2)

        self.dates_var = tk.StringVar(value="Created: (auto) | Closed: —")
        tk.Label(
            fbody, textvariable=self.dates_var, bg=UI_BG, fg="#495057", font=("Segoe UI", 8), anchor="e",
        ).grid(row=2, column=4, columnspan=2, sticky="ew", pady=2)

        ttk.Label(fbody, text="Details:", font=("Segoe UI", 8, "bold")).grid(row=3, column=0, sticky="nw", pady=2)
        self.desc_txt = scrolledtext.ScrolledText(
            fbody, height=3, wrap="word", font=("Segoe UI", 9), bg=UI_CARD_BG, fg="#000000",
        )
        self.desc_txt.grid(row=3, column=1, columnspan=5, sticky="ew", padx=(4, 0), pady=2)

        ttk.Label(fbody, text="Notes:", font=("Segoe UI", 8, "bold")).grid(row=4, column=0, sticky="w", pady=2)
        self.notes_var = tk.StringVar(value="")
        self.notes_ent = ttk.Entry(fbody, textvariable=self.notes_var)
        self.notes_ent.grid(row=4, column=1, columnspan=5, sticky="ew", padx=(4, 0), pady=2)

        tree_wrap = tk.Frame(card, bg="#ffffff", bd=1, relief="sunken")
        tree_wrap.pack(fill="both", expand=True, pady=(2, 2))
        cols = ("id", "request_type", "priority", "status", "context", "title", "created_at")
        self.tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", selectmode="browse", height=5)
        headings = [
            ("id", "ID", 40, "center"),
            ("request_type", "Type", 112, "w"),
            ("priority", "Priority", 60, "center"),
            ("status", "Status", 72, "center"),
            ("context", "Attached Parent", 150, "w"),
            ("title", "Summary", 200, "w"),
            ("created_at", "Created", 114, "center"),
        ]
        for cid, label, w, anc in headings:
            self.tree.heading(cid, text=label)
            self.tree.column(cid, width=w, minwidth=36, anchor=anc, stretch=(cid == "title"))
        self.tree.tag_configure("prio_high", foreground="#c62828")
        self.tree.tag_configure("prio_medium", foreground="#b45309")
        self.tree.tag_configure("prio_low", foreground="#1e7a46")
        self.tree.tag_configure("status_closed", foreground="#1d4ed8")

        ysb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select_row())

        self.feedback_var = tk.StringVar(
            value="Log an Error Report or Enhancement Request above — it attaches automatically to the selected Project / Workspace / Task."
        )
        self.feedback_lbl = tk.Label(
            card, textvariable=self.feedback_var, bg=UI_HDR_BG, fg="#1f2937",
            font=("Segoe UI", 8), anchor="w", padx=6, pady=2,
        )
        self.feedback_lbl.pack(fill="x", pady=(2, 0))

    def set_parent_context(
        self,
        *,
        scope_kind: str = "project",
        project_id: int | None = None,
        workspace_id: int | None = None,
        task_id: int | None = None,
        project_name: str = "",
        workspace_name: str = "",
        task_title: str = "",
        project_folder: str = "",
    ) -> None:
        """Bind this panel automatically to the currently selected Project / Workspace / Task node."""
        self._parent_ctx = {
            "scope_kind": str(scope_kind or "project"),
            "project_id": int(project_id) if project_id not in (None, "", 0) else None,
            "workspace_id": int(workspace_id) if workspace_id not in (None, "", 0) else None,
            "task_id": int(task_id) if task_id not in (None, "", 0) else None,
            "project_name": str(project_name or "").strip(),
            "workspace_name": str(workspace_name or "").strip(),
            "task_title": str(task_title or "").strip(),
            "project_folder": str(project_folder or "").strip(),
        }
        parts: list[str] = []
        if self._parent_ctx["project_name"]:
            parts.append(f"Project: {self._parent_ctx['project_name']}")
        if self._parent_ctx["workspace_name"] and scope_kind in ("workspace", "service", "folder", "task"):
            parts.append(f"Workspace: {self._parent_ctx['workspace_name']}")
        if self._parent_ctx["task_title"] and scope_kind == "task":
            parts.append(f"Task: {self._parent_ctx['task_title']}")
        lbl = " / ".join(parts) if parts else "App-Wide"
        self.parent_badge_var.set(f"Attached to: {lbl}")

        if self._selected_id is None:
            area_map = {
                "llm": "LLM / Auto-Router / LocalLLM",
                "workspace": "Project Explorer",
                "service": "IT Services (Localhost / SSH / WinRM / RDP)",
                "project": "Project Explorer",
                "task": "Project Explorer",
            }
            want_area = area_map.get(scope_kind, "Project Explorer")
            if want_area in bk.ENHANCEMENT_AREA_ELEMENTS:
                self.area_var.set(want_area)
                self._sync_ui_elements_for_area()
        self.refresh_list()

    def _sync_ui_elements_for_area(self, keep_value: str | None = None) -> None:
        area = self.area_var.get().strip()
        opts = bk.ENHANCEMENT_AREA_ELEMENTS.get(area, ("General / Other",))
        self.elem_cb.configure(values=opts)
        if keep_value is not None and keep_value.strip():
            self.elem_var.set(keep_value.strip())
        elif self.elem_var.get().strip() not in opts:
            self.elem_var.set(opts[0])

    def _current_query_scope(self) -> dict[str, int | None]:
        scope = self.flt_scope_var.get()
        ctx = self._parent_ctx
        if scope == "All Items":
            return {"project_id": None, "workspace_id": None, "task_id": None}
        if scope == "Whole Project":
            return {"project_id": ctx.get("project_id"), "workspace_id": None, "task_id": None}
        sk = ctx.get("scope_kind") or "project"
        if sk == "task" and ctx.get("task_id") is not None:
            return {"project_id": ctx.get("project_id"), "workspace_id": None, "task_id": ctx.get("task_id")}
        if sk in ("workspace", "service") and ctx.get("workspace_id") is not None:
            return {"project_id": ctx.get("project_id"), "workspace_id": ctx.get("workspace_id"), "task_id": None}
        return {"project_id": ctx.get("project_id"), "workspace_id": None, "task_id": None}

    def refresh_list(self, select_id: int | None = None) -> list[dict]:
        qscope = self._current_query_scope()
        items = bk.list_enhancements(
            status=self.flt_status_var.get(),
            project_id=qscope["project_id"],
            workspace_id=qscope["workspace_id"],
            task_id=qscope["task_id"],
            db_path=self._db_path(),
        )
        self._items_by_id = {int(it["id"]): it for it in items}
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for it in items:
            iid = str(it["id"])
            st = str(it.get("status") or "Open")
            pr = str(it.get("priority") or "Medium")
            tag = "status_closed" if st == "Closed" else f"prio_{pr.lower()}"
            ctx_parts = [x for x in (it.get("project_name"), it.get("workspace_name"), it.get("task_title")) if x]
            ctx_lbl = " / ".join(ctx_parts) if ctx_parts else "(App-Wide)"
            self.tree.insert(
                "", "end", iid=iid, tags=(tag,),
                values=(
                    f"#{it['id']}",
                    it.get("request_type", ""),
                    pr,
                    st,
                    ctx_lbl,
                    it.get("title", ""),
                    str(it.get("created_at") or "")[:16].replace("T", " "),
                ),
            )
        target_sel = select_id if select_id is not None else self._selected_id
        if target_sel is not None and str(target_sel) in self.tree.get_children():
            self.tree.selection_set(str(target_sel))
            self.tree.see(str(target_sel))
            self._populate_form(self._items_by_id[int(target_sel)])
        return items

    def _on_select_row(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        try:
            iid = int(sel[0])
        except ValueError:
            return
        rec = self._items_by_id.get(iid)
        if rec:
            self._populate_form(rec)

    def _populate_form(self, rec: dict) -> None:
        self._selected_id = int(rec["id"])
        self.type_var.set(str(rec.get("request_type") or "Enhancement Request"))
        self.prio_var.set(str(rec.get("priority") or "Medium"))
        self.status_var.set(str(rec.get("status") or "Open"))
        area = str(rec.get("app_area") or "Project Explorer")
        if area not in bk.ENHANCEMENT_AREA_ELEMENTS:
            area = "Other"
        self.area_var.set(area)
        self._sync_ui_elements_for_area(keep_value=str(rec.get("ui_element") or "General / Other"))
        self.title_var.set(str(rec.get("title") or ""))
        self.desc_txt.delete("1.0", "end")
        if rec.get("description"):
            self.desc_txt.insert("1.0", str(rec["description"]))
        self.notes_var.set(str(rec.get("notes") or ""))
        c_at = str(rec.get("created_at") or "").replace("T", " ")[:16] or "—"
        cl_at = str(rec.get("closed_at") or "").replace("T", " ")[:16] or "—"
        self.dates_var.set(f"Created: {c_at} | Closed: {cl_at}")
        self.close_reopen_btn.configure(text=("Reopen" if rec.get("status") == "Closed" else "Mark Closed"))

    def new_item(self) -> None:
        self._selected_id = None
        for iid in self.tree.selection():
            self.tree.selection_remove(iid)
        self.type_var.set("Error Report")
        self.prio_var.set("Medium")
        self.status_var.set("Open")
        self.title_var.set("")
        self.desc_txt.delete("1.0", "end")
        self.notes_var.set("")
        self.dates_var.set("Created: (auto) | Closed: —")
        self.close_reopen_btn.configure(text="Mark Closed")
        self.feedback_lbl.configure(fg="#1f2937")
        self.feedback_var.set(f"New item ready — will attach to {self.parent_badge_var.get().replace('Attached to: ', '')}.")
        try:
            self.title_ent.focus_set()
        except tk.TclError:
            pass

    def save_item(self) -> dict | None:
        title = self.title_var.get().strip()
        if not title:
            self.feedback_lbl.configure(fg="#c62828")
            self.feedback_var.set("Summary / Title is required before saving.")
            if not getattr(self.app, "_start_hidden", False):
                messagebox.showwarning("Summary Required", "Please enter a Summary / Title before saving.", parent=self.app)
            try:
                self.title_ent.focus_set()
            except tk.TclError:
                pass
            return None

        ctx = self._parent_ctx
        sk = ctx.get("scope_kind") or "project"
        eff_pid = ctx.get("project_id")
        eff_wid = ctx.get("workspace_id") if sk in ("workspace", "service", "folder", "task") else None
        eff_tid = ctx.get("task_id") if sk == "task" else None
        pdir = ctx.get("project_folder") or (
            str(self.app.topic_dir_var.get() or "").strip() if hasattr(self.app, "topic_dir_var") else ""
        )

        saved = bk.upsert_enhancement(
            item_id=self._selected_id,
            request_type=self.type_var.get(),
            title=title,
            description=self.desc_txt.get("1.0", "end").strip(),
            app_area=self.area_var.get(),
            ui_element=self.elem_var.get(),
            priority=self.prio_var.get(),
            status=self.status_var.get(),
            project_id=eff_pid,
            workspace_id=eff_wid,
            task_id=eff_tid,
            project_name=ctx.get("project_name", ""),
            workspace_name=ctx.get("workspace_name", "") if eff_wid is not None else "",
            task_title=ctx.get("task_title", "") if eff_tid is not None else "",
            project_folder=pdir,
            notes=self.notes_var.get().strip(),
            db_path=self._db_path(),
        )
        self._selected_id = int(saved["id"])
        self.refresh_list(select_id=self._selected_id)
        msg = f"Saved #{saved['id']} ({saved['request_type']} | {saved['priority']} | {saved['status']})."
        self.feedback_lbl.configure(fg="#1e7a46")
        self.feedback_var.set(msg)
        if hasattr(self.app, "help_var"):
            self.app.help_var.set(msg)
        return saved

    def toggle_selected_closed(self) -> dict | None:
        if self._selected_id is None:
            self.feedback_lbl.configure(fg="#b45309")
            self.feedback_var.set("Select an item in the list first to Mark Closed or Reopen.")
            return None
        cur = bk.get_enhancement(self._selected_id, db_path=self._db_path())
        if not cur:
            return None
        if cur.get("status") == "Closed":
            upd = bk.reopen_enhancement(self._selected_id, db_path=self._db_path())
            msg = f"Reopened #{upd['id']} (Date Closed cleared)."
        else:
            upd = bk.close_enhancement(
                self._selected_id, notes=self.notes_var.get().strip(), db_path=self._db_path(),
            )
            msg = f"Marked #{upd['id']} Closed (Date Closed: {upd.get('closed_at', '')})."
        self.refresh_list(select_id=self._selected_id)
        self.feedback_lbl.configure(fg="#1e7a46")
        self.feedback_var.set(msg)
        if hasattr(self.app, "help_var"):
            self.app.help_var.set(msg)
        return upd

    def delete_selected(self) -> bool:
        if self._selected_id is None:
            self.feedback_lbl.configure(fg="#b45309")
            self.feedback_var.set("Select an item in the list first to delete.")
            return False
        iid = int(self._selected_id)
        if not getattr(self.app, "_start_hidden", False):
            if not messagebox.askyesno("Delete Item", f"Delete item #{iid} permanently?", parent=self.app):
                return False
        ok = bk.delete_enhancement(iid, db_path=self._db_path())
        if ok:
            self.new_item()
            self.refresh_list()
            self.feedback_lbl.configure(fg="#1e7a46")
            self.feedback_var.set(f"Deleted item #{iid}.")
        return ok

    def export_for_cline(self, output_dir: str | Path | None = None) -> dict:
        """Export outstanding items to Markdown + JSON for Cline ingestion & regression-pack updates."""
        if output_dir is None:
            pdir = self._parent_ctx.get("project_folder") or (
                str(self.app.topic_dir_var.get() or "").strip() if hasattr(self.app, "topic_dir_var") else ""
            )
            base = Path(pdir) if (pdir and Path(pdir).is_dir()) else Path(bk.IDE_ROOT)
            out_dir = base / "Tasks"
        else:
            out_dir = Path(output_dir)
        res = bk.export_enhancements_for_cline(out_dir, db_path=self._db_path())
        self._last_export = res
        try:
            self.clipboard_clear()
            self.clipboard_append(res["clipboard_prompt"])
        except Exception:
            pass
        msg = f"Exported {res['count']} outstanding item(s) -> {Path(res['md_path']).name} (Cline prompt copied to clipboard)."
        self.feedback_lbl.configure(fg="#1e7a46")
        self.feedback_var.set(msg)
        if hasattr(self.app, "help_var"):
            self.app.help_var.set(msg)
        if not getattr(self.app, "_start_hidden", False):
            messagebox.showinfo(
                "Exported for Cline",
                f"Exported {res['count']} outstanding item(s) to:\n{res['md_path']}\n\n"
                "A ready-to-paste Cline prompt (with mandatory Regression Pack update instructions) has been copied to your clipboard.",
                parent=self.app,
            )
        return res


EnhancementsTab = InlineEnhancementsPanel
