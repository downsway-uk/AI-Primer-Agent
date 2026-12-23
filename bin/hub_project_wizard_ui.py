"""User-Friendly 3-Step Inline Project & Target Wizard (Zero Floating Toplevel Dialogs).

Replaces separate technical Project + Target creation flows for everyday users:
  Step 1 — Project Basics (Name, Platform, Folder, Description, Auto-Skills Preview)
  Step 2 — Where Does It Run? (This Computer localhost vs Remote vs Existing Target + Platform-Adaptive Fields)
  Step 3 — Source Folders & Review (Optional additional folders + Summary -> Create / Save)
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any, Callable

import hub_backend as bk

UI_BG = "#f2f2f2"
UI_CARD_BG = "#ffffff"
UI_HDR_BG = "#e6e6e6"


class InlineProjectTargetWizard(ttk.Frame):
    """3-step inline guided wizard for creating or editing a Project together with its Target & Folders."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        initial_dir: str,
        initial_platform: str = "WordPress & Websites",
        initial_name: str = "",
        initial_desc: str = "",
        web_server: str = "",
        database: str = "",
        parent_projects: list[dict] | None = None,
        initial_parent_id: int | None = None,
        existing_targets: list[dict] | None = None,
        edit_mode: bool = False,
        on_confirm: Callable[[dict[str, Any]], None],
        on_cancel: Callable[[], None],
    ):
        super().__init__(parent, padding=8)
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel
        self._edit_mode = bool(edit_mode)
        self._step = 0
        self._extra_folders: list[str] = []

        self._parent_map: dict[str, int | None] = {"(None — Top-Level Project)": None}
        init_par = "(None — Top-Level Project)"
        for pp in (parent_projects or []):
            lbl = f"{pp.get('title', 'Project')} [#{pp.get('id')}]"
            self._parent_map[lbl] = int(pp["id"])
            if initial_parent_id is not None and int(pp["id"]) == int(initial_parent_id):
                init_par = lbl

        self._existing_targets = [t for t in (existing_targets or []) if t.get("target_type") == "computer"]
        self._existing_map: dict[str, dict[str, Any]] = {}
        for t in self._existing_targets:
            lbl = f"@{t.get('short_name') or t.get('name')} — {t.get('name')} ({t.get('host') or '127.0.0.1'})"
            self._existing_map[lbl] = t

        # Header
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 6))
        self._hdr_lbl = tk.Label(
            hdr, text="Project & Workspace Setup Wizard", bg=UI_HDR_BG, fg="#000000",
            font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=4,
        )
        self._hdr_lbl.pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Back / Close", command=on_cancel).pack(side="right", padx=4, pady=2)

        # Step indicator bar
        self._step_lbl = tk.Label(
            self, text="", bg=UI_BG, fg="#1d4ed8", font=("Segoe UI", 9, "bold"), anchor="w",
        )
        self._step_lbl.pack(fill="x", pady=(0, 4))

        # Shared state variables
        self.name_var = tk.StringVar(value=initial_name or (Path(initial_dir).name if initial_dir else ""))
        self.dir_var = tk.StringVar(value=initial_dir)
        self.platform_var = tk.StringVar(value=initial_platform if initial_platform in bk.PLATFORMS else "WordPress & Websites")
        self.parent_var = tk.StringVar(value=init_par)
        self.desc_var = tk.StringVar(value=initial_desc)
        self.skills_var = tk.StringVar()

        # Step 2 Target vars
        self.target_mode_var = tk.StringVar(value="local")  # local | remote | existing
        self.existing_target_var = tk.StringVar(value=next(iter(self._existing_map), ""))
        self.host_var = tk.StringVar(value="127.0.0.1")
        self.os_var = tk.StringVar(value=bk.detect_host_os_label())
        self.proto_var = tk.StringVar(value="ssh-dpapi")
        self.port_var = tk.StringVar(value="443")
        self.url_var = tk.StringVar(value="http://localhost/")
        self.web_srv_var = tk.StringVar(value=web_server or bk.WEB_SERVERS[0])
        self.db_var = tk.StringVar(value=database or bk.DATABASES[0])
        self.xdebug_port_var = tk.StringVar(value="9003")
        self.inc_targets_var = tk.BooleanVar(value=True)
        self.err_var = tk.StringVar()

        # Container for current step page
        self._pages_host = ttk.Frame(self, padding=4)
        self._pages_host.pack(fill="both", expand=True)
        self._pages: list[ttk.Frame] = [self._build_step1(), self._build_step2(), self._build_step3()]

        # Validation + Footer buttons
        tk.Label(self, textvariable=self.err_var, fg="#c62828", bg=UI_BG, font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", pady=(4, 2))
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(4, 0))
        self.back_btn = ttk.Button(bar, text="< Back", command=self._prev_step)
        self.back_btn.pack(side="left")
        ttk.Button(bar, text="Cancel", command=on_cancel).pack(side="right")
        self.next_btn = ttk.Button(bar, text="Next >", command=self._next_step)
        self.next_btn.pack(side="right", padx=(0, 6))

        self.name_var.trace_add("write", lambda *_: self._sync_folder_from_name())
        self._sync_platform()
        self._show_step(0)

    def _build_step1(self) -> ttk.Frame:
        f = ttk.Frame(self._pages_host)
        ttk.Label(f, text="Project Name *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.name_var, width=48).grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(f, text="Project Type *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        cb = ttk.Combobox(f, textvariable=self.platform_var, values=list(bk.PLATFORMS), state="readonly", width=32)
        cb.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=4)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_platform())
        ttk.Label(f, text="Project Folder *:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4)
        drow = ttk.Frame(f)
        drow.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Entry(drow, textvariable=self.dir_var, width=42).pack(side="left", fill="x", expand=True)
        ttk.Button(drow, text="Browse...", command=self._browse_project_dir).pack(side="left", padx=(6, 0))
        ttk.Label(f, text="Parent Project:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(f, textvariable=self.parent_var, values=list(self._parent_map), state="readonly", width=40).grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(f, text="Description:", font=("Segoe UI", 9, "bold")).grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.desc_var, width=48).grid(row=4, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Label(
            f, text="Matching Workspace Services, templates, and Agent Skills are attached automatically for this Project Type.",
            foreground="#444444", font=("Segoe UI", 8),
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        f.columnconfigure(1, weight=1)
        return f

    def _build_step2(self) -> ttk.Frame:
        f = ttk.Frame(self._pages_host)
        mrow = ttk.Frame(f)
        mrow.pack(fill="x", pady=(0, 6))
        ttk.Label(mrow, text="Where does this project run?", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="This Computer (localhost)", variable=self.target_mode_var, value="local", command=self._sync_target_mode).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Remote Computer / Server", variable=self.target_mode_var, value="remote", command=self._sync_target_mode).pack(side="left", padx=(0, 10))
        if self._existing_map:
            ttk.Radiobutton(mrow, text="Existing Workspace", variable=self.target_mode_var, value="existing", command=self._sync_target_mode).pack(side="left")

        self._exist_row = ttk.Frame(f)
        ttk.Label(self._exist_row, text="Select Workspace:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._exist_row, textvariable=self.existing_target_var, values=list(self._existing_map), state="readonly", width=48).pack(side="left", padx=(8, 0))

        self._host_box = ttk.LabelFrame(f, text="Host / Connection Details", padding=6)
        self._host_box.pack(fill="x", pady=(0, 6))
        ttk.Label(self._host_box, text="Host / IP:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        self._host_ent = ttk.Entry(self._host_box, textvariable=self.host_var, width=28)
        self._host_ent.grid(row=0, column=1, sticky="ew", padx=(6, 12), pady=3)
        ttk.Label(self._host_box, text="OS:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", pady=3)
        ttk.Combobox(self._host_box, textvariable=self.os_var, values=("Windows 11", "Windows 10", "Windows Server", "Linux", "macOS"), width=16).grid(row=0, column=3, sticky="w", padx=(6, 0), pady=3)
        ttk.Label(self._host_box, text="Protocol:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=3)
        ttk.Combobox(self._host_box, textvariable=self.proto_var, values=("local", "ssh-dpapi", "winrm", "rdp", "https", "http"), state="readonly", width=16).grid(row=1, column=1, sticky="w", padx=(6, 12), pady=3)
        ttk.Label(self._host_box, text="Port:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=3)
        ttk.Entry(self._host_box, textvariable=self.port_var, width=10).grid(row=1, column=3, sticky="w", padx=(6, 0), pady=3)
        self._host_box.columnconfigure(1, weight=1)

        self._plat_box = ttk.LabelFrame(f, text="Platform-Specific Settings", padding=6)
        self._plat_box.pack(fill="x", pady=(0, 6))
        ttk.Label(self._plat_box, text="Site / App URL:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(self._plat_box, textvariable=self.url_var, width=44).grid(row=0, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=3)
        self._wp_lbl1 = ttk.Label(self._plat_box, text="Web Server:", font=("Segoe UI", 9, "bold"))
        self._wp_cb1 = ttk.Combobox(self._plat_box, textvariable=self.web_srv_var, values=bk.WEB_SERVERS, state="readonly", width=22)
        self._wp_lbl2 = ttk.Label(self._plat_box, text="Database:", font=("Segoe UI", 9, "bold"))
        self._wp_cb2 = ttk.Combobox(self._plat_box, textvariable=self.db_var, values=bk.DATABASES, state="readonly", width=22)
        self._plat_box.columnconfigure(1, weight=1)
        return f

    def _build_step3(self) -> ttk.Frame:
        f = ttk.Frame(self._pages_host)
        fbox = ttk.LabelFrame(f, text="Additional Source / Working Folders (Optional)", padding=6)
        fbox.pack(fill="x", pady=(0, 6))
        self.fld_list = tk.Listbox(fbox, height=4, bg=UI_CARD_BG, fg="#000000")
        self.fld_list.pack(side="left", fill="x", expand=True)
        fb = ttk.Frame(fbox)
        fb.pack(side="left", fill="y", padx=(6, 0))
        ttk.Button(fb, text="+ Add Folder...", command=self._add_extra_folder).pack(fill="x", pady=(0, 4))
        ttk.Button(fb, text="Remove", command=self._remove_extra_folder).pack(fill="x")
        sbox = ttk.LabelFrame(f, text="Review Summary", padding=6)
        sbox.pack(fill="both", expand=True)
        self.summary_var = tk.StringVar()
        ttk.Label(sbox, textvariable=self.summary_var, justify="left", font=("Consolas", 9)).pack(anchor="w", fill="x")
        return f

    def _sync_folder_from_name(self) -> None:
        if self._edit_mode:
            return
        nm = self.name_var.get().strip()
        if not nm:
            return
        cur = self.dir_var.get().strip()
        if not cur or cur.startswith(str(bk.PROJECTS_ROOT)):
            safe = "".join(c for c in nm if c not in r'\/:*?"<>|').strip()
            if safe:
                self.dir_var.set(str(bk.PROJECTS_ROOT / safe))

    def _browse_project_dir(self) -> None:
        bk.PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Select Project Folder", initialdir=self.dir_var.get() or str(bk.PROJECTS_ROOT))
        if d:
            self.dir_var.set(d)
            if not self.name_var.get().strip():
                self.name_var.set(Path(d).name)

    def _add_extra_folder(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Add Additional Source / Working Folder")
        if d and d not in self._extra_folders:
            self._extra_folders.append(d)
            self.fld_list.insert("end", d)
            self._update_summary()

    def _remove_extra_folder(self) -> None:
        sel = self.fld_list.curselection()
        if sel:
            idx = int(sel[0])
            self.fld_list.delete(idx)
            del self._extra_folders[idx]
            self._update_summary()

    def _sync_platform(self) -> None:
        pf = self.platform_var.get()
        sks = bk.resolve_skills_for_context(pf)
        self.skills_var.set(", ".join(f"/{s['name']}" for s in sks) or "(default)")
        is_web = pf in ("WordPress & Websites", "PHP")
        for w in (self._wp_lbl1, self._wp_cb1, self._wp_lbl2, self._wp_cb2):
            w.grid_forget()
        if is_web:
            self._wp_lbl1.grid(row=1, column=0, sticky="w", pady=3)
            self._wp_cb1.grid(row=1, column=1, sticky="w", padx=(6, 12), pady=3)
            self._wp_lbl2.grid(row=1, column=2, sticky="w", pady=3)
            self._wp_cb2.grid(row=1, column=3, sticky="w", padx=(6, 0), pady=3)
            self._plat_box.pack(fill="x", pady=(0, 6))
        elif pf == "IT Services":
            self._plat_box.pack_forget()
        else:
            self._plat_box.pack(fill="x", pady=(0, 6))
        self._sync_target_mode()

    def _sync_target_mode(self) -> None:
        mode = self.target_mode_var.get()
        self._exist_row.pack_forget()
        if mode == "existing":
            self._exist_row.pack(fill="x", pady=(0, 6), before=self._host_box)
            self._host_box.pack_forget()
        else:
            if not self._host_box.winfo_manager():
                self._host_box.pack(fill="x", pady=(0, 6), before=self._plat_box if self._plat_box.winfo_manager() else None)
            if mode == "local":
                self.host_var.set("127.0.0.1")
                self.proto_var.set("local")
                self.os_var.set(bk.detect_host_os_label())
                self.port_var.set("80" if self.platform_var.get() in ("WordPress & Websites", "PHP") else "0")
            else:
                if self.host_var.get() == "127.0.0.1":
                    self.host_var.set("")
                if self.proto_var.get() == "local":
                    self.proto_var.set("ssh-dpapi" if self.os_var.get() in ("Linux", "macOS") else "winrm")
                if self.port_var.get() in ("0", ""):
                    self.port_var.set("22" if self.proto_var.get() == "ssh-dpapi" else "443")

    def _show_step(self, idx: int) -> None:
        self._step = max(0, min(2, idx))
        for p in self._pages:
            p.pack_forget()
        self._pages[self._step].pack(fill="both", expand=True)
        titles = [
            "Step 1 of 3 — Project Basics & Type",
            "Step 2 of 3 — Workspace Computer & Services",
            "Step 3 of 3 — Workspace Folders & Review",
        ]
        self._step_lbl.configure(text=titles[self._step])
        self.back_btn.configure(state=("disabled" if self._step == 0 else "normal"))
        self.next_btn.configure(text=("Create Project" if not self._edit_mode else "Save Project") if self._step == 2 else "Next >")
        if self._step == 2:
            self._update_summary()

    def _prev_step(self) -> None:
        self.err_var.set("")
        self._show_step(self._step - 1)

    def _next_step(self) -> None:
        self.err_var.set("")
        if self._step == 0:
            if not self.name_var.get().strip() or not self.dir_var.get().strip():
                self.err_var.set("Project Name and Project Folder are required.")
                return
            self._show_step(1)
        elif self._step == 1:
            if self.target_mode_var.get() == "remote" and not self.host_var.get().strip():
                self.err_var.set("Enter the Remote Host or IP address (or switch to 'This Computer').")
                return
            self._show_step(2)
        else:
            self._confirm()

    def _update_summary(self) -> None:
        mode = self.target_mode_var.get()
        tgt = self.existing_target_var.get() if mode == "existing" else f"{self.host_var.get()} ({self.os_var.get()}, {self.proto_var.get()}:{self.port_var.get()})"
        lines = [
            f"Project   : {self.name_var.get().strip()}  [{self.platform_var.get()}]",
            f"Folder    : {self.dir_var.get().strip()}",
            f"Workspace : {tgt}",
        ]
        if self.platform_var.get() in ("WordPress & Websites", "PHP") and self.url_var.get().strip():
            lines.append(f"URL/Stack : {self.url_var.get().strip()} ({self.web_srv_var.get()} / {self.db_var.get()})")
        if self._extra_folders:
            lines.append(f"Folders   : {len(self._extra_folders)} additional folder(s)")
        self.summary_var.set("\n".join(lines))

    def _confirm(self) -> None:
        mode = self.target_mode_var.get()
        ex_t = self._existing_map.get(self.existing_target_var.get()) if mode == "existing" else None
        try:
            port_i = int((self.port_var.get() or "0").strip())
        except ValueError:
            port_i = 0
        pf = self.platform_var.get()
        target_spec = {
            "mode": mode,
            "existing_target_id": int(ex_t["id"]) if ex_t else None,
            "host": self.host_var.get().strip() or "127.0.0.1",
            "os_type": self.os_var.get().strip() or bk.detect_host_os_label(),
            "protocol": self.proto_var.get().strip() or "local",
            "port": port_i,
            "url": self.url_var.get().strip() if pf in ("WordPress & Websites", "PHP") else "",
            "service_app": ("WordPress" if pf == "WordPress & Websites" else ("PHP / Xdebug" if pf == "PHP" else "")),
        }
        self._on_confirm({
            "project_dir": self.dir_var.get().strip(),
            "name": self.name_var.get().strip(),
            "platform": pf,
            "description": self.desc_var.get().strip(),
            "parent_project_id": self._parent_map.get(self.parent_var.get()),
            "web_server": self.web_srv_var.get() if pf == "WordPress & Websites" else "",
            "database": self.db_var.get() if pf == "WordPress & Websites" else "",
            "include_targets": bool(self.inc_targets_var.get()),
            "target_spec": target_spec,
            "extra_folders": list(self._extra_folders),
        })


class InlineOpenCreateProjectForm(ttk.Frame):
    """Concise single-page inline Project + Workspace creation form triggered by Open Project
    when the selected folder does not yet contain valid Cline project files (Project.md, .clinerules, .clineignore)."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        initial_dir: str,
        missing_files: list[str] | None = None,
        initial_platform: str = "IT Services",
        web_server: str = "",
        database: str = "",
        existing_targets: list[dict] | None = None,
        on_confirm: Callable[[dict[str, Any]], None],
        on_cancel: Callable[[], None],
    ):
        super().__init__(parent, padding=6)
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel
        self._existing_targets = [t for t in (existing_targets or []) if t.get("target_type") == "computer"]
        self._existing_map: dict[str, dict[str, Any]] = {
            f"@{t.get('short_name') or t.get('name')} — {t.get('name')} ({t.get('host') or '127.0.0.1'})": t
            for t in self._existing_targets
        }

        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 4))
        miss_txt = f"  (Missing: {', '.join(missing_files)})" if missing_files else ""
        tk.Label(
            hdr,
            text=f"Initialize New Project & Workspace{miss_txt}",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=4,
        ).pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Cancel", command=on_cancel).pack(side="right", padx=4, pady=2)

        cv = tk.Canvas(self, bg=UI_BG, highlightthickness=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=cv.yview)
        body = ttk.Frame(cv, padding=4)
        wid = cv.create_window((0, 0), window=body, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        body.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(wid, width=e.width))

        init_path = Path(initial_dir) if initial_dir else bk.PROJECTS_ROOT
        self.dir_var = tk.StringVar(value=str(init_path))
        self.name_var = tk.StringVar(value=init_path.name if initial_dir else "")
        self.platform_var = tk.StringVar(value=initial_platform if initial_platform in bk.PLATFORMS else "IT Services")
        self.extra_type_vars: dict[str, tk.BooleanVar] = {pf: tk.BooleanVar(value=False) for pf in bk.PLATFORMS}
        self.target_mode_var = tk.StringVar(value="local")
        self.existing_target_var = tk.StringVar(value=next(iter(self._existing_map), ""))
        self.ws_alias_var = tk.StringVar(value="localhost")
        self.host_var = tk.StringVar(value="127.0.0.1")
        self.os_var = tk.StringVar(value=bk.detect_host_os_label())
        self.proto_var = tk.StringVar(value="local")
        self.port_var = tk.StringVar(value="0")
        self.url_var = tk.StringVar(value="http://localhost/")
        self.web_srv_var = tk.StringVar(value=web_server or bk.WEB_SERVERS[0])
        self.db_var = tk.StringVar(value=database or bk.DATABASES[0])
        self.extra_folders_var = tk.StringVar(value="")
        self.connectors_var = tk.StringVar(value="")
        self.err_var = tk.StringVar(value="")
        self._spurious_vars: dict[str, tk.BooleanVar] = {}
        self._spurious_items: list[dict[str, Any]] = []
        self.move_refs_var = tk.BooleanVar(value=False)
        self.include_remote_var = tk.BooleanVar(value=True)
        self.include_oi_var = tk.BooleanVar(value=False)
        self.include_local_llm_var = tk.BooleanVar(value=False)
        self.create_child_exe_var = tk.BooleanVar(value=False)
        self._last_onboarding: dict[str, Any] = {}

        self._build_sections(body, on_cancel)
        self._refresh_spurious_scan()
        self._sync_ui()

    def _build_sections(self, body: ttk.Frame, on_cancel: Callable[[], None]) -> None:
        self._build_project_section(body)
        self._build_workspace_section(body, on_cancel)

    def _build_project_section(self, body: ttk.Frame) -> None:
        pbox = ttk.LabelFrame(body, text="1. Project Details (* Required)", padding=6)
        pbox.pack(fill="x", pady=(0, 6))
        pbox.columnconfigure(1, weight=1)
        pbox.columnconfigure(3, weight=1)

        ttk.Label(pbox, text="Project Folder *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=2)
        drow = ttk.Frame(pbox)
        drow.grid(row=0, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=2)
        ttk.Entry(drow, textvariable=self.dir_var).pack(side="left", fill="x", expand=True)
        ttk.Button(drow, text="Browse...", command=self._browse_dir, width=9).pack(side="left", padx=(4, 0))

        ttk.Label(pbox, text="Project Name *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(pbox, textvariable=self.name_var).grid(row=1, column=1, sticky="ew", padx=(6, 12), pady=2)
        ttk.Label(pbox, text="Primary Project Type *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=2)
        pcb = ttk.Combobox(pbox, textvariable=self.platform_var, values=list(bk.PLATFORMS), state="readonly", width=22)
        pcb.grid(row=1, column=3, sticky="ew", padx=(6, 0), pady=2)
        pcb.bind("<<ComboboxSelected>>", lambda _e: self._sync_ui())

        ttk.Label(pbox, text="Additional Types:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="nw", pady=2)
        t_wrap = ttk.Frame(pbox)
        t_wrap.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=2)
        self._extra_type_chks: dict[str, ttk.Checkbutton] = {}
        for idx, pf in enumerate(bk.PLATFORMS):
            chk = ttk.Checkbutton(t_wrap, text=pf, variable=self.extra_type_vars[pf], command=self._sync_ui)
            chk.grid(row=idx // 4, column=idx % 4, sticky="w", padx=(0, 8), pady=1)
            self._extra_type_chks[pf] = chk

        ttk.Label(pbox, text="Project Goal *:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="nw", pady=2)
        self.desc_txt = tk.Text(pbox, height=2, wrap="word", font=("Segoe UI", 9), bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken")
        self.desc_txt.grid(row=3, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=2)

    def _build_workspace_section(self, body: ttk.Frame, on_cancel: Callable[[], None]) -> None:
        wbox = ttk.LabelFrame(body, text="2. Target Workspace & Stack (* Required)", padding=6)
        wbox.pack(fill="x", pady=(0, 6))
        mrow = ttk.Frame(wbox)
        mrow.pack(fill="x", pady=(0, 4))
        ttk.Label(mrow, text="Target Machine *:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(mrow, text="This Computer (localhost)", variable=self.target_mode_var, value="local", command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Remote Computer (Windows / macOS / Linux)", variable=self.target_mode_var, value="remote", command=self._sync_ui).pack(side="left", padx=(0, 10))
        if self._existing_map:
            ttk.Radiobutton(mrow, text="Existing Workspace", variable=self.target_mode_var, value="existing", command=self._sync_ui).pack(side="left")

        self._exist_row = ttk.Frame(wbox)
        ttk.Label(self._exist_row, text="Select Workspace:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._exist_row, textvariable=self.existing_target_var, values=list(self._existing_map), state="readonly", width=48).pack(side="left", padx=(6, 0), fill="x", expand=True)

        self._remote_grid = ttk.Frame(wbox)
        self._remote_grid.columnconfigure(1, weight=1)
        self._remote_grid.columnconfigure(3, weight=1)
        ttk.Label(self._remote_grid, text="Workspace Alias *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(self._remote_grid, textvariable=self.ws_alias_var, width=20).grid(row=0, column=1, sticky="ew", padx=(6, 12), pady=2)
        ttk.Label(self._remote_grid, text="Host / IP *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", pady=2)
        ttk.Entry(self._remote_grid, textvariable=self.host_var, width=22).grid(row=0, column=3, sticky="ew", padx=(6, 0), pady=2)
        ttk.Label(self._remote_grid, text="Target OS *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=2)
        os_cb = ttk.Combobox(self._remote_grid, textvariable=self.os_var, values=("Windows 11", "Windows Server", "Linux", "macOS"), state="readonly", width=18)
        os_cb.grid(row=1, column=1, sticky="w", padx=(6, 12), pady=2)
        os_cb.bind("<<ComboboxSelected>>", lambda _e: self._sync_remote_defaults())
        ttk.Label(self._remote_grid, text="Protocol / Port:", font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", pady=2)
        pr_row = ttk.Frame(self._remote_grid)
        pr_row.grid(row=1, column=3, sticky="w", padx=(6, 0), pady=2)
        self._remote_proto_cb = ttk.Combobox(pr_row, textvariable=self.proto_var, values=("winrm", "ssh-dpapi", "ssh-key", "https", "http"), state="readonly", width=12)
        self._remote_proto_cb.pack(side="left")
        self._remote_proto_cb.bind("<<ComboboxSelected>>", self._on_remote_proto_change)
        ttk.Entry(pr_row, textvariable=self.port_var, width=7).pack(side="left", padx=(4, 0))

        self._web_row = ttk.Frame(wbox)
        ttk.Label(self._web_row, text="Site URL:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Entry(self._web_row, textvariable=self.url_var, width=24).pack(side="left", fill="x", expand=True, padx=(4, 8))
        ttk.Label(self._web_row, text="Web Server:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._web_row, textvariable=self.web_srv_var, values=list(bk.WEB_SERVERS), state="readonly", width=12).pack(side="left", padx=(4, 8))
        ttk.Label(self._web_row, text="Database:", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Combobox(self._web_row, textvariable=self.db_var, values=list(bk.DATABASES), state="readonly", width=12).pack(side="left", padx=(4, 0))

        ef_row = ttk.Frame(wbox)
        ef_row.pack(fill="x", pady=(4, 0))
        ttk.Label(ef_row, text="Extra Folders (Optional):", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Entry(ef_row, textvariable=self.extra_folders_var).pack(side="left", fill="x", expand=True, padx=(6, 4))
        ttk.Button(ef_row, text="+ Add...", command=self._add_extra_folder, width=8).pack(side="left")

        self._spurious_box = ttk.LabelFrame(body, text="3. Pre-Existing Non-Code / Distraction Artifacts (Auto-Ignored)", padding=6)
        self._spurious_list_frame = ttk.Frame(self._spurious_box)
        self._spurious_list_frame.pack(fill="x")
        self._move_refs_chk = ttk.Checkbutton(
            self._spurious_box,
            text="Also move checked reference docs (.docx/.pdf/.txt/.md) into docs\\reference\\ (non-destructive)",
            variable=self.move_refs_var,
        )
        self._move_refs_chk.pack(anchor="w", pady=(4, 0))

        self._cbox = ttk.LabelFrame(body, text="4. Onboarding Skills, Tools & Optional Child Application", padding=6)
        self._cbox.pack(fill="x", pady=(0, 4))
        opt_row = ttk.Frame(self._cbox)
        opt_row.pack(fill="x", pady=(0, 4))
        ttk.Checkbutton(opt_row, text="Remote Access (SSH+Bash / PowerShell / RDP)", variable=self.include_remote_var, command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(opt_row, text="Open Interpreter", variable=self.include_oi_var, command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(opt_row, text="LocalLLM (Optional)", variable=self.include_local_llm_var, command=self._sync_ui).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(opt_row, text="Generate Child .exe in Folder (Optional)", variable=self.create_child_exe_var, command=self._sync_ui).pack(side="left")
        tk.Label(
            self._cbox, textvariable=self.connectors_var, bg=UI_BG, fg="#1e7a46",
            font=("Segoe UI", 8, "bold"), justify="left", anchor="w", wraplength=760,
        ).pack(fill="x")

        foot = ttk.Frame(body)
        foot.pack(fill="x", pady=(4, 0))
        tk.Label(foot, textvariable=self.err_var, bg=UI_BG, fg="#c62828", font=("Segoe UI", 9, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Button(foot, text="Cancel", command=on_cancel).pack(side="right", padx=(6, 0))
        self.create_btn = ttk.Button(foot, text="Create & Open Project", command=self._submit)
        self.create_btn.pack(side="right")

    def _refresh_spurious_scan(self) -> None:
        pdir = self.dir_var.get().strip()
        pf = self.platform_var.get().strip() or "IT Services"
        items = bk.scan_spurious_artifacts(pdir, pf) if pdir and Path(pdir).is_dir() else []
        self._spurious_items = list(items)
        self._spurious_vars.clear()
        for w in self._spurious_list_frame.winfo_children():
            w.destroy()
        if not items:
            if self._spurious_box.winfo_manager():
                self._spurious_box.pack_forget()
            return
        if not self._spurious_box.winfo_manager():
            self._spurious_box.pack(fill="x", pady=(0, 6), before=self._cbox)
        tk.Label(
            self._spurious_list_frame,
            text=f"Found {len(items)} pre-existing non-code item(s) — checked items will be excluded via .clineignore, .gitignore & .ignore:",
            bg=UI_BG, fg="#92400e", font=("Segoe UI", 8, "bold"), anchor="w", justify="left",
        ).pack(fill="x", pady=(0, 2))
        has_movable = False
        for it in items[:16]:
            rel = str(it.get("rel_path") or "")
            var = tk.BooleanVar(value=bool(it.get("recommended_ignore", True)))
            self._spurious_vars[rel] = var
            if it.get("movable_ref"):
                has_movable = True
            sz = int(it.get("size_bytes") or 0)
            sz_txt = f" ({sz // 1024} KB)" if sz >= 2048 else ""
            ttk.Checkbutton(
                self._spurious_list_frame,
                text=f"{rel}{sz_txt} — {it.get('reason', '')}",
                variable=var,
            ).pack(anchor="w")
        if len(items) > 16:
            for it in items[16:]:
                rel = str(it.get("rel_path") or "")
                self._spurious_vars[rel] = tk.BooleanVar(value=bool(it.get("recommended_ignore", True)))
            tk.Label(
                self._spurious_list_frame,
                text=f"... plus {len(items) - 16} additional non-code item(s) auto-excluded.",
                bg=UI_BG, fg="#4b5563", font=("Segoe UI", 8, "italic"), anchor="w",
            ).pack(anchor="w")
        if has_movable:
            if not self._move_refs_chk.winfo_manager():
                self._move_refs_chk.pack(anchor="w", pady=(4, 0))
        elif self._move_refs_chk.winfo_manager():
            self._move_refs_chk.pack_forget()

    def _browse_dir(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Select Project Folder", initialdir=self.dir_var.get() or str(bk.PROJECTS_ROOT))
        if d:
            self.dir_var.set(d)
            if not self.name_var.get().strip():
                self.name_var.set(Path(d).name)
            self._refresh_spurious_scan()

    def _add_extra_folder(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Add Additional Working Folder")
        if d:
            cur = [x.strip() for x in self.extra_folders_var.get().split(";") if x.strip()]
            if d not in cur:
                cur.append(d)
            self.extra_folders_var.set("; ".join(cur))

    def _apply_default_port_if_unmodified(self, proto: str) -> None:
        cur = (self.port_var.get() or "").strip()
        defaults = {str(v) for v in bk.PROTOCOL_DEFAULT_PORTS.values()} | {"", "0"}
        if cur in defaults:
            self.port_var.set(str(bk.PROTOCOL_DEFAULT_PORTS.get(proto.lower(), 0)))

    def _on_remote_proto_change(self, _e=None) -> None:
        self._apply_default_port_if_unmodified(self.proto_var.get().strip())

    def _sync_remote_defaults(self) -> None:
        os_val = (self.os_var.get() or "").lower()
        new_proto = "winrm" if "win" in os_val else "ssh-dpapi"
        self.proto_var.set(new_proto)
        self._apply_default_port_if_unmodified(new_proto)

    def selected_platforms(self) -> list[str]:
        pf = self.platform_var.get().strip() or "IT Services"
        out = [pf]
        for k, var in self.extra_type_vars.items():
            if k != pf and bool(var.get()):
                out.append(k)
        return out

    def _sync_ui(self) -> None:
        pf = self.platform_var.get().strip() or "IT Services"
        for k, chk in self._extra_type_chks.items():
            if k == pf:
                self.extra_type_vars[k].set(True)
                chk.configure(state="disabled")
            else:
                chk.configure(state="normal")
        mode = self.target_mode_var.get()
        self._exist_row.pack_forget()
        self._remote_grid.pack_forget()
        if mode == "existing":
            self._exist_row.pack(fill="x", pady=(2, 4))
        elif mode == "remote":
            if self.host_var.get().strip() == "127.0.0.1":
                self.host_var.set("")
            if self.ws_alias_var.get().strip() == "localhost":
                self.ws_alias_var.set("")
            if self.proto_var.get().strip() == "local":
                self._sync_remote_defaults()
            self._remote_grid.pack(fill="x", pady=(2, 4))
        else:
            self.ws_alias_var.set("localhost")
            self.host_var.set("127.0.0.1")
            self.os_var.set(bk.detect_host_os_label())
            self.proto_var.set("local")
            self.port_var.set("0")

        plats = self.selected_platforms()
        if any(p in ("WordPress & Websites", "PHP") for p in plats):
            if not self._web_row.winfo_manager():
                self._web_row.pack(fill="x", pady=(2, 4))
        else:
            if self._web_row.winfo_manager():
                self._web_row.pack_forget()

        ob = bk.analyze_project_onboarding_needs(
            self.dir_var.get().strip(), plats[0], extra_project_types=plats[1:],
            include_remote_access=bool(self.include_remote_var.get()),
            include_open_interpreter=bool(self.include_oi_var.get()),
        )
        self._last_onboarding = ob
        rec_sks = list(ob.get("recommended_skills") or [])
        sk_str = ", ".join(f"/{s}" for s in rec_sks[:10]) + (f" (+{len(rec_sks) - 10} more)" if len(rec_sks) > 10 else "")
        stk_str = (", ".join(ob.get("detected_stacks") or []) or "Standard")
        child_note = "  |  Child .exe: YES (stripped to profile)" if self.create_child_exe_var.get() else "  |  Child .exe: No (run inside AI Primer Agent)"
        self.connectors_var.set(
            f"Detected Stack: {stk_str}{child_note}\n"
            f"Skills ({len(rec_sks)}): {sk_str}\n"
            f"Tools: {', '.join(ob.get('recommended_tools') or [])}  |  MCPs: {', '.join(ob.get('recommended_mcps') or [])}"
        )

    def _submit(self) -> None:
        self.err_var.set("")
        pdir = self.dir_var.get().strip()
        pname = self.name_var.get().strip()
        goal = self.desc_txt.get("1.0", "end-1c").strip()
        if not pdir:
            self.err_var.set("Project Folder is required.")
            return
        if not pname:
            self.err_var.set("Project Name is required.")
            return
        if not goal:
            self.err_var.set("Project Goal / Description is required so Cline has clear context.")
            return
        mode = self.target_mode_var.get()
        if mode == "remote" and not self.host_var.get().strip():
            self.err_var.set("Remote Host / IP is required (or select 'This Computer (localhost)').")
            return
        plats = self.selected_platforms()
        pf, extra_plats = plats[0], plats[1:]
        ex_t = self._existing_map.get(self.existing_target_var.get()) if mode == "existing" else None
        try:
            port_i = int((self.port_var.get() or "0").strip())
        except ValueError:
            port_i = 0
        extra_flds = [x.strip() for x in self.extra_folders_var.get().split(";") if x.strip()]
        is_web = any(p in ("WordPress & Websites", "PHP") for p in plats)
        checked_ignores = [rel for rel, var in self._spurious_vars.items() if bool(var.get())]
        self._on_confirm({
            "project_dir": pdir,
            "name": pname,
            "platform": pf,
            "extra_platforms": extra_plats,
            "description": goal,
            "web_server": self.web_srv_var.get().strip() if is_web else "",
            "database": self.db_var.get().strip() if is_web else "",
            "include_targets": True,
            "extra_folders": extra_flds,
            "extra_ignores": checked_ignores,
            "move_reference_docs": bool(self.move_refs_var.get()),
            "include_remote_access": bool(self.include_remote_var.get()),
            "include_open_interpreter": bool(self.include_oi_var.get()),
            "include_local_llm": bool(self.include_local_llm_var.get()),
            "create_child_exe": bool(self.create_child_exe_var.get()),
            "onboarding": dict(self._last_onboarding or {}),
            "target_spec": {
                "mode": mode,
                "existing_target_id": int(ex_t["id"]) if ex_t else None,
                "alias": self.ws_alias_var.get().strip() or (self.host_var.get().strip() if mode == "remote" else "localhost"),
                "host": self.host_var.get().strip() or "127.0.0.1",
                "os_type": self.os_var.get().strip() or bk.detect_host_os_label(),
                "protocol": self.proto_var.get().strip() or "local",
                "port": port_i,
                "url": self.url_var.get().strip() if is_web else "",
                "service_app": ("WordPress" if "WordPress & Websites" in plats else ("PHP / Xdebug" if "PHP" in plats else "")),
            },
        })



class InlineNewProjectForm(ttk.Frame):
    """Streamlined 1-screen New Project / New Application onboarding form (4 high-level Project Types + Skills/Tools)."""

    CUSTOM_TYPE_OPTION = "Custom"

    def __init__(
        self, parent: tk.Misc, *, initial_dir: str = "",
        project_types: list[str] | tuple[str, ...] | None = None,
        parent_projects: list[dict[str, Any]] | None = None,
        initial_parent_id: int | None = None,
        on_confirm: Callable[[dict[str, Any]], None],
        on_open_existing: Callable[[str], None] | None = None,
        on_cancel: Callable[[], None],
    ) -> None:
        super().__init__(parent, padding=8)
        self._init_dir_val = str(initial_dir or "")
        self._on_confirm, self._on_open_existing, self._on_cancel = on_confirm, on_open_existing, on_cancel
        self._last_scan: dict[str, Any] = {}
        self._cap_vars: dict[str, tk.BooleanVar] = {}
        self._cap_items: dict[str, dict[str, Any]] = {}
        self._ide_map: dict[str, tuple[str, dict[str, Any] | None]] = {}
        self._parent_map: dict[str, int | None] = {"(None — Top-Level Project)": None}
        self._init_parent_lbl = "(None — Top-Level Project)"
        for pp in (parent_projects or []):
            if pp.get("is_deleted") or not pp.get("id"):
                continue
            lbl = f"{pp.get('title') or 'Project'} [{pp.get('platform') or 'Project'}] (#{pp['id']})"
            self._parent_map[lbl] = int(pp["id"])
            if initial_parent_id is not None and int(pp["id"]) == int(initial_parent_id):
                self._init_parent_lbl = lbl
        # Strictly 4 high-level Project Types (+ any previously saved user custom types; zero flat language clutter)
        base_high = list(bk.HIGH_LEVEL_PROJECT_TYPES)
        for pt in (project_types or ()):
            s = str(pt or "").strip()
            if s and s not in base_high and s != self.CUSTOM_TYPE_OPTION and s.lower() not in ("python", "powershell", "php", "c / c++", "excel vba", "c# / vb.net"):
                base_high.append(s)
        self._types_list = base_high
        self._combo_values = list(self._types_list) + [self.CUSTOM_TYPE_OPTION]

        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove")
        hdr.pack(fill="x", pady=(0, 6))
        tk.Label(hdr, text="New Project / Application — Streamlined AI Onboarding", bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 9, "bold"), anchor="w", padx=8, pady=5).pack(side="left", fill="x", expand=True)
        ttk.Button(hdr, text="Cancel", command=on_cancel).pack(side="right", padx=6, pady=2)

        body = ttk.Frame(self, padding=4)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        self._build_form_fields(body)
        self._on_type_change()
        self._run_folder_scan()

    def _build_form_fields(self, body: ttk.Frame) -> None:
        self.kind_var = tk.StringVar(value="portfolio")
        self.parent_var = tk.StringVar(value=self._init_parent_lbl)
        self.name_var = tk.StringVar(value=(Path(self._init_dir_val).name if self._init_dir_val else ""))
        self.dir_var = tk.StringVar(value=self._init_dir_val)
        self.type_var = tk.StringVar(value=self._types_list[0] if self._types_list else "Software Application")
        self.custom_type_var = tk.StringVar(value="")
        self.scan_var = tk.StringVar(value="Select a new or existing folder. Pre-existing files will be scanned automatically.")
        self.type_note_var = tk.StringVar(value="")
        self.err_var = tk.StringVar(value="")

        ttk.Label(body, text="Setup Kind *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4)
        krow = ttk.Frame(body)
        krow.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=4)
        ttk.Radiobutton(krow, text="Project in AI Primer Agent Portfolio", variable=self.kind_var, value="portfolio", command=self._sync_kind_and_scan).pack(side="left", padx=(0, 14))
        ttk.Radiobutton(krow, text="New Standalone Application", variable=self.kind_var, value="standalone", command=self._sync_kind_and_scan).pack(side="left")
        self._parent_wrap = ttk.Frame(krow)
        ttk.Label(self._parent_wrap, text="Parent:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(14, 4))
        self.parent_cb = ttk.Combobox(self._parent_wrap, textvariable=self.parent_var, values=list(self._parent_map), state="readonly", width=30)
        self.parent_cb.pack(side="left")
        if len(self._parent_map) > 1:
            self._parent_wrap.pack(side="left")

        ttk.Label(body, text="Project Folder *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4)
        drow = ttk.Frame(body)
        drow.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=4)
        self.dir_entry = ttk.Entry(drow, textvariable=self.dir_var)
        self.dir_entry.pack(side="left", fill="x", expand=True)
        self.browse_btn = ttk.Button(drow, text="Browse...", command=self._browse_folder, width=10)
        self.browse_btn.pack(side="left", padx=(6, 0))
        self.dir_entry.bind("<FocusOut>", lambda _e: self._run_folder_scan())

        self.scan_bar = tk.Frame(body, bg="#eef6ff", bd=1, relief="groove")
        self.scan_bar.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=(0, 4))
        self.scan_lbl = tk.Label(self.scan_bar, textvariable=self.scan_var, bg="#eef6ff", fg="#1e3a8a", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=640, padx=6, pady=4)
        self.scan_lbl.pack(side="left", fill="x", expand=True)
        self.open_existing_btn = ttk.Button(self.scan_bar, text="Open Existing Project", command=self._open_existing)

        ttk.Label(body, text="Project Name *:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4)
        self.name_entry = ttk.Entry(body, textvariable=self.name_var)
        self.name_entry.grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=4)

        ttk.Label(body, text="Project Type *:", font=("Segoe UI", 9, "bold")).grid(row=4, column=0, sticky="w", pady=4)
        trow = ttk.Frame(body)
        trow.grid(row=4, column=1, sticky="ew", padx=(8, 0), pady=4)
        self.type_cb = ttk.Combobox(trow, textvariable=self.type_var, values=self._combo_values, state="readonly", width=30)
        self.type_cb.pack(side="left")
        self.type_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_type_change())
        self.custom_type_entry = ttk.Entry(trow, textvariable=self.custom_type_var, width=28)
        self.custom_type_entry.bind("<FocusOut>", lambda _e: self._on_type_change())

        self.type_note_lbl = tk.Label(body, textvariable=self.type_note_var, bg=UI_BG, fg="#374151", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=660)
        self.type_note_lbl.grid(row=5, column=1, sticky="ew", padx=(8, 0), pady=(0, 4))

        ttk.Label(body, text="Skills & Tools *:", font=("Segoe UI", 9, "bold")).grid(row=6, column=0, sticky="nw", pady=4)
        self.caps_box = ttk.Frame(body)
        self.caps_box.grid(row=6, column=1, sticky="ew", padx=(8, 0), pady=(2, 4))
        self.caps_box.columnconfigure(0, weight=1)
        self.caps_grid = ttk.Frame(self.caps_box)
        self.caps_grid.pack(fill="x")
        self.caps_grid.columnconfigure(0, weight=1)
        self.caps_grid.columnconfigure(1, weight=1)

        self.ide_row = ttk.Frame(self.caps_box)
        ttk.Label(self.ide_row, text="IDE / Editor:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
        self.ide_var = tk.StringVar(value="Embedded Cline / CLI (Built-in)")
        self.ide_cb = ttk.Combobox(self.ide_row, textvariable=self.ide_var, state="readonly", width=40)
        self.ide_cb.pack(side="left", fill="x", expand=True)
        self.ide_cb.bind("<<ComboboxSelected>>", lambda _e: self._update_download_summary())

        self.auto_install_var = tk.BooleanVar(value=True)
        self.dl_status_var = tk.StringVar(value="")
        self.dl_row = ttk.Frame(self.caps_box)
        self.auto_install_chk = ttk.Checkbutton(
            self.dl_row, text="Install missing selected tools", variable=self.auto_install_var,
        )
        self.auto_install_chk.pack(side="left")
        self.dl_status_lbl = tk.Label(self.dl_row, textvariable=self.dl_status_var, bg=UI_BG, fg="#1e3a8a", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=480)
        self.dl_status_lbl.pack(side="left", fill="x", expand=True, padx=(8, 0))

        ttk.Label(body, text="High-Level Summary *:", font=("Segoe UI", 9, "bold")).grid(row=7, column=0, sticky="nw", pady=4)
        self.summary_txt = tk.Text(body, height=4, wrap="word", font=("Segoe UI", 9), bg=UI_CARD_BG, fg="#000000", bd=1, relief="sunken")
        self.summary_txt.grid(row=7, column=1, sticky="nsew", padx=(8, 0), pady=4)
        body.rowconfigure(7, weight=1)

        tk.Label(body, textvariable=self.err_var, fg="#c62828", bg=UI_BG, font=("Segoe UI", 9, "bold"), anchor="w").grid(row=8, column=0, columnspan=2, sticky="ew", pady=(4, 2))
        fbar = ttk.Frame(self)
        fbar.pack(fill="x", pady=(6, 0))
        ttk.Button(fbar, text="Cancel", command=self._on_cancel).pack(side="right")
        self.create_only_btn = ttk.Button(fbar, text="Create Without Cline", command=lambda: self._submit(launch_cline=False))
        self.create_only_btn.pack(side="right", padx=(0, 6))
        self.create_btn = tk.Button(fbar, text="Create & Onboard with Cline", command=lambda: self._submit(launch_cline=True), font=("Segoe UI", 9, "bold"), bg="#1f6feb", fg="#ffffff", activebackground="#1a5bc4", activeforeground="#ffffff", relief="raised", bd=1, padx=12, pady=3, cursor="hand2")
        self.create_btn.pack(side="right", padx=(0, 6))

    def _effective_project_type(self) -> str:
        sel = (self.type_var.get() or "").strip()
        return (self.custom_type_var.get() or "").strip() if sel == self.CUSTOM_TYPE_OPTION else sel

    def _browse_folder(self) -> None:
        init_d = self.dir_var.get().strip() or str(bk.PROJECTS_ROOT if self.kind_var.get() == "portfolio" else bk.DEV_ROOT)
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Select Project / Application Folder", initialdir=init_d)
        if d:
            self.dir_var.set(d)
            if not self.name_var.get().strip():
                self.name_var.set(Path(d).name)
            self._run_folder_scan(auto_pick_type=True)

    def _open_existing(self) -> None:
        if callable(self._on_open_existing) and self.dir_var.get().strip():
            self._on_open_existing(self.dir_var.get().strip())

    def _sync_kind_and_scan(self) -> None:
        if hasattr(self, "_parent_wrap"):
            if self.kind_var.get() == "portfolio" and len(self._parent_map) > 1:
                if not self._parent_wrap.winfo_manager():
                    self._parent_wrap.pack(side="left")
            else:
                if self._parent_wrap.winfo_manager():
                    self._parent_wrap.pack_forget()
        self._run_folder_scan()

    def _rebuild_capability_choices(self, ptype: str, *, detected_stacks: list[str] | None = None) -> None:
        """Render context-filtered Skills & Tools checkboxes with live Installed vs. 1 Curated FOSS Download badges."""
        for ch in list(self.caps_grid.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass
        self._cap_vars.clear()
        self._cap_items.clear()
        choices = bk.list_capability_choices_for_type(ptype)
        det_low = {str(s).strip().lower() for s in (detected_stacks or ())}
        for idx, item in enumerate(choices):
            cid = str(item["id"])
            auto_chk = bool(item.get("default", False))
            if det_low:
                if cid == "python" and "python" in det_low:
                    auto_chk = True
                elif cid == "nodejs" and any(k in det_low for k in ("nodejs", "javascript", "typescript")):
                    auto_chk = True
                elif cid in ("php", "xampp_stack", "wp_cli") and any(k in det_low for k in ("php", "wordpress")):
                    auto_chk = True
                elif cid == "csharp" and any(k in det_low for k in ("c#", ".net", "csharp")):
                    auto_chk = True
                elif cid == "cpp" and any(k in det_low for k in ("c++", "cpp", "c / c++")):
                    auto_chk = True
                elif cid == "java" and "java" in det_low:
                    auto_chk = True
                elif cid in ("ps_winrm", "powershell") and "powershell" in det_low:
                    auto_chk = True
                elif cid == "excel_vba" and any(k in det_low for k in ("vba", "excel")):
                    auto_chk = True
            bv = tk.BooleanVar(value=auto_chk)
            self._cap_vars[cid] = bv
            self._cap_items[cid] = item
            badge = f" [\u2713 {item['detected_detail']}]" if item.get("installed") else f" [\u2b07 {item.get('install_label') or 'Optional'}]"
            cb = ttk.Checkbutton(
                self.caps_grid, text=f"{item['label']}{badge}", variable=bv,
                command=self._update_download_summary,
            )
            cb.grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 8), pady=1)

        self._ide_map.clear()
        if ptype in ("Software Application", "WordPress & Websites"):
            ides = bk.detect_installed_ides()
            ide_opts: list[str] = []
            installed_ids = {i["id"] for i in ides}
            for i in ides:
                lbl = f"{i['name']} (\u2713 {'Built-in' if i['id'] == 'cline' else 'Installed'})"
                ide_opts.append(lbl)
                self._ide_map[lbl] = (i["name"], None)
            for opt_id, opt_name, inst_lbl in (
                ("netbeans", "Apache NetBeans", "Install Apache NetBeans (FOSS)"),
                ("vscode", "VS Code", "Install VS Code"),
            ):
                if opt_id not in installed_ids:
                    lbl = f"{opt_name} (\u2b07 {inst_lbl})"
                    ide_opts.append(lbl)
                    self._ide_map[lbl] = (opt_name, {"id": opt_id, "label": opt_name, "install_kind": "pkg_mgr", "install_id": opt_id, "install_label": inst_lbl})
            self.ide_cb.configure(values=ide_opts)
            if self.ide_var.get() not in self._ide_map and ide_opts:
                self.ide_var.set(ide_opts[0])
            if not self.ide_row.winfo_manager():
                self.ide_row.pack(fill="x", pady=(4, 2))
        else:
            if self.ide_row.winfo_manager():
                self.ide_row.pack_forget()
            self.ide_var.set("Embedded Cline / CLI")
        self._update_download_summary()
    def _collect_selected_capabilities(self) -> dict[str, Any]:
        sel_ids: list[str] = []
        skills: list[str] = []
        tools: list[str] = []
        mcps: list[str] = []
        subcats: list[str] = []
        missing: list[dict[str, Any]] = []
        for cid, bv in self._cap_vars.items():
            if not bv.get():
                continue
            item = self._cap_items.get(cid) or {}
            sel_ids.append(cid)
            for s in (item.get("skills") or ()):
                if s not in skills:
                    skills.append(s)
            for t in (item.get("tools") or ()):
                if t not in tools:
                    tools.append(t)
            for m in (item.get("mcps") or ()):
                if m not in mcps:
                    mcps.append(m)
            sc_v = str(item.get("subcat") or "").strip()
            if sc_v and sc_v not in subcats:
                subcats.append(sc_v)
            if not item.get("installed") and item.get("install_kind") != "builtin":
                missing.append(dict(item))
        ide_sel = self.ide_var.get().strip()
        ide_name, ide_dl = self._ide_map.get(ide_sel, ("Embedded Cline / CLI", None))
        if ide_dl is not None:
            missing.append(ide_dl)
        return {
            "selected_capabilities": sel_ids,
            "selected_skills": skills,
            "selected_tools": tools,
            "selected_mcps": mcps,
            "subcategories": subcats,
            "preferred_ide": ide_name,
            "missing_downloads": missing,
        }

    def _update_download_summary(self) -> None:
        info = self._collect_selected_capabilities()
        miss = info["missing_downloads"]
        if miss:
            names = ", ".join(m.get("install_label") or m.get("label") or "" for m in miss[:3])
            more = f" (+{len(miss) - 3} more)" if len(miss) > 3 else ""
            self.dl_status_var.set(f"Will offer/install: {names}{more}")
            if not self.dl_row.winfo_manager():
                self.dl_row.pack(fill="x", pady=(2, 0))
        else:
            self.dl_status_var.set("All selected tools are already installed locally.")
            if self.dl_row.winfo_manager():
                self.dl_row.pack_forget()

    def _on_type_change(self) -> None:
        sel = (self.type_var.get() or "").strip()
        if sel == self.CUSTOM_TYPE_OPTION:
            if not self.custom_type_entry.winfo_manager():
                self.custom_type_entry.pack(side="left", padx=(8, 0), fill="x", expand=True)
            self.type_note_var.set("Custom Project Type: pick any baseline Skills & Tools below; Cline will research & propose extra FOSS Skills/Tools via Web Search.")
            self.type_note_lbl.configure(fg="#92400e")
        else:
            if self.custom_type_entry.winfo_manager():
                self.custom_type_entry.pack_forget()
            self.type_note_var.set(f"Project Type '{sel}': select the Skills & Tools needed below (already-installed tools are auto-detected).")
            self.type_note_lbl.configure(fg="#166534")
        sc = self._run_folder_scan()
        self._rebuild_capability_choices(sel, detected_stacks=list(sc.get("detected_stacks") or []))

    def _run_folder_scan(self, *, auto_pick_type: bool = False) -> dict[str, Any]:
        pdir = self.dir_var.get().strip()
        is_sa = (self.kind_var.get() == "standalone")
        pt = self._effective_project_type()
        sc = bk.inspect_folder_for_project_details(pdir, ("" if auto_pick_type else pt), summary=self.summary_txt.get("1.0", "end-1c").strip(), is_standalone_app=is_sa)
        self._last_scan = sc
        if auto_pick_type and sc.get("suggested_project_type") and sc["suggested_project_type"] in self._types_list:
            self.type_var.set(sc["suggested_project_type"])
            sc = bk.inspect_folder_for_project_details(pdir, sc["suggested_project_type"], is_standalone_app=is_sa)
            self._last_scan = sc
        if self.open_existing_btn.winfo_manager():
            self.open_existing_btn.pack_forget()
        if not pdir:
            self.scan_bar.configure(bg="#eef6ff"); self.scan_lbl.configure(bg="#eef6ff", fg="#1e3a8a")
            self.scan_var.set("Choose a new or existing folder. Existing files will be scanned automatically by Cline.")
        elif sc.get("already_initialized"):
            self.scan_bar.configure(bg="#fef3c7"); self.scan_lbl.configure(bg="#fef3c7", fg="#92400e")
            self.scan_var.set("This folder already has Project.md, .clinerules & .clineignore. Open it directly or re-onboard.")
            if callable(self._on_open_existing):
                self.open_existing_btn.pack(side="right", padx=6, pady=3)
        elif sc.get("has_content"):
            stks = ", ".join(sc.get("detected_stacks") or []) or "general files"
            gh = f" | Git: {sc['github_repo_url']}" if sc.get("github_repo_url") else ""
            self.scan_bar.configure(bg="#eef6ff"); self.scan_lbl.configure(bg="#eef6ff", fg="#1e3a8a")
            self.scan_var.set(f"Existing content detected ({sc['file_count']} items; stacks: {stks}; IDE: {sc['preferred_ide']}{gh}). Cline will scan existing functionality and auto-fill Project Details.")
        else:
            self.scan_bar.configure(bg="#ecfdf5"); self.scan_lbl.configure(bg="#ecfdf5", fg="#166534")
            self.scan_var.set("New / empty folder — ready to initialize baseline living docs and launch Cline onboarding.")
        return sc

    def _submit(self, *, launch_cline: bool = True) -> None:
        self.err_var.set("")
        pdir, pname, pt = self.dir_var.get().strip(), self.name_var.get().strip(), self._effective_project_type()
        is_custom = (self.type_var.get().strip() == self.CUSTOM_TYPE_OPTION)
        summary = self.summary_txt.get("1.0", "end-1c").strip()
        if not pdir:
            if pname and self.kind_var.get() == "portfolio":
                pdir = str(bk.PROJECTS_ROOT / bk.sanitize_task_name(pname))
                self.dir_var.set(pdir)
            else:
                self.err_var.set("Please choose a Project Folder (click Browse...).")
                return
        if not pname:
            pname = Path(pdir).name or "New Project"
            self.name_var.set(pname)
        if not pt:
            self.err_var.set("Please enter a name for the new custom Project Type.")
            return
        if not summary:
            self.err_var.set("Please enter a brief High-Level Summary so Cline understands your goals.")
            return
        is_sa = (self.kind_var.get() == "standalone")
        sc = bk.inspect_folder_for_project_details(pdir, pt, summary=summary, is_standalone_app=is_sa)
        cap_info = self._collect_selected_capabilities()
        self._on_confirm({
            "project_dir": pdir, "name": pname, "project_type": pt,
            "parent_project_id": (None if is_sa else self._parent_map.get(self.parent_var.get())),
            "is_custom_type": is_custom or bool(sc.get("custom_type_needs_provisioning")),
            "is_standalone_app": is_sa, "summary": summary, "scan": sc, "launch_cline": bool(launch_cline),
            "auto_install_missing": bool(self.auto_install_var.get()),
            **cap_info,
        })

