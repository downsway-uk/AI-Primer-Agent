"""Inline Guided Playbooks Form & Zero-Floating Utility Panels (Console & Projects, Tasks & Testing).

All forms mount strictly inside their parent panel (never floating tk.Toplevel dialogs):
  - InlinePlaybookPanel: User-friendly guided forms with Captions, Placeholders, Dropdowns,
    @short_name Target/Service/Folder bindings, live Active Skills readout, and Compiled LLM Brief preview.
  - InlineNewProjectPanel / InlineOpenProjectPanel / InlineHistoryPanel / InlineMIPanel / InlineQuickLlmPanel
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, scrolledtext, ttk
from typing import Any, Callable

import hub_backend as bk

UI_BG = "#f2f2f2"
UI_CARD_BG = "#ffffff"
UI_HDR_BG = "#e6e6e6"
PLACEHOLDER_FG = "#777777"


class PlaceholderEntry(ttk.Entry):
    """Single-line Entry with clear grey placeholder hint that never submits as user data."""

    def __init__(self, master: tk.Misc, placeholder: str = "", default: str = "", **kw):
        self._var = tk.StringVar()
        super().__init__(master, textvariable=self._var, **kw)
        self._placeholder = placeholder or ""
        self._has_placeholder = False
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        if default:
            self.set_value(default)
        else:
            self._show_placeholder()

    def _show_placeholder(self) -> None:
        if self._placeholder and not self._var.get():
            self._has_placeholder = True
            self._var.set(self._placeholder)
            try:
                self.configure(foreground=PLACEHOLDER_FG)
            except tk.TclError:
                pass

    def _on_focus_in(self, _e=None) -> None:
        if self._has_placeholder:
            self._has_placeholder = False
            self._var.set("")
            try:
                self.configure(foreground="#000000")
            except tk.TclError:
                pass

    def _on_focus_out(self, _e=None) -> None:
        if not self._var.get().strip():
            self._var.set("")
            self._show_placeholder()

    def get_value(self) -> str:
        return "" if self._has_placeholder else self._var.get().strip()

    def set_value(self, text: str) -> None:
        self._has_placeholder = False
        try:
            self.configure(foreground="#000000")
        except tk.TclError:
            pass
        self._var.set(text or "")
        if not (text or "").strip():
            self._show_placeholder()


class PlaceholderText(tk.Text):
    """Multi-line Text widget with grey placeholder hint that never submits as user data."""

    def __init__(self, master: tk.Misc, placeholder: str = "", default: str = "", height: int = 3, **kw):
        super().__init__(
            master, height=height, wrap="word", font=("Segoe UI", 9),
            bg=UI_CARD_BG, fg="#000000", insertbackground="#000000", bd=1, relief="sunken", **kw,
        )
        self._placeholder = placeholder or ""
        self._has_placeholder = False
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        if default:
            self.set_value(default)
        else:
            self._show_placeholder()

    def _show_placeholder(self) -> None:
        if self._placeholder and not self.get("1.0", "end-1c").strip():
            self._has_placeholder = True
            self.delete("1.0", "end")
            self.insert("1.0", self._placeholder)
            self.configure(fg=PLACEHOLDER_FG)

    def _on_focus_in(self, _e=None) -> None:
        if self._has_placeholder:
            self._has_placeholder = False
            self.delete("1.0", "end")
            self.configure(fg="#000000")

    def _on_focus_out(self, _e=None) -> None:
        if not self.get("1.0", "end-1c").strip():
            self.delete("1.0", "end")
            self._show_placeholder()

    def get_value(self) -> str:
        return "" if self._has_placeholder else self.get("1.0", "end-1c").strip()

    def set_value(self, text: str) -> None:
        self._has_placeholder = False
        self.configure(fg="#000000")
        self.delete("1.0", "end")
        if text:
            self.insert("1.0", text)
        else:
            self._show_placeholder()


class InlinePlaybookPanel(ttk.Frame):
    """Inline guided Playbook form mounted inside Console or Projects, Tasks & Testing."""

    def __init__(
        self,
        parent: tk.Misc,
        app,
        *,
        entity_type: str = "task",
        platform: str = "IT Services",
        on_submit: Callable[[dict[str, Any], bool], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ):
        super().__init__(parent, padding=6)
        self.app = app
        self._on_submit = on_submit
        self._on_cancel = on_cancel
        self._all_targets: list[dict[str, Any]] = []
        self._target_map: dict[str, dict[str, Any]] = {}
        self._selected_targets: list[dict[str, Any]] = []
        self._pb_map: dict[str, str] = {}
        self._field_widgets: dict[str, tuple[dict[str, Any], tk.Widget]] = {}

        self.entity_var = tk.StringVar(value=bk.ENTITY_LABELS.get(entity_type, "Task"))
        self._entity_rev = {v: k for k, v in bk.ENTITY_LABELS.items()}
        self.platform_var = tk.StringVar(value=platform if platform in bk.PLATFORMS else "IT Services")
        self.extra_platform_vars: dict[str, tk.BooleanVar] = {pf: tk.BooleanVar(value=False) for pf in bk.PLATFORMS}
        self._extra_platform_chks: dict[str, ttk.Checkbutton] = {}
        self.playbook_var = tk.StringVar()
        self.target_pick_var = tk.StringVar()
        self.skills_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="")

        self._build_ui()
        self.configure_context(entity_type=entity_type, platform=platform)

    def _build_ui(self) -> None:
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 4))
        tk.Label(
            hdr, text="Task Template Builder (Scoped to Active Project Type & Workspace)",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=3,
        ).pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Cancel / Back", command=self._cancel).pack(side="right", padx=4, pady=2)

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="Item:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.entity_cb = ttk.Combobox(top, textvariable=self.entity_var, values=list(bk.ENTITY_LABELS.values()), state="readonly", width=13)
        self.entity_cb.pack(side="left", padx=(4, 10))
        self.entity_cb.bind("<<ComboboxSelected>>", lambda _e: self._refresh_playbooks())

        ttk.Label(top, text="Project Type:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.platform_cb = ttk.Combobox(top, textvariable=self.platform_var, values=list(bk.PLATFORMS), state="readonly", width=20)
        self.platform_cb.pack(side="left", padx=(4, 10))
        self.platform_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_platform_or_service_change())

        ttk.Label(top, text="Task Template:", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.playbook_cb = ttk.Combobox(top, textvariable=self.playbook_var, state="readonly", width=36)
        self.playbook_cb.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.playbook_cb.bind("<<ComboboxSelected>>", lambda _e: self._rebuild_fields())

        # Additional Project Types row: lets users add extra Project Types for this Task & auto-supplement Cline connectors
        r_types = ttk.Frame(self)
        r_types.pack(fill="x", pady=(0, 3))
        ttk.Label(r_types, text="Additional Types:", font=("Segoe UI", 9, "bold"), width=18).pack(side="left", anchor="nw")
        t_box = ttk.Frame(r_types)
        t_box.pack(side="left", fill="x", expand=True)
        for idx, pf in enumerate(bk.PLATFORMS):
            chk = ttk.Checkbutton(
                t_box, text=pf, variable=self.extra_platform_vars[pf],
                command=self._on_platform_or_service_change,
            )
            chk.grid(row=idx // 4, column=idx % 4, sticky="w", padx=(0, 8), pady=1)
            self._extra_platform_chks[pf] = chk

        tk.Label(
            self, textvariable=self.skills_var, bg=UI_BG, fg="#1e7a46",
            font=("Segoe UI", 8, "bold"), anchor="w", justify="left",
        ).pack(fill="x", pady=(0, 3))

        r_title = ttk.Frame(self)
        r_title.pack(fill="x", pady=(0, 4))
        ttk.Label(r_title, text="Title *:", font=("Segoe UI", 9, "bold"), width=18).pack(side="left")
        self.title_entry = PlaceholderEntry(r_title, placeholder="e.g. Audit @wp-prod slow queries & verify HTTPS TLS")
        self.title_entry.pack(side="left", fill="x", expand=True)
        self.title_entry.bind("<KeyRelease>", lambda _e: self._update_preview())

        r_tgt = ttk.Frame(self)
        r_tgt.pack(fill="x", pady=(0, 3))
        ttk.Label(r_tgt, text="Workspaces / Svcs:", font=("Segoe UI", 9, "bold"), width=18).pack(side="left")
        self.target_cb = ttk.Combobox(r_tgt, textvariable=self.target_pick_var, state="readonly", width=44)
        self.target_cb.pack(side="left", fill="x", expand=True)
        ttk.Button(r_tgt, text="Bind", command=self._add_selected_target).pack(side="left", padx=(4, 2))
        ttk.Button(r_tgt, text="Clear", command=self._clear_selected_targets).pack(side="left")

        self.bound_lbl = ttk.Label(self, text="Bound: (none — pick Workspaces, Services or Folders above)", font=("Segoe UI", 8), foreground="#444444")
        self.bound_lbl.pack(fill="x", pady=(0, 4))

        paned = tk.PanedWindow(self, orient="horizontal", sashwidth=6, sashrelief="raised", bg="#cccccc")
        paned.pack(fill="both", expand=True)

        left_box = ttk.LabelFrame(paned, text="Template Input Fields (* Required)", padding=6)
        self._fields_canvas = tk.Canvas(left_box, bg=UI_BG, highlightthickness=0)
        fsb = ttk.Scrollbar(left_box, orient="vertical", command=self._fields_canvas.yview)
        self._fields_inner = ttk.Frame(self._fields_canvas)
        self._fields_win = self._fields_canvas.create_window((0, 0), window=self._fields_inner, anchor="nw")
        self._fields_canvas.configure(yscrollcommand=fsb.set)
        self._fields_canvas.pack(side="left", fill="both", expand=True)
        fsb.pack(side="right", fill="y")
        self._fields_inner.bind("<Configure>", lambda _e: self._fields_canvas.configure(scrollregion=self._fields_canvas.bbox("all")))
        self._fields_canvas.bind("<Configure>", lambda e: self._fields_canvas.itemconfigure(self._fields_win, width=e.width))

        right_box = ttk.LabelFrame(paned, text="Compiled Task Brief Preview", padding=4)
        self.preview_txt = scrolledtext.ScrolledText(
            right_box, wrap="word", font=("Consolas", 9), bg=UI_CARD_BG, fg="#000000", state="disabled",
        )
        self.preview_txt.pack(fill="both", expand=True)

        paned.add(left_box, minsize=340, stretch="always")
        paned.add(right_box, minsize=280, stretch="always")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(4, 0))
        tk.Label(bar, textvariable=self.status_var, bg=UI_BG, fg="#c62828", font=("Segoe UI", 8, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="Cancel", command=self._cancel).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text="Save Task", command=lambda: self._submit(send_to_console=False)).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text="Save & Start in Console", command=lambda: self._submit(send_to_console=True)).pack(side="right")

    def configure_context(
        self,
        *,
        entity_type: str = "task",
        platform: str = "IT Services",
        extra_platforms: list[str] | None = None,
        initial_title: str = "",
        prebound_targets: list[dict[str, Any]] | None = None,
        lock_project_type: bool = False,
    ) -> None:
        self.entity_var.set(bk.ENTITY_LABELS.get(entity_type, "Task"))
        if platform in bk.PLATFORMS:
            self.platform_var.set(platform)
        self.platform_cb.configure(state=("disabled" if (lock_project_type and entity_type != "project") else "readonly"))
        base_pf = self.platform_var.get()
        ext_set = set(extra_platforms or [])
        for pf, var in self.extra_platform_vars.items():
            var.set(pf == base_pf or pf in ext_set)
            chk = self._extra_platform_chks.get(pf)
            if chk is not None:
                chk.configure(state=("disabled" if pf == base_pf else "normal"))
        self.title_entry.set_value(initial_title)
        self.status_var.set("")
        self._refresh_target_options()
        self._selected_targets = list(prebound_targets or [])
        self._update_bound_label()
        self._refresh_playbooks()

    def get_selected_platforms(self) -> list[str]:
        """Return [primary_platform, *additional_checked_platforms] in deterministic order."""
        base_pf = self.platform_var.get().strip() or "IT Services"
        out = [base_pf]
        for pf in bk.PLATFORMS:
            if pf != base_pf and bool(self.extra_platform_vars.get(pf, tk.BooleanVar(value=False)).get()):
                out.append(pf)
        return out

    def _refresh_target_options(self) -> None:
        self._all_targets = bk.list_targets(active_only=True, db_path=self.app._db_path)
        labels, mapping = bk.format_target_lookup_options(self._all_targets)
        self._target_map = mapping
        self.target_cb["values"] = labels
        self.target_pick_var.set(labels[0] if labels else "")

    def _add_selected_target(self) -> None:
        lbl = self.target_pick_var.get()
        t = self._target_map.get(lbl)
        if not t:
            return
        tid = int(t["id"])
        if not any(int(x.get("id", -1)) == tid for x in self._selected_targets):
            self._selected_targets.append(t)
        self._update_bound_label()
        self._on_platform_or_service_change()

    def _clear_selected_targets(self) -> None:
        self._selected_targets = []
        self._update_bound_label()
        self._on_platform_or_service_change()

    def _update_bound_label(self) -> None:
        if not self._selected_targets:
            self.bound_lbl.configure(text="Bound: (none — pick Computers, Services or Folders above)")
            return
        chips = [f"@{t.get('short_name') or t.get('name')} ({t.get('service_app') or t.get('target_type')})" for t in self._selected_targets]
        self.bound_lbl.configure(text="Bound: " + "  |  ".join(chips))

    def _on_platform_or_service_change(self) -> None:
        base_pf = self.platform_var.get().strip() or "IT Services"
        for pf, chk in self._extra_platform_chks.items():
            if pf == base_pf:
                self.extra_platform_vars[pf].set(True)
                chk.configure(state="disabled")
            else:
                chk.configure(state="normal")
        self._refresh_playbooks()

    def _refresh_playbooks(self) -> None:
        et = self._entity_rev.get(self.entity_var.get(), "task")
        plats = self.get_selected_platforms()
        seen_ids: set[str] = set()
        merged_pbs: list[dict[str, Any]] = []
        for pf in plats:
            for p in bk.list_playbooks(pf, et, self._selected_targets):
                if p["id"] not in seen_ids:
                    seen_ids.add(p["id"])
                    merged_pbs.append(p)
        self._pb_map = {p["title"]: p["id"] for p in merged_pbs}
        titles = list(self._pb_map.keys())
        self.playbook_cb["values"] = titles
        if self.playbook_var.get() not in self._pb_map:
            self.playbook_var.set(titles[0] if titles else "")
        self._rebuild_fields()

    def _rebuild_fields(self) -> None:
        prev_vals = self.collect_values()
        for child in list(self._fields_inner.winfo_children()):
            child.destroy()
        self._field_widgets.clear()

        pb_id = self._pb_map.get(self.playbook_var.get(), "")
        fields = bk.get_playbook_fields(pb_id, self._selected_targets) if pb_id else []
        last_grp = ""
        row = 0
        for f in fields:
            grp = str(f.get("group") or "")
            if grp and grp != last_grp:
                ttk.Label(self._fields_inner, text=f"— {grp} —", font=("Segoe UI", 8, "bold"), foreground="#333333").grid(
                    row=row, column=0, columnspan=2, sticky="w", pady=(6, 2),
                )
                last_grp = grp
                row += 1
            cap = f["caption"] + (" *" if f.get("required") else "") + ":"
            ttk.Label(self._fields_inner, text=cap, font=("Segoe UI", 9, "bold"), anchor="nw").grid(
                row=row, column=0, sticky="nw", pady=3, padx=(0, 6),
            )
            init_v = prev_vals.get(f["key"], "") or str(f.get("default") or "")
            kind = f.get("kind", "entry")
            if kind == "combo":
                var = tk.StringVar(value=init_v or (f["options"][0] if f.get("options") else ""))
                w = ttk.Combobox(self._fields_inner, textvariable=var, values=f.get("options") or [], width=36)
                w._str_var = var
                w.bind("<<ComboboxSelected>>", lambda _e: self._update_preview())
                w.bind("<KeyRelease>", lambda _e: self._update_preview())
            elif kind == "text":
                w = PlaceholderText(self._fields_inner, placeholder=f.get("placeholder", ""), default=init_v, height=3)
                w.bind("<KeyRelease>", lambda _e: self._update_preview())
            else:
                w = PlaceholderEntry(self._fields_inner, placeholder=f.get("placeholder", ""), default=init_v)
                w.bind("<KeyRelease>", lambda _e: self._update_preview())
            w.grid(row=row, column=1, sticky="ew", pady=3)
            self._field_widgets[f["key"]] = (f, w)
            row += 1
        self._fields_inner.columnconfigure(1, weight=1)
        self._update_preview()

    def collect_values(self) -> dict[str, str]:
        vals: dict[str, str] = {}
        for k, (meta, w) in self._field_widgets.items():
            if isinstance(w, (PlaceholderEntry, PlaceholderText)):
                vals[k] = w.get_value()
            elif hasattr(w, "_str_var"):
                vals[k] = w._str_var.get().strip()
        return vals

    def compile_current(self) -> dict[str, Any]:
        et = self._entity_rev.get(self.entity_var.get(), "task")
        plats = self.get_selected_platforms()
        pf = plats[0]
        extras = plats[1:]
        pb_id = self._pb_map.get(self.playbook_var.get(), "") or next(iter(bk.PLAYBOOKS))
        pb = bk.PLAYBOOKS.get(pb_id, {})
        skills = bk.resolve_skills_for_context(pf, self._selected_targets, activity=pb.get("activity", ""), extra_platforms=extras)
        sk_names = [s["name"] for s in skills]
        mcps = bk.resolve_mcps_for_platforms(plats)
        extra_note = f" (+ {', '.join(extras)})" if extras else ""
        self.skills_var.set(
            f"Auto-Supplemented Cline Connectors{extra_note} — "
            f"Skills ({len(sk_names)}): {', '.join('/' + n for n in sk_names[:7])}"
            + (f" (+{len(sk_names) - 7})" if len(sk_names) > 7 else "")
            + f"  |  MCPs: {', '.join(mcps)}"
        )
        res = bk.compile_llm_optimal_brief(
            entity_type=et,
            title=self.title_entry.get_value(),
            platform=pf,
            playbook_id=pb_id,
            values=self.collect_values(),
            selected_targets=self._selected_targets,
            all_targets=self._all_targets,
            active_skills=skills,
        )
        res["platforms"] = plats
        res["extra_platforms"] = extras
        res["mcps"] = mcps
        return res

    def _update_preview(self) -> None:
        try:
            compiled = self.compile_current()
            self.preview_txt.configure(state="normal")
            self.preview_txt.delete("1.0", "end")
            self.preview_txt.insert("1.0", compiled["brief_markdown"])
            self.preview_txt.configure(state="disabled")
        except Exception:
            pass

    def _submit(self, *, send_to_console: bool) -> None:
        title = self.title_entry.get_value()
        if not title:
            self.status_var.set("Please enter a Title before saving.")
            return
        pb_id = self._pb_map.get(self.playbook_var.get(), "")
        vals = self.collect_values()
        errs = bk.validate_playbook_values(pb_id, vals, self._selected_targets)
        if errs:
            self.status_var.set("Missing required field(s): " + " ".join(errs))
            return
        self.status_var.set("")
        compiled = self.compile_current()
        if self._on_submit:
            self._on_submit(compiled, send_to_console)

    def _cancel(self) -> None:
        if self._on_cancel:
            self._on_cancel()
