"""Lightweight Online Portable Setup Wizard for AI Primer Agent (~16 MB self-contained Setup EXE).

Extracts core bundled files (AI_Primer_Agent.exe, Projects\\Templates\\, Skills\\, SysAdmin\\,
MCP helpers, clean empty Data\\hub.db & Data\\mcp_docs_registry.json) into the user's chosen
portable folder, then downloads & installs the latest upstream version of each selected
component in dependency order using hub_installer / hub_portable_llm / hub_debug_tools.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, scrolledtext, ttk
from typing import Callable

import hub_paths as _hp

IS_WINDOWS = sys.platform == "win32"

UI_BG = "#f2f2f2"
UI_CARD_BG = "#ffffff"
UI_HDR_BG = "#e6e6e6"
BTN_BG, BTN_FG, BTN_ACT = "#e6e6e6", "#000000", "#d6d6d6"

# Strict dependency order for clean fresh-machine portable installs
SETUP_COMPONENT_ORDER: tuple[str, ...] = (
    "thonny",
    "nodejs",
    "git",
    "github_cli",
    "cline",
    "portable_llm",
    "mcp_debugger",
    "xampp",
    "wp_cli",
    "xdebug_mcp",
    "chrome_devtools_mcp",
    "excel_cli",
    "openssh",
)

# Required runtime dependencies auto-included when a dependent component is selected
SETUP_DEPS: dict[str, tuple[str, ...]] = {
    "cline": ("nodejs",),
    "portable_llm": ("thonny",),
    "mcp_debugger": ("nodejs", "thonny"),
    "xdebug_mcp": ("nodejs",),
    "chrome_devtools_mcp": ("nodejs",),
    "wp_cli": ("xampp",),
}

SETUP_PRESETS: dict[str, tuple[str, ...]] = {
    "recommended": ("thonny", "nodejs", "git", "github_cli", "cline", "portable_llm"),
    "core": ("thonny", "nodejs", "git", "github_cli", "cline"),
    "full": SETUP_COMPONENT_ORDER,
}

SETUP_GROUPS: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("Core Runtimes & AI Engine (Required for Console & Cline)", [
        ("thonny", "Python 3 + Thonny (Portable venv/pip runtime)", "~55 MB"),
        ("nodejs", "Node.js LTS (Required by Cline & MCP tools)", "~32 MB"),
        ("git", "Git / Git Bash (Portable version control)", "~55 MB"),
        ("github_cli", "GitHub CLI (gh) — GitHub repo sync & audit", "~13 MB"),
        ("cline", "Cline CLI (Embedded AI coding agent)", "~85 MB"),
        ("portable_llm", "LocalLLM Engine (Latest llama.cpp Vulkan/CPU + DDG MCP)", "~45 MB"),
    ]),
    ("Optional Platform & Debugging Packs", [
        ("mcp_debugger", "MCP Debugger (Python / JS / C# / C++ / Java)", "~25 MB"),
        ("xampp", "XAMPP (Apache / PHP / MariaDB for WordPress & PHP)", "~155 MB"),
        ("wp_cli", "WP-CLI (WordPress CLI automation)", "~6 MB"),
        ("xdebug_mcp", "Xdebug MCP (Live PHP / WordPress debugging :9003)", "~12 MB"),
        ("chrome_devtools_mcp", "Chrome DevTools MCP (Headless Web/DOM inspection)", "~25 MB"),
        ("excel_cli", "Excel CLI (Excel VBA workbook automation)", "~45 MB"),
        ("openssh", "Portable OpenSSH (Only if Windows ssh.exe is missing)", "~5 MB"),
    ]),
]

_LAUNCH_BAT = (
    "@echo off\r\n"
    "setlocal\r\n"
    'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0relocate_suite.ps1"\r\n'
    "exit /b 0\r\n"
)


def default_install_dir() -> Path:
    if IS_WINDOWS:
        return Path(r"C:\AI Primer Agent")
    return Path.home() / "AI Primer Agent"


def resolve_install_plan(selected_ids: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    """Expand required dependencies and return selected component IDs in strict install order."""
    wanted = {str(x).strip() for x in (selected_ids or []) if str(x).strip()}
    changed = True
    while changed:
        changed = False
        for cid in list(wanted):
            for dep in SETUP_DEPS.get(cid, ()):
                if dep not in wanted:
                    wanted.add(dep)
                    changed = True
    return [cid for cid in SETUP_COMPONENT_ORDER if cid in wanted]


def is_component_installed_portable(item: dict, target_dir: Path) -> bool:
    """Return True if component is already installed inside target_dir (portable check for resume/skip)."""
    root = Path(target_dir)
    iid = str(item.get("id") or "")
    if iid == "portable_llm":
        import hub_portable_llm as pllm
        return pllm.llama_server_exe(root).is_file()
    if iid == "openssh":
        for ep in item.get("extra_paths", []):
            if Path(os.path.expandvars(ep)).is_file():
                return True
    rel = item.get("portable_rel")
    if rel:
        p1 = root / "Software" / rel
        p2 = root / rel
        if p1.is_file() or p2.is_file():
            return True
    for alt in item.get("alt_portable_rels", []):
        if (root / "Software" / alt).is_file() or (root / alt).is_file():
            return True
    return False


def _copy_tree_non_destructive(src: Path, dst: Path, *, overwrite: bool = True) -> int:
    """Copy a directory tree skipping __pycache__ and junctions; returns file count copied."""
    if not src.is_dir():
        return 0
    copied = 0
    for dp, dnames, fnames in os.walk(src):
        dnames[:] = [d for d in dnames if d != "__pycache__"]
        rel = Path(dp).relative_to(src)
        out_dir = dst / rel
        out_dir.mkdir(parents=True, exist_ok=True)
        for fn in fnames:
            sp = Path(dp) / fn
            tp = out_dir / fn
            if overwrite or not tp.exists():
                try:
                    shutil.copy2(sp, tp)
                    copied += 1
                except OSError:
                    pass
    return copied


def stage_core_suite_files(
    target_dir: Path,
    log: Callable[[str], None],
    *,
    source_exe: Path | None = None,
) -> dict:
    """Extract bundled app executable, templates, skills, SysAdmin helpers, MCP scripts, and clean Data\\hub.db."""
    import hub_db as hdb
    import hub_docs_mcp as hdocs

    dst = Path(target_dir).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    bundle = _hp.get_bundle_root()
    app_src = _hp.get_app_root()

    # 1. Install AI_Primer_Agent.exe (when frozen, copy sys.executable; from source, copy built EXE if present)
    exe_dst = dst / "AI_Primer_Agent.exe"
    exe_src = source_exe
    if exe_src is None:
        if _hp.is_frozen():
            exe_src = Path(sys.executable).resolve()
        else:
            for cand in (app_src / "Releases" / "AI_Primer_Agent.exe", app_src / "AI_Primer_Agent.exe"):
                if cand.is_file():
                    exe_src = cand
                    break
    if exe_src is not None and exe_src.is_file() and exe_src.resolve() != exe_dst.resolve():
        shutil.copy2(exe_src, exe_dst)
        log(f"  [+] Installed {exe_dst.name} ({exe_dst.stat().st_size / 1048576:.1f} MB)")

    # 2. Extract Projects\Templates, Skills, SysAdmin & runtime MCP helper scripts
    tpl_src = bundle / "Projects" / "Templates"
    if not tpl_src.is_dir():
        tpl_src = app_src / "Projects" / "Templates"
    if tpl_src.is_dir():
        n_t = _copy_tree_non_destructive(tpl_src, dst / "Projects" / "Templates", overwrite=True)
        log(f"  [+] Staged Projects\\Templates ({n_t} file(s))")

    sk_src = bundle / "Skills"
    if not sk_src.is_dir():
        sk_src = app_src / "Skills"
    if sk_src.is_dir():
        n_s = _copy_tree_non_destructive(sk_src, dst / "Skills", overwrite=True)
        _copy_tree_non_destructive(sk_src, dst / "Software" / "Cline" / "skills", overwrite=False)
        log(f"  [+] Staged Agent Skills ({n_s} file(s))")

    sa_src = bundle / "SysAdmin"
    if not sa_src.is_dir():
        sa_src = app_src / "SysAdmin"
    if sa_src.is_dir():
        n_sa = _copy_tree_non_destructive(sa_src, dst / "SysAdmin", overwrite=True)
        log(f"  [+] Staged SysAdmin scripts ({n_sa} file(s))")

    # Helper scripts needed outside _MEIPASS by Cline MCP & Gemini relay
    cline_dir = dst / "Software" / "Cline"
    cline_dir.mkdir(parents=True, exist_ok=True)
    bin_dst = dst / "bin"
    bin_dst.mkdir(parents=True, exist_ok=True)
    for helper in ("hub_web_search.py", "hub_docs_mcp.py", "gemini_relay_node.cjs"):
        src_h = bundle / "bin" / helper
        if not src_h.is_file():
            src_h = app_src / "bin" / helper
        if src_h.is_file():
            shutil.copy2(src_h, cline_dir / helper)
            shutil.copy2(src_h, bin_dst / helper)

    for doc_name in ("relocate_suite.ps1", "LICENSE", "README.md"):
        doc_src = bundle / doc_name
        if not doc_src.is_file():
            doc_src = app_src / doc_name
        if doc_src.is_file() and doc_src.resolve() != (dst / doc_name).resolve():
            shutil.copy2(doc_src, dst / doc_name)

    (dst / "AI_Primer_Agent.bat").write_text(_LAUNCH_BAT, encoding="ascii")
    (dst / ".portable_install").write_text("self-contained-online-setup", encoding="utf-8")
    (dst / ".suite_root.txt").write_text(str(dst), encoding="utf-8")

    # 3. Seed clean empty 6-table Core Data\hub.db + Data\mcp_docs_registry.json
    data_dir = dst / "Data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "hub.db"
    hdb.init_db(db_path=db_path)
    hdocs.load_docs_registry(data_dir / "mcp_docs_registry.json", create_if_missing=True)
    log(f"  [PASS] Initialized portable Core DB ({db_path.name}) & docs-hub registry.")
    return {"target_dir": str(dst), "exe_path": str(exe_dst), "db_path": str(db_path)}


def finalize_portable_mcp_wiring(target_dir: Path, log: Callable[[str], None]) -> None:
    """Register web-search, docs-hub, optional DDG & debug MCPs and enforce startup defaults in target_dir."""
    import hub_backend as bk
    import hub_debug_tools as dbg_tools
    import hub_docs_mcp as hdocs
    import hub_portable_llm as pllm
    import hub_web_search as hws

    root = Path(target_dir).resolve()
    cdata = root / "Software" / "Cline" / "data"
    (cdata / "settings").mkdir(parents=True, exist_ok=True)
    try:
        hws.register_portable_web_search_mcp(root, data_dir=cdata)
        hdocs.register_portable_docs_mcp(root, data_dir=cdata)
        if pllm.ddg_mcp_exe(root).is_file() or pllm.ddg_venv_python(root).is_file():
            pllm.register_portable_ddg_mcp(root, data_dir=cdata)
        dbg_tools.register_portable_debug_mcps(root, data_dir=cdata)
        bk.set_web_search_enabled(True, data_dir=cdata)
        bk.set_cline_mode("Plan", data_dir=cdata)
        log("  [PASS] Configured isolated Cline MCP servers (web-search + 11-repo docs-hub) & Plan Mode.")
    except Exception as ex:
        log(f"  [WARN] Final MCP wiring note: {ex}")


def run_setup_install(
    target_dir: Path,
    selected_ids: list[str] | tuple[str, ...],
    log: Callable[[str], None],
    *,
    dry_run: bool = False,
    installer_fn: Callable[[dict, Path, Callable[[str], None]], bool] | None = None,
    on_item_state: Callable[[str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """Execute full online portable installation in dependency order with resume & per-item fault isolation."""
    import hub_installer as inst

    dst = Path(target_dir).resolve()
    plan = resolve_install_plan(selected_ids)
    by_id = {str(it["id"]): it for it in inst.CATALOG}
    do_install = installer_fn or (lambda item, root, cb: inst.install_item(item, "portable", root, cb))

    log(f"[*] Target portable folder: {dst}")
    log(f"[*] Install plan ({len(plan)} component(s)): {', '.join(plan) or '(core app only)'}")
    stage_info = stage_core_suite_files(dst, log)

    installed: list[str] = []
    skipped: list[str] = []
    failed: dict[str, str] = {}

    for idx, cid in enumerate(plan, start=1):
        if cancel_event is not None and cancel_event.is_set():
            log("[WARN] Setup cancelled by user.")
            break
        item = by_id.get(cid)
        if not item:
            continue
        if is_component_installed_portable(item, dst):
            skipped.append(cid)
            log(f"  [{idx}/{len(plan)}] {item['name']}: already installed (skipped).")
            if on_item_state:
                on_item_state(cid, "Installed")
            continue
        if on_item_state:
            on_item_state(cid, "Downloading...")
        log(f"\n[{idx}/{len(plan)}] Installing latest {item['name']}...")
        if dry_run:
            installed.append(cid)
            log(f"  [DRY-RUN] Would download & install {item['name']} into {dst}")
            if on_item_state:
                on_item_state(cid, "Done")
            continue
        try:
            ok = bool(do_install(item, dst, log))
            if ok:
                installed.append(cid)
                if on_item_state:
                    on_item_state(cid, "Done")
            else:
                failed[cid] = "Installer returned False"
                if on_item_state:
                    on_item_state(cid, "Failed")
        except Exception as ex:
            failed[cid] = str(ex)
            log(f"  [ERROR] {item['name']} failed: {ex}")
            if on_item_state:
                on_item_state(cid, "Failed")

    finalize_portable_mcp_wiring(dst, log)
    summary = (
        f"Setup finished: {len(installed)} installed, {len(skipped)} already present, {len(failed)} failed."
    )
    log(f"\n=== {summary} ===")
    return {
        "ok": len(failed) == 0 and not (cancel_event and cancel_event.is_set()),
        "target_dir": str(dst),
        "exe_path": stage_info["exe_path"],
        "plan": plan,
        "installed": installed,
        "skipped": skipped,
        "failed": failed,
        "summary": summary,
    }


class SetupWizardApp(tk.Tk):
    """Clean, DPI-aware monochrome Online Portable Setup Wizard for AI Primer Agent."""

    def __init__(self, *, initial_dir: str = "", start_hidden: bool = False) -> None:
        super().__init__()
        self._start_hidden = bool(start_hidden)
        self._closing = False
        self._busy = False
        self._cancel_ev = threading.Event()
        self._q: queue.Queue[tuple[str, object]] = queue.Queue()
        self._poll_job: str | None = None
        self._last_result: dict | None = None

        if start_hidden:
            self.withdraw()
        self.title("AI Primer Agent — Online Portable Setup")
        self.configure(bg=UI_BG)
        self.option_add("*Background", UI_BG)
        self.option_add("*Foreground", "#000000")
        style = ttk.Style(self)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except tk.TclError:
            pass
        for elem in (".", "TFrame", "TLabelframe", "TLabelframe.Label", "TLabel", "TCheckbutton"):
            try:
                style.configure(elem, background=UI_BG, foreground="#000000")
            except tk.TclError:
                pass

        self.dir_var = tk.StringVar(value=initial_dir or str(default_install_dir()))
        self.status_var = tk.StringVar(value="Choose an install folder and components, then click Install / Update.")
        self._chk_vars: dict[str, tk.BooleanVar] = {}
        self._state_lbls: dict[str, tk.Label] = {}

        self._build_ui()
        self.apply_preset("recommended")
        self._refresh_installed_states()
        self.dir_var.trace_add("write", lambda *_a: self._refresh_installed_states())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.geometry("860x700")
        self.minsize(760, 580)
        self._poll_job = self.after(100, self._poll_queue)

    def _make_btn(self, parent, text: str, command, *, width: int = 16, state: str = "normal") -> tk.Button:
        return tk.Button(
            parent, text=text, command=command, width=width, state=state,
            font=("Segoe UI", 9, "bold"), bg=BTN_BG, fg=BTN_FG, activebackground=BTN_ACT,
            relief="raised", bd=1, cursor="hand2", padx=8, pady=4,
        )

    def _build_ui(self) -> None:
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove", padx=12, pady=8)
        hdr.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(
            hdr, text="AI Primer Agent — Online Portable Setup",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 12, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            hdr,
            text="Installs the portable application and downloads the latest upstream versions of selected tools (zero Admin rights required).",
            bg=UI_HDR_BG, fg="#333333", font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=(2, 0))

        # Install folder + presets
        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(2, 6))
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Install Folder:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(top, textvariable=self.dir_var).grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self._make_btn(top, "Browse...", self._browse_dir, width=10).grid(row=0, column=2, sticky="e")

        pbar = ttk.Frame(self)
        pbar.pack(fill="x", padx=10, pady=(0, 6))
        ttk.Label(pbar, text="Presets:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 8))
        self._make_btn(pbar, "Recommended (Core + LocalLLM)", lambda: self.apply_preset("recommended"), width=28).pack(side="left", padx=(0, 6))
        self._make_btn(pbar, "Core Only", lambda: self.apply_preset("core"), width=12).pack(side="left", padx=(0, 6))
        self._make_btn(pbar, "Full Stack (All)", lambda: self.apply_preset("full"), width=16).pack(side="left")

        # Component checkboxes
        comp_box = ttk.Frame(self)
        comp_box.pack(fill="x", padx=10, pady=(0, 6))
        for g_title, items in SETUP_GROUPS:
            lf = ttk.LabelFrame(comp_box, text=g_title, padding=(8, 4))
            lf.pack(fill="x", pady=(0, 6))
            lf.columnconfigure(0, weight=1)
            for row_i, (cid, label, sz_hint) in enumerate(items):
                var = tk.BooleanVar(value=False)
                self._chk_vars[cid] = var
                ttk.Checkbutton(lf, text=f"{label}  ({sz_hint})", variable=var).grid(row=row_i, column=0, sticky="w", pady=1)
                slbl = tk.Label(lf, text="Pending", bg=UI_BG, fg="#555555", font=("Segoe UI", 8, "bold"), width=14, anchor="e")
                slbl.grid(row=row_i, column=1, sticky="e", padx=(8, 2))
                self._state_lbls[cid] = slbl

        # Progress bar + status + log
        prog_f = ttk.Frame(self)
        prog_f.pack(fill="x", padx=10, pady=(0, 4))
        self.progress = ttk.Progressbar(prog_f, mode="determinate", maximum=100)
        self.progress.pack(fill="x")
        ttk.Label(prog_f, textvariable=self.status_var, font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 0))

        self.log_box = scrolledtext.ScrolledText(
            self, height=11, bg=UI_CARD_BG, fg="#000000", font=("Consolas", 8), state="disabled", wrap="word",
        )
        self.log_box.pack(fill="both", expand=True, padx=10, pady=(0, 6))

        tk.Label(
            self,
            text='MIT License (Free & Open Source) — Provided "AS IS" without warranty or liability to the fullest extent permitted by law. Review all AI-generated actions & keep backups.',
            bg=UI_BG, fg="#444444", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=820,
        ).pack(fill="x", padx=10, pady=(0, 6))

        # Action bar
        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=10, pady=(0, 10))
        self.install_btn = self._make_btn(btns, "Install / Update", self._start_install, width=18)
        self.install_btn.pack(side="left", padx=(0, 6))
        self.cancel_btn = self._make_btn(btns, "Cancel", self._cancel_install, width=10, state="disabled")
        self.cancel_btn.pack(side="left", padx=(0, 6))
        self.launch_btn = self._make_btn(btns, "Launch AI Primer Agent", self._launch_installed, width=22, state="disabled")
        self.launch_btn.pack(side="left")
        self._make_btn(btns, "Close", self._on_close, width=10).pack(side="right")

    def apply_preset(self, preset_name: str) -> None:
        chosen = set(SETUP_PRESETS.get(preset_name, SETUP_PRESETS["recommended"]))
        if preset_name == "full" and IS_WINDOWS and Path(r"C:\Windows\System32\OpenSSH\ssh.exe").is_file():
            chosen.discard("openssh")
        for cid, var in self._chk_vars.items():
            var.set(cid in chosen)

    def get_selected_ids(self) -> list[str]:
        return [cid for cid, var in self._chk_vars.items() if bool(var.get())]

    def _browse_dir(self) -> None:
        chosen = filedialog.askdirectory(title="Select Portable Install Folder", initialdir=self.dir_var.get() or None, parent=self)
        if chosen:
            self.dir_var.set(chosen)

    def _refresh_installed_states(self) -> None:
        if self._busy:
            return
        try:
            import hub_installer as inst
            by_id = {str(it["id"]): it for it in inst.CATALOG}
            tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
            for cid, lbl in self._state_lbls.items():
                it = by_id.get(cid)
                if it and tdir.is_dir() and is_component_installed_portable(it, tdir):
                    lbl.configure(text="Installed", fg="#1e7a46")
                else:
                    lbl.configure(text="Pending", fg="#555555")
            if (tdir / "AI_Primer_Agent.exe").is_file():
                self.launch_btn.configure(state="normal")
        except Exception:
            pass

    def _append_log(self, msg: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", str(msg) + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_item_badge(self, cid: str, state: str) -> None:
        lbl = self._state_lbls.get(cid)
        if lbl is None:
            return
        col = {"Installed": "#1e7a46", "Done": "#1e7a46", "Downloading...": "#b45309", "Failed": "#c62828"}.get(state, "#555555")
        lbl.configure(text=state, fg=col)

    def _start_install(self) -> None:
        if self._busy:
            return
        tdir_str = self.dir_var.get().strip()
        if not tdir_str:
            messagebox.showwarning("Install Folder Required", "Please choose an install folder first.", parent=self)
            return
        sel = self.get_selected_ids()
        plan = resolve_install_plan(sel)
        self._busy = True
        self._cancel_ev.clear()
        self.install_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.launch_btn.configure(state="disabled")
        self.progress.configure(value=2)
        self.status_var.set(f"Installing core files + {len(plan)} component(s) into {tdir_str}...")
        total_steps = max(1, len(plan) + 1)
        done_steps = [0]

        def _worker():
            def _on_state(cid: str, st: str) -> None:
                if st in ("Done", "Installed", "Failed"):
                    done_steps[0] += 1
                    pct = min(98, int(round((done_steps[0] / total_steps) * 100)))
                    self._q.put(("progress", pct))
                self._q.put(("state", (cid, st)))

            try:
                res = run_setup_install(
                    Path(tdir_str),
                    sel,
                    log=lambda m: self._q.put(("log", str(m))),
                    on_item_state=_on_state,
                    cancel_event=self._cancel_ev,
                )
            except Exception as ex:
                res = {"ok": False, "summary": f"Setup error: {ex}", "failed": {"setup": str(ex)}, "exe_path": ""}
                self._q.put(("log", f"[ERROR] {ex}"))
            self._q.put(("done", res))

        threading.Thread(target=_worker, daemon=True).start()

    def _cancel_install(self) -> None:
        self._cancel_ev.set()
        self.status_var.set("Cancelling after current step...")

    def _launch_installed(self) -> None:
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
        exe = tdir / "AI_Primer_Agent.exe"
        if not exe.is_file():
            messagebox.showinfo("Not Found", f"{exe} is not installed yet.", parent=self)
            return
        try:
            with _hp.isolated_child_dll_dir():
                subprocess.Popen([str(exe)], cwd=str(tdir), env=_hp.clean_subprocess_env(), close_fds=True)
            self._on_close()
        except Exception as ex:
            messagebox.showerror("Launch Failed", str(ex), parent=self)

    def _poll_queue(self) -> None:
        self._poll_job = None
        if self._closing:
            return
        try:
            while True:
                kind, payload = self._q.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "state":
                    cid, st = payload  # type: ignore[misc]
                    self._set_item_badge(str(cid), str(st))
                elif kind == "progress":
                    self.progress.configure(value=int(payload))  # type: ignore[arg-type]
                elif kind == "done":
                    self._busy = False
                    self._last_result = dict(payload) if isinstance(payload, dict) else {}
                    self.progress.configure(value=100)
                    self.install_btn.configure(state="normal", text="Retry / Add More")
                    self.cancel_btn.configure(state="disabled")
                    exe_p = Path(str(self._last_result.get("exe_path") or ""))
                    if exe_p.is_file():
                        self.launch_btn.configure(state="normal")
                    self.status_var.set(str(self._last_result.get("summary") or "Setup finished."))
        except queue.Empty:
            pass
        if not self._closing:
            try:
                self._poll_job = self.after(100, self._poll_queue)
            except tk.TclError:
                pass

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._cancel_ev.set()
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except Exception:
                pass
            self._poll_job = None
        try:
            _hp.cleanup_temp_artifacts(include_stale_mei=True)
        except Exception:
            pass
        try:
            self.quit()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


def run_setup_wizard(argv: list[str] | None = None) -> int:
    """Entry point for AI_Primer_Agent_Setup.exe (supports GUI, --smoke-test, and --silent CLI installs)."""
    parser = argparse.ArgumentParser(description="AI Primer Agent — Online Portable Setup")
    parser.add_argument("--setup", action="store_true", help="Launch Setup Wizard")
    parser.add_argument("--smoke-test", action="store_true", help="Headless setup wizard verification")
    parser.add_argument("--smoke-out", default="", help="Optional output file for --smoke-test")
    parser.add_argument("--install-dir", default="", help="Target portable install directory")
    parser.add_argument("--preset", default="recommended", choices=("recommended", "core", "full"))
    parser.add_argument("--silent", action="store_true", help="Run non-interactive CLI install")
    parser.add_argument("--dry-run", action="store_true", help="Stage core files and simulate component downloads")
    args, _unknown = parser.parse_known_args(argv)

    if args.smoke_test:
        app = SetupWizardApp(initial_dir=args.install_dir, start_hidden=True)
        try:
            app.update_idletasks()
            plan = resolve_install_plan(app.get_selected_ids())
            info = f"SETUP_SMOKE_OK frozen={_hp.is_frozen()} preset=recommended items={len(plan)}"
            if args.smoke_out:
                Path(args.smoke_out).write_text(info + "\n", encoding="utf-8")
            else:
                print(info)
        finally:
            app._on_close()
        return 0

    if args.silent:
        target = Path(args.install_dir or str(default_install_dir()))
        ids = list(SETUP_PRESETS.get(args.preset, SETUP_PRESETS["recommended"]))
        res = run_setup_install(target, ids, log=print, dry_run=bool(args.dry_run))
        return 0 if res.get("ok") else 1

    app = SetupWizardApp(initial_dir=args.install_dir)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(run_setup_wizard())
