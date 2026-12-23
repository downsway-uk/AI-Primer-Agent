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
import urllib.parse
from pathlib import Path
from tkinter import filedialog, font as tkfont, scrolledtext, ttk
from typing import Callable

import hub_chat_ui as _hcui
import hub_paths as _hp

messagebox = _hcui.centered_messagebox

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
        ("cline", "Cline CLI (Embedded AI coding agent)", "~85 MB"),
        ("git", "Git / Git Bash (Portable version control)", "~55 MB"),
        ("github_cli", "GitHub CLI (gh) — GitHub repo sync & audit", "~13 MB"),
        ("portable_llm", "LocalLLM Engine (Latest llama.cpp Vulkan/CPU + DDG MCP)", "~45 MB"),
        ("nodejs", "Node.js LTS (Required by Cline & MCP tools)", "~32 MB"),
        ("thonny", "Python 3 + Thonny (Portable venv/pip runtime)", "~55 MB"),
    ]),
    ("Optional Platform & Debugging Packs", [
        ("chrome_devtools_mcp", "Chrome DevTools MCP (Headless Web/DOM inspection)", "~25 MB"),
        ("excel_cli", "Excel CLI (Excel VBA workbook automation)", "~45 MB"),
        ("mcp_debugger", "MCP Debugger (Python / JS / C# / C++ / Java)", "~25 MB"),
        ("openssh", "Portable OpenSSH (Only if Windows ssh.exe is missing)", "~5 MB"),
        ("wp_cli", "WP-CLI (WordPress CLI automation)", "~6 MB"),
        ("xampp", "XAMPP (Apache / PHP / MariaDB for WordPress & PHP)", "~155 MB"),
        ("xdebug_mcp", "Xdebug MCP (Live PHP / WordPress debugging :9003)", "~12 MB"),
    ]),
]

_LAUNCH_BAT = (
    "@echo off\r\n"
    "setlocal\r\n"
    'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0relocate_suite.ps1"\r\n'
    "exit /b 0\r\n"
)


def default_install_dir() -> Path:
    """Default root folder is wherever AI_Primer_Agent.exe (or source script) is executed from."""
    return _hp.get_app_root()


def is_downloads_or_temp_dir(path: Path) -> bool:
    """Return True if path is directly inside Downloads, Temp, or Desktop (informational tip only)."""
    low = str(Path(path).resolve()).lower()
    name = Path(path).resolve().name.lower()
    if name in ("downloads", "temp", "tmp", "desktop"):
        return True
    return "\\appdata\\local\\temp" in low


def needs_first_run_setup(app_root: Path | None = None) -> bool:
    """Return True when core tools (Python, Node, Cline) or primary LLM 1 are not yet configured."""
    import hub_db as hdb
    import hub_installer as inst

    root = Path(app_root).resolve() if app_root is not None else _hp.get_app_root()
    by_id = {str(it["id"]): it for it in inst.CATALOG}
    for req_id in ("thonny", "nodejs", "cline"):
        item = by_id.get(req_id)
        if item and not is_component_installed_portable(item, root):
            return True
    db_path = root / "Data" / "hub.db"
    if not db_path.is_file():
        return True
    try:
        slots = hdb.load_llm_slots(db_path=db_path, seed_defaults=False)
    except Exception:
        return True
    usable = [s for s in slots if bool(s.get("enabled", 1)) and str(s.get("model") or "").strip()]
    return len(usable) == 0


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
    if iid == "thonny":
        if (root / "Software" / "Thonny" / "python.exe").is_file() or (root / "Thonny" / "python.exe").is_file():
            return True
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
    try:
        if src.resolve() == dst.resolve():
            return 0
    except OSError:
        pass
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
            for cand in (app_src / "AI_Primer_Agent.exe", app_src / "Releases" / "AI_Primer_Agent.exe"):
                if cand.is_file():
                    exe_src = cand
                    break
    if exe_src is not None and exe_src.is_file() and exe_src.resolve() != exe_dst.resolve():
        shutil.copy2(exe_src, exe_dst)
        log(f"  [+] Installed {exe_dst.name} ({exe_dst.stat().st_size / 1048576:.1f} MB)")

    # 2. Extract Templates, Skills, SysAdmin & runtime MCP helper scripts
    tpl_src = next(
        (
            cand for cand in (
                bundle / "Templates",
                app_src / "Templates",
                bundle / "Projects" / "Templates",
                app_src / "Projects" / "Templates",
            )
            if cand.is_dir()
        ),
        None,
    )
    if tpl_src is not None:
        n_t = _copy_tree_non_destructive(tpl_src, dst / "Templates", overwrite=True)
        log(f"  [+] Staged Templates ({n_t} file(s))")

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
            for tgt_h in (cline_dir / helper, bin_dst / helper):
                try:
                    if src_h.resolve() != tgt_h.resolve():
                        shutil.copy2(src_h, tgt_h)
                except OSError:
                    pass

    for doc_name in ("LICENSE", "README.md", "QUICKSTART.txt"):
        doc_src = bundle / doc_name
        if not doc_src.is_file():
            doc_src = app_src / doc_name
        if doc_src.is_file() and doc_src.resolve() != (dst / doc_name).resolve():
            shutil.copy2(doc_src, dst / doc_name)

    scripts_dst = dst / "Scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for rel_cand in (
        bundle / "Scripts" / "relocate_suite.ps1",
        app_src / "Scripts" / "relocate_suite.ps1",
        bundle / "relocate_suite.ps1",
        app_src / "relocate_suite.ps1",
    ):
        if rel_cand.is_file():
            rel_tgt = scripts_dst / "relocate_suite.ps1"
            if rel_cand.resolve() != rel_tgt.resolve():
                shutil.copy2(rel_cand, rel_tgt)
            break

    (scripts_dst / "AI_Primer_Agent.bat").write_text(_LAUNCH_BAT, encoding="ascii")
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


def finalize_default_root_project(
    target_dir: Path,
    log: Callable[[str], None],
    *,
    llm1_cfg: dict | None = None,
    api_key: str = "",
) -> dict:
    """Save optional LLM 1 and initialize <target_dir> itself as the default Project (ignoring runtime folders)."""
    import hub_llm_discovery as ldisc

    dst = Path(target_dir).resolve()
    saved_slot = None
    if llm1_cfg and str(llm1_cfg.get("model") or "").strip():
        saved_slot = ldisc.configure_primary_llm_slot(dst, llm1_cfg, api_key=api_key)
        log(f"  [PASS] Configured LLM 1: {saved_slot['name']} ({saved_slot['model']})")
    pinfo = ldisc.initialize_default_root_project(dst, llm_slots=[saved_slot] if saved_slot else None)
    log(f"  [PASS] Default Project ready at {dst} (Software/, Data/, LocalLLM/ auto-ignored).")
    return {"llm1": saved_slot, "project": pinfo}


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


_CLOUD_PROVIDERS: dict[str, tuple[str, str, str]] = {
    "Google Gemini": ("gemini", "", "gemini-2.5-flash"),
    "OpenAI": ("openai", "https://api.openai.com/v1", "gpt-4.1-mini"),
    "Anthropic": ("anthropic", "https://api.anthropic.com/v1", "claude-sonnet-4-20250514"),
    "OpenRouter": ("openai", "https://openrouter.ai/api/v1", "qwen/qwen3-32b"),
    "Groq": ("openai", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "DeepSeek": ("openai", "https://api.deepseek.com/v1", "deepseek-chat"),
    "Mistral": ("openai", "https://api.mistral.ai/v1", "mistral-large-latest"),
}

SETUP_COMPLETE_IN_PLACE_RC = 100


class SetupWizardApp(tk.Tk):
    """Built-in First-Run Setup Wizard inside AI_Primer_Agent.exe (Core Components + Auto-Detect / Deploy LLM 1)."""

    def __init__(self, *, initial_dir: str = "", start_hidden: bool = False) -> None:
        super().__init__()
        self._start_hidden = bool(start_hidden)
        self._closing = False
        self._busy = False
        self._cancel_ev = threading.Event()
        self._q: queue.Queue[tuple[str, object]] = queue.Queue()
        self._poll_job: str | None = None
        self._last_result: dict | None = None
        self.launch_in_place = False
        self._detected_servers: list[dict] = []
        self._hf_results: list[dict] = []
        self._local_models_map: dict[str, dict] = {}

        if start_hidden:
            self.withdraw()
        self.title("AI Primer Agent — First-Run Setup")
        self.configure(bg=UI_BG)
        self.option_add("*Background", UI_BG)
        self.option_add("*Foreground", "#000000")
        style = ttk.Style(self)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except tk.TclError:
            pass
        for elem in (".", "TFrame", "TLabelframe", "TLabelframe.Label", "TLabel", "TCheckbutton", "TRadiobutton"):
            try:
                style.configure(elem, background=UI_BG, foreground="#000000")
            except tk.TclError:
                pass
        try:
            style.configure("SetupStep.TLabelframe", background=UI_BG, bordercolor="#666666", relief="groove")
            style.configure(
                "SetupStep.TLabelframe.Label",
                background=UI_BG, foreground="#0f172a", font=("Segoe UI", 11, "bold"),
            )
            style.configure("SetupSub.TLabelframe", background=UI_BG)
            style.configure(
                "SetupSub.TLabelframe.Label",
                background=UI_BG, foreground="#1f2937", font=("Segoe UI", 9, "bold"),
            )
        except tk.TclError:
            pass

        self.dir_var = tk.StringVar(value=initial_dir or str(default_install_dir()))
        self.dir_tip_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Step 1: Install Core Tools, then Step 2: Configure your primary AI model (LLM 1).")
        self._chk_vars: dict[str, tk.BooleanVar] = {}
        self._state_lbls: dict[str, tk.Label] = {}

        # Step 2 (LLM 1) state
        self.llm_mode_var = tk.StringVar(value="existing")
        self.det_srv_var = tk.StringVar(value="")
        self.custom_url_var = tk.StringVar(value="")
        self.existing_model_var = tk.StringVar(value="")
        self.llm_detect_status_var = tk.StringVar(value="Scanning localhost & LAN for running LLM servers...")
        self.hw_info_var = tk.StringVar(value="Detecting PC memory & GPU...")
        self.local_model_var = tk.StringVar(value="")
        self.hf_query_var = tk.StringVar(value="")
        self.custom_gguf_url_var = tk.StringVar(value="")
        self.cloud_prov_var = tk.StringVar(value="Google Gemini")
        self.cloud_key_var = tk.StringVar(value="")
        self.cloud_model_var = tk.StringVar(value="gemini-2.5-flash")
        self.llm_verify_var = tk.StringVar(value="")

        self._build_ui()
        self.apply_preset("core")
        self._refresh_installed_states()
        self._refresh_dir_tip()
        self._sync_llm_mode_ui()
        self.dir_var.trace_add("write", lambda *_a: (self._refresh_installed_states(), self._refresh_dir_tip()))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._apply_fit_minsize()
        self._poll_job = self.after(100, self._poll_queue)
        if not self._start_hidden:
            self.after(150, self._start_llm_discovery)
            self.after(200, self._load_hardware_and_local_models)

    def _make_btn(self, parent, text: str, command, *, width: int = 16, state: str = "normal") -> tk.Button:
        return tk.Button(
            parent, text=text, command=command, width=width, state=state,
            font=("Segoe UI", 9, "bold"), bg=BTN_BG, fg=BTN_FG, activebackground=BTN_ACT,
            relief="raised", bd=1, cursor="hand2", padx=8, pady=3,
        )

    def _build_ui(self) -> None:
        hdr = tk.Frame(self, bg=UI_HDR_BG, bd=1, relief="groove", padx=12, pady=8)
        hdr.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(
            hdr, text="AI Primer Agent — First-Run Setup",
            bg=UI_HDR_BG, fg="#000000", font=("Segoe UI", 12, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            hdr,
            text="Downloads required open-source tools into this folder, configures your primary AI model (LLM 1), and sets this folder as your default Project.",
            bg=UI_HDR_BG, fg="#333333", font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=(2, 0))

        # Scrollable main container (sized cleanly to show all controls without scrolling on normal displays)
        sc_wrap = ttk.Frame(self)
        sc_wrap.pack(fill="both", expand=True, padx=10, pady=(2, 4))
        cv = tk.Canvas(sc_wrap, bg=UI_BG, highlightthickness=0)
        sb = ttk.Scrollbar(sc_wrap, orient="vertical", command=cv.yview)
        body = ttk.Frame(cv)
        self._scroll_cv = cv
        self._scroll_body = body
        self._hdr_frame = hdr
        wid = cv.create_window((0, 0), window=body, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        body.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(wid, width=e.width))

        # Step 1: Folder & Core Components
        s1 = ttk.LabelFrame(body, text="  Step 1 — Portable Folder & Core Components  ", style="SetupStep.TLabelframe", padding=(8, 6))
        s1.pack(fill="x", pady=(0, 8))
        top = ttk.Frame(s1)
        top.pack(fill="x", pady=(0, 2))
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="App & Default Project Folder:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(top, textvariable=self.dir_var).grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self._make_btn(top, "Browse...", self._browse_dir, width=10).grid(row=0, column=2, sticky="e")
        tk.Label(s1, textvariable=self.dir_tip_var, bg=UI_BG, fg="#b45309", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

        pbar = ttk.Frame(s1)
        pbar.pack(fill="x", pady=(0, 4))
        ttk.Label(pbar, text="Presets:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 8))
        self._make_btn(pbar, "Core Tools (Recommended)", lambda: self.apply_preset("core"), width=24).pack(side="left", padx=(0, 6))
        self._make_btn(pbar, "Core + LocalLLM", lambda: self.apply_preset("recommended"), width=18).pack(side="left", padx=(0, 6))
        self._make_btn(pbar, "Full Stack (All)", lambda: self.apply_preset("full"), width=15).pack(side="left")

        comp_grid = ttk.Frame(s1)
        comp_grid.pack(fill="x")
        comp_grid.columnconfigure(0, weight=1)
        comp_grid.columnconfigure(1, weight=1)
        for g_idx, (g_title, items) in enumerate(SETUP_GROUPS):
            lf = ttk.LabelFrame(comp_grid, text=g_title, style="SetupSub.TLabelframe", padding=(6, 4))
            lf.grid(row=0, column=g_idx, sticky="nsew", padx=(0 if g_idx == 0 else 6, 0))
            lf.columnconfigure(0, weight=1)
            for row_i, (cid, label, sz_hint) in enumerate(sorted(items, key=lambda x: x[1].lower())):
                var = tk.BooleanVar(value=False)
                self._chk_vars[cid] = var
                ttk.Checkbutton(lf, text=f"{label} ({sz_hint})", variable=var).grid(row=row_i, column=0, sticky="w", pady=1)
                slbl = tk.Label(lf, text="Pending", bg=UI_BG, fg="#555555", font=("Segoe UI", 8, "bold"), width=12, anchor="e")
                slbl.grid(row=row_i, column=1, sticky="e", padx=(4, 2))
                self._state_lbls[cid] = slbl

        s1_act = ttk.Frame(s1)
        s1_act.pack(fill="x", pady=(6, 0))
        self.install_btn = self._make_btn(s1_act, "1. Install / Update Core Tools", self._start_install, width=26)
        self.install_btn.pack(side="left", padx=(0, 6))
        self.cancel_btn = self._make_btn(s1_act, "Cancel", self._cancel_install, width=10, state="disabled")
        self.cancel_btn.pack(side="left")

        # Step 2: Required Primary AI Model (LLM 1)
        s2 = ttk.LabelFrame(body, text="  Step 2 — Configure Primary AI Model (LLM 1 — Required)  ", style="SetupStep.TLabelframe", padding=(8, 6))
        s2.pack(fill="x", pady=(0, 6))
        mrow = ttk.Frame(s2)
        mrow.pack(fill="x", pady=(0, 4))
        ttk.Radiobutton(mrow, text="Existing Localhost / LAN Server", variable=self.llm_mode_var, value="existing", command=self._sync_llm_mode_ui).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Deploy LocalLLM & Download Model", variable=self.llm_mode_var, value="local_llm", command=self._sync_llm_mode_ui).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Cloud AI Provider (API Key)", variable=self.llm_mode_var, value="cloud", command=self._sync_llm_mode_ui).pack(side="left")

        # 2a. Existing Localhost / LAN pane
        self._llm_existing_f = ttk.Frame(s2)
        self._llm_existing_f.columnconfigure(1, weight=1)
        det_r = ttk.Frame(self._llm_existing_f)
        det_r.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        tk.Label(det_r, textvariable=self.llm_detect_status_var, bg=UI_BG, fg="#1d4ed8", font=("Segoe UI", 8, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        self._make_btn(det_r, "Rescan Local / LAN", self._start_llm_discovery, width=18).pack(side="right")
        ttk.Label(self._llm_existing_f, text="Detected Server:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        self.det_srv_cb = ttk.Combobox(self._llm_existing_f, textvariable=self.det_srv_var, values=[], state="readonly")
        self.det_srv_cb.grid(row=1, column=1, columnspan=2, sticky="ew", pady=2)
        self.det_srv_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_detected_server_selected())
        ttk.Label(self._llm_existing_f, text="Or Server URL:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_existing_f, textvariable=self.custom_url_var).grid(row=2, column=1, sticky="ew", padx=(0, 6), pady=2)
        self._make_btn(self._llm_existing_f, "Test & Load Models", self._test_custom_endpoint, width=18).grid(row=2, column=2, sticky="e", pady=2)
        ttk.Label(self._llm_existing_f, text="Model Name *:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", padx=(0, 6), pady=2)
        self.existing_model_cb = ttk.Combobox(self._llm_existing_f, textvariable=self.existing_model_var, values=[])
        self.existing_model_cb.grid(row=3, column=1, columnspan=2, sticky="ew", pady=2)

        # 2b. Deploy LocalLLM & Download Model pane (live hardware-matched recommendations + full user choice)
        self._llm_local_f = ttk.Frame(s2)
        self._llm_local_f.columnconfigure(1, weight=1)
        self._detected_hw: dict = {}
        hw_row = ttk.Frame(self._llm_local_f)
        hw_row.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        tk.Label(hw_row, textvariable=self.hw_info_var, bg=UI_BG, fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        self._make_btn(hw_row, "\u21bb Refresh Live", self._load_hardware_and_local_models, width=14).pack(side="right")
        ttk.Label(self._llm_local_f, text="Recommended Model:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        self.local_model_cb = ttk.Combobox(self._llm_local_f, textvariable=self.local_model_var, values=[], state="readonly")
        self.local_model_cb.grid(row=1, column=1, columnspan=2, sticky="ew", pady=2)
        ttk.Label(self._llm_local_f, text="Search Hugging Face:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_local_f, textvariable=self.hf_query_var).grid(row=2, column=1, sticky="ew", padx=(0, 6), pady=2)
        self._make_btn(self._llm_local_f, "Search HF", self._search_hf_models, width=14).grid(row=2, column=2, sticky="e", pady=2)
        ttk.Label(self._llm_local_f, text="Or URL / Local .gguf:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_local_f, textvariable=self.custom_gguf_url_var).grid(row=3, column=1, sticky="ew", padx=(0, 6), pady=2)
        act_row = ttk.Frame(self._llm_local_f)
        act_row.grid(row=3, column=2, sticky="e", pady=2)
        self.browse_gguf_btn = self._make_btn(act_row, "Browse Local...", self._browse_local_gguf, width=13)
        self.browse_gguf_btn.pack(side="left", padx=(0, 4))
        self.deploy_local_btn = self._make_btn(act_row, "Deploy LocalLLM & Download", self._deploy_local_llm_and_model, width=24)
        self.deploy_local_btn.pack(side="left")

        # 2c. Cloud AI Provider pane
        self._llm_cloud_f = ttk.Frame(s2)
        self._llm_cloud_f.columnconfigure(1, weight=1)
        ttk.Label(self._llm_cloud_f, text="Cloud Provider:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        cp_cb = ttk.Combobox(self._llm_cloud_f, textvariable=self.cloud_prov_var, values=list(_CLOUD_PROVIDERS.keys()), state="readonly")
        cp_cb.grid(row=0, column=1, sticky="ew", pady=2)
        cp_cb.bind("<<ComboboxSelected>>", lambda _e: self.cloud_model_var.set(_CLOUD_PROVIDERS.get(self.cloud_prov_var.get(), ("openai", "", ""))[2]))
        ttk.Label(self._llm_cloud_f, text="API Key (DPAPI) *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_cloud_f, textvariable=self.cloud_key_var, show="*").grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Label(self._llm_cloud_f, text="Model Name *:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_cloud_f, textvariable=self.cloud_model_var).grid(row=2, column=1, sticky="ew", pady=2)

        tk.Label(s2, textvariable=self.llm_verify_var, bg=UI_BG, fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(4, 0))
        tk.Label(
            s2,
            text="Tip: You can add LLM 2, LLM 3, and additional models anytime later from the main Console.",
            bg=UI_BG, fg="#555555", font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x")

        # Progress + log
        self._prog_f = ttk.Frame(self)
        self._prog_f.pack(fill="x", padx=10, pady=(0, 4))
        self.progress = ttk.Progressbar(self._prog_f, mode="determinate", maximum=100)
        self.progress.pack(fill="x")
        ttk.Label(self._prog_f, textvariable=self.status_var, font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))

        self.log_box = scrolledtext.ScrolledText(
            self, height=7, bg=UI_CARD_BG, fg="#000000", font=("Consolas", 8), state="disabled", wrap="word",
        )
        self.log_box.pack(fill="x", padx=10, pady=(0, 4))

        self._disc_lbl = tk.Label(
            self,
            text='MIT License (Free & Open Source) — Provided "AS IS" without warranty or liability to the fullest extent permitted by law. Review all AI-generated actions & keep backups.',
            bg=UI_BG, fg="#444444", font=("Segoe UI", 8), anchor="w", justify="left", wraplength=1040,
        )
        self._disc_lbl.pack(fill="x", padx=10, pady=(0, 4))

        self._btns_f = ttk.Frame(self)
        self._btns_f.pack(fill="x", padx=10, pady=(0, 8))
        self.launch_btn = self._make_btn(self._btns_f, "Save LLM 1 & Launch AI Primer Agent", self._save_and_launch, width=32)
        self.launch_btn.pack(side="left")
        self._make_btn(self._btns_f, "Close", self._on_close, width=10).pack(side="right")

    def _apply_fit_minsize(self) -> None:
        """Compute & apply minimum window size large enough to display all controls cleanly without clipping."""
        self.update_idletasks()
        max_body_w = self._scroll_body.winfo_reqwidth()
        max_body_h = self._scroll_body.winfo_reqheight()
        orig_mode = self.llm_mode_var.get()
        for m in ("existing", "local_llm", "cloud"):
            self.llm_mode_var.set(m)
            self._sync_llm_mode_ui()
            self.update_idletasks()
            max_body_w = max(max_body_w, self._scroll_body.winfo_reqwidth())
            max_body_h = max(max_body_h, self._scroll_body.winfo_reqheight())
        self.llm_mode_var.set(orig_mode)
        self._sync_llm_mode_ui()
        self.update_idletasks()

        chrome_h = (
            self._hdr_frame.winfo_reqheight()
            + self._prog_f.winfo_reqheight()
            + self.log_box.winfo_reqheight()
            + self._disc_lbl.winfo_reqheight()
            + self._btns_f.winfo_reqheight()
            + 56
        )
        needed_w = max(1060, max_body_w + 48)
        needed_h = max(780, max_body_h + chrome_h)
        try:
            scr_w = max(800, int(self.winfo_screenwidth() or 1920) - 40)
            scr_h = max(640, int(self.winfo_screenheight() or 1080) - 70)
        except Exception:
            scr_w, scr_h = 1880, 1010
        fit_w = min(needed_w, scr_w)
        fit_h = min(needed_h, scr_h)
        self._scroll_cv.configure(height=min(max_body_h + 8, max(260, fit_h - chrome_h)))
        self._fit_minsize = (fit_w, fit_h)
        self.minsize(fit_w, fit_h)
        self.geometry(f"{fit_w}x{fit_h}")

    def _refresh_dir_tip(self) -> None:
        raw = self.dir_var.get().strip()
        if raw and is_downloads_or_temp_dir(Path(raw)):
            self.dir_tip_var.set("Tip: You are running from Downloads / Desktop / Temp. You can stay here or click Browse to pick a dedicated folder.")
        else:
            self.dir_tip_var.set("")

    def _sync_llm_mode_ui(self) -> None:
        mode = self.llm_mode_var.get()
        for f in (self._llm_existing_f, self._llm_local_f, self._llm_cloud_f):
            f.pack_forget()
        if mode == "local_llm":
            self._llm_local_f.pack(fill="x", pady=(2, 2))
        elif mode == "cloud":
            self._llm_cloud_f.pack(fill="x", pady=(2, 2))
        else:
            self._llm_existing_f.pack(fill="x", pady=(2, 2))

    def _start_llm_discovery(self) -> None:
        self.llm_detect_status_var.set("Scanning localhost & LAN for running LLM servers...")

        def _scan():
            try:
                import hub_llm_discovery as ldisc
                found = ldisc.discover_llm_servers(timeout=0.5, include_lan=True)
            except Exception:
                found = []
            self._q.put(("llm_discovered", found))

        threading.Thread(target=_scan, daemon=True).start()

    def _on_detected_server_selected(self) -> None:
        sel = self.det_srv_var.get().strip()
        srv = next((s for s in self._detected_servers if f"{s['name']} — {s['base_url']}" == sel), None)
        if not srv:
            return
        self.custom_url_var.set(srv["base_url"])
        models = list(srv.get("models") or [])
        self.existing_model_cb.configure(values=models)
        if models:
            self.existing_model_var.set(models[0])
            self.llm_verify_var.set(f"Ready: {srv['name']} ({len(models)} model(s) available).")
        else:
            self.llm_verify_var.set(f"Server detected at {srv['base_url']} — enter or select a model name.")

    def _test_custom_endpoint(self) -> None:
        url = self.custom_url_var.get().strip()
        if not url:
            self.llm_verify_var.set("Enter a localhost or LAN Server URL first (e.g. http://192.168.0.16:11434/v1).")
            return
        self.llm_verify_var.set(f"Testing {url}...")

        def _probe():
            import hub_llm_discovery as ldisc
            res = ldisc.probe_custom_llm_endpoint(url, provider="openai")
            self._q.put(("endpoint_tested", res))

        threading.Thread(target=_probe, daemon=True).start()

    def _browse_local_gguf(self) -> None:
        picked = filedialog.askopenfilename(
            parent=self,
            title="Select Local GGUF Model File",
            filetypes=[("GGUF Models", "*.gguf"), ("All Files", "*.*")],
        )
        if picked:
            self.custom_gguf_url_var.set(picked)
            self.llm_verify_var.set(f"Selected local model: {Path(picked).name} — click Deploy LocalLLM & Download to activate.")

    def _load_hardware_and_local_models(self) -> None:
        self.hw_info_var.set("Detecting hardware & discovering best live GGUF models from Hugging Face...")

        def _hw():
            try:
                import hub_portable_llm as pllm
                tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
                hw = pllm.detect_host_hardware(tdir)
                downloaded = pllm.list_downloaded_models(tdir)
                tier_info, recs, used_live = pllm.discover_recommended_models_for_hardware(
                    hw, limit=8, allow_network=(not self._start_hidden),
                )
                self._q.put(("hw_loaded", (hw, tier_info, recs, downloaded, used_live)))
            except Exception as ex:
                self._q.put(("hw_loaded", ({}, {}, [], [], False)))
                self._q.put(("log", f"[INFO] Hardware probe note: {ex}"))

        threading.Thread(target=_hw, daemon=True).start()

    def _search_hf_models(self) -> None:
        q = self.hf_query_var.get().strip()
        if not q:
            self.llm_verify_var.set("Enter any Hugging Face search term or 'owner/repo' (e.g. gemma-4, devstral, or unsloth/Qwen3.8-27B-GGUF).")
            return
        self.llm_verify_var.set(f"Searching Hugging Face for '{q}' GGUF models...")

        def _go():
            try:
                import hub_portable_llm as pllm
                rows = pllm.search_huggingface_gguf_models(
                    q, hw=(self._detected_hw or None), limit=12, include_oversized=True, max_quants_per_repo=3,
                )
            except Exception as ex:
                rows = []
                self._q.put(("log", f"[WARN] Hugging Face search error: {ex}"))
            self._q.put(("hf_results", rows))

        threading.Thread(target=_go, daemon=True).start()

    def _deploy_local_llm_and_model(self) -> None:
        if self._busy:
            return
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
        custom_url = self.custom_gguf_url_var.get().strip()
        sel_label = self.local_model_var.get().strip()
        chosen = self._local_models_map.get(sel_label)
        if not custom_url and not chosen:
            messagebox.showwarning("Model Required", "Select a recommended/Hugging Face model or paste a direct .gguf URL.", parent=self)
            return
        self._busy = True
        self.deploy_local_btn.configure(state="disabled")
        self.install_btn.configure(state="disabled")
        self.status_var.set("Deploying LocalLLM engine and downloading model...")
        self.progress.configure(value=5)

        def _worker():
            import hub_installer as inst
            import hub_portable_llm as pllm

            log_fn = lambda m: self._q.put(("log", str(m)))
            try:
                stage_core_suite_files(tdir, log_fn)
                by_id = {str(it["id"]): it for it in inst.CATALOG}
                for req_id in ("thonny", "portable_llm"):
                    it = by_id.get(req_id)
                    if it and not is_component_installed_portable(it, tdir):
                        log_fn(f"[*] Installing {it['name']}...")
                        inst.install_item(it, "portable", tdir, log_fn)
                if custom_url:
                    entry = pllm.resolve_user_gguf_input(custom_url, hw=(self._detected_hw or None))
                    if entry.get("source") == "local_file":
                        log_fn(f"[*] Importing local model {entry['filename']}...")
                        imp_p = pllm.import_local_gguf_model(entry["local_path"], tdir)
                        fname = str(imp_p.relative_to(pllm.models_dir(tdir))).replace("\\", "/")
                        entry["filename"] = fname
                        entry["_downloaded"] = True
                    else:
                        fname = str(entry.get("filename") or "model.gguf")
                elif chosen and chosen.get("_downloaded"):
                    fname = str(chosen["filename"])
                    entry = chosen
                else:
                    entry = dict(chosen or {})
                    fname = str(entry.get("filename") or "model.gguf")
                if (not entry.get("_downloaded")) and (not (pllm.models_dir(tdir) / fname).is_file()):
                    sh_n = len(entry.get("shard_files") or [])
                    log_fn(f"[*] Downloading model {fname}" + (f" ({sh_n} shards, {entry.get('size_gb', 0):.1f} GB total)..." if sh_n > 1 else "..."))
                    pllm.download_gguf_model(
                        tdir, entry, log=log_fn,
                        progress=lambda pct: self._q.put(("progress", max(5, min(99, int(pct))))),
                    )
                pllm.set_active_model(tdir, fname, alias=Path(fname).stem)
                self._q.put(("local_model_deployed", (True, fname, f"LocalLLM ready with {fname}.")))
            except Exception as ex:
                log_fn(f"[ERROR] LocalLLM deployment failed: {ex}")
                self._q.put(("local_model_deployed", (False, "", str(ex))))

        threading.Thread(target=_worker, daemon=True).start()

    def build_llm1_config(self) -> tuple[dict | None, str, str]:
        """Validate & return (slot1_cfg, api_key, error_message) for the chosen LLM 1 mode."""
        mode = self.llm_mode_var.get()
        if mode == "existing":
            url = self.custom_url_var.get().strip()
            mdl = self.existing_model_var.get().strip()
            if not url:
                return None, "", "Select a detected server or enter an existing LLM Server URL."
            if not mdl:
                return None, "", "Select or enter a Model Name for LLM 1."
            import hub_llm_discovery as ldisc
            norm = ldisc.normalize_openai_base_url(url)
            parsed = urllib.parse.urlparse(norm)
            host = (parsed.hostname or "").lower()
            is_loc = host in ("127.0.0.1", "localhost", "::1")
            tier = "Local" if is_loc else "LAN"
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            return {
                "name": f"{'Local' if is_loc else f'LAN ({host})'} LLM (:{port})",
                "tier": tier, "provider": "openai", "base_url": norm, "model": mdl,
            }, "", ""
        if mode == "local_llm":
            tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
            import hub_portable_llm as pllm
            dl = pllm.list_downloaded_models(tdir)
            sel = self._local_models_map.get(self.local_model_var.get().strip())
            fname = str((sel or {}).get("filename") or (dl[0]["filename"] if dl else ""))
            if not fname or not (pllm.models_dir(tdir) / fname).is_file():
                return None, "", "Click 'Deploy LocalLLM & Download' first so a local GGUF model is ready for LLM 1."
            stem = Path(fname).stem
            return {
                "name": "Local llama.cpp (:8080)",
                "tier": "Local", "provider": "openai", "base_url": "http://127.0.0.1:8080/v1", "model": stem,
            }, "", ""
        # Cloud mode
        prov_lbl = self.cloud_prov_var.get().strip() or "Google Gemini"
        prov_id, base_u, def_m = _CLOUD_PROVIDERS.get(prov_lbl, ("openai", "", ""))
        key = self.cloud_key_var.get().strip()
        mdl = self.cloud_model_var.get().strip() or def_m
        if not key:
            return None, "", f"Enter your {prov_lbl} API Key (stored encrypted locally in Windows DPAPI)."
        if not mdl:
            return None, "", f"Enter a model name for {prov_lbl}."
        return {
            "name": f"Cloud ({prov_lbl})",
            "tier": "Cloud", "provider": prov_id, "base_url": base_u, "model": mdl, "context_window": 1000000,
        }, key, ""

    def apply_preset(self, preset_name: str) -> None:
        chosen = set(SETUP_PRESETS.get(preset_name, SETUP_PRESETS["core"]))
        if preset_name == "full" and IS_WINDOWS and Path(r"C:\Windows\System32\OpenSSH\ssh.exe").is_file():
            chosen.discard("openssh")
        for cid, var in self._chk_vars.items():
            var.set(cid in chosen)

    def get_selected_ids(self) -> list[str]:
        return [cid for cid, var in self._chk_vars.items() if bool(var.get())]

    def _browse_dir(self) -> None:
        chosen = filedialog.askdirectory(title="Select Portable App & Project Folder", initialdir=self.dir_var.get() or None, parent=self)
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
            messagebox.showwarning("Folder Required", "Please choose a folder first.", parent=self)
            return
        sel = self.get_selected_ids()
        plan = resolve_install_plan(sel)
        self._busy = True
        self._cancel_ev.clear()
        self.install_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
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
                    Path(tdir_str), sel,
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

    def _save_and_launch(self) -> None:
        if self._busy:
            return
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
        # Ensure core tools are installed first
        import hub_installer as inst
        by_id = {str(it["id"]): it for it in inst.CATALOG}
        missing_core = [cid for cid in ("thonny", "nodejs", "cline") if cid in by_id and not is_component_installed_portable(by_id[cid], tdir)]
        if missing_core:
            messagebox.showwarning(
                "Core Tools Required",
                f"Please run Step 1 ('Install / Update Core Tools') first — missing: {', '.join(missing_core)}.",
                parent=self,
            )
            return
        slot_cfg, api_key, err = self.build_llm1_config()
        if err or not slot_cfg:
            messagebox.showwarning("LLM 1 Required", err or "Configure LLM 1 before launching.", parent=self)
            return
        try:
            stage_core_suite_files(tdir, self._append_log)
            finalize_default_root_project(tdir, self._append_log, llm1_cfg=slot_cfg, api_key=api_key)
            finalize_portable_mcp_wiring(tdir, self._append_log)
        except Exception as ex:
            messagebox.showerror("Setup Error", f"Could not finalize setup:\n\n{ex}", parent=self)
            return
        if tdir == _hp.get_app_root().resolve():
            self.launch_in_place = True
            self._on_close()
            return
        exe = tdir / "AI_Primer_Agent.exe"
        if exe.is_file():
            try:
                with _hp.isolated_child_dll_dir():
                    subprocess.Popen([str(exe)], cwd=str(tdir), env=_hp.clean_subprocess_env(), close_fds=True)
                self._on_close()
            except Exception as ex:
                messagebox.showerror("Launch Failed", str(ex), parent=self)
        else:
            self.launch_in_place = True
            self._on_close()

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
                elif kind == "llm_discovered":
                    self._detected_servers = list(payload or [])  # type: ignore[arg-type]
                    labels = [f"{s['name']} — {s['base_url']}" for s in self._detected_servers]
                    self.det_srv_cb.configure(values=labels)
                    if labels:
                        self.llm_detect_status_var.set(f"Found {len(labels)} running LLM server(s) on Localhost / LAN.")
                        if not self.det_srv_var.get():
                            self.det_srv_var.set(labels[0])
                            self._on_detected_server_selected()
                    else:
                        self.llm_detect_status_var.set("No running Localhost/LAN LLM servers detected — enter a URL, deploy LocalLLM, or use Cloud.")
                elif kind == "endpoint_tested":
                    res = dict(payload or {})  # type: ignore[arg-type]
                    self.llm_verify_var.set(str(res.get("detail") or ""))
                    if res.get("ok"):
                        self.custom_url_var.set(str(res.get("base_url") or self.custom_url_var.get()))
                        mdls = list(res.get("models") or [])
                        self.existing_model_cb.configure(values=mdls)
                        if mdls and not self.existing_model_var.get().strip():
                            self.existing_model_var.set(mdls[0])
                elif kind == "hw_loaded":
                    hw, tier_info, recs, downloaded, used_live = payload  # type: ignore[misc]
                    self._detected_hw = dict(hw) if isinstance(hw, dict) else {}
                    ram = float(hw.get("ram_total_gb") or hw.get("ram_gb") or 0) if isinstance(hw, dict) else 0.0
                    gpu = str(hw.get("gpu_name") or "CPU") if isinstance(hw, dict) else "CPU"
                    vram = float(hw.get("vram_total_gb") or hw.get("vram_gb") or 0) if isinstance(hw, dict) else 0.0
                    tier_lbl = str(tier_info.get("tier") or "") if isinstance(tier_info, dict) else ""
                    src_tag = "Live Hugging Face recommendations" if used_live else "Offline fallback list (search HF or browse local .gguf anytime)"
                    self.hw_info_var.set(
                        f"Hardware: {ram:.0f} GB RAM | {gpu}"
                        + (f" ({vram:.0f} GB VRAM)" if vram else "")
                        + (f" [{tier_lbl}]" if tier_lbl else "")
                        + f" — {src_tag}"
                    )
                    self._local_models_map.clear()
                    opts, self._local_models_map = build_deduped_model_dropdown_items(recs or [], downloaded or [])
                    self.local_model_cb.configure(values=opts)
                    if opts and (not self.local_model_var.get() or self.local_model_var.get() not in opts):
                        self.local_model_var.set(opts[0])
                elif kind == "hf_results":
                    rows = list(payload or [])  # type: ignore[arg-type]
                    if rows:
                        opts = list(self.local_model_cb["values"])
                        first_new = ""
                        for r in rows:
                            r_repo = str(r.get("repo") or r.get("repo_id") or "").strip()
                            r_fn = Path(str(r.get("filename") or "")).name
                            fit_s = f" \u2014 {r['fit_label']}" if r.get("fit_label") else ""
                            lbl = f"[HF] {r_repo}: {r_fn} ({r.get('size_gb', 0):.1f} GB){fit_s}"
                            if lbl not in self._local_models_map:
                                opts.insert(0, lbl)
                                self._local_models_map[lbl] = dict(r)
                            if not first_new:
                                first_new = lbl
                        self.local_model_cb.configure(values=opts)
                        self.local_model_var.set(first_new or opts[0])
                        self.llm_verify_var.set(f"Found {len(rows)} GGUF model(s) on Hugging Face — pick any option above or deploy directly.")
                    else:
                        self.llm_verify_var.set("No matching GGUF models found on Hugging Face (try an exact 'owner/repo' or paste a direct .gguf URL).")
                elif kind == "local_model_deployed":
                    ok_m, fname_m, msg_m = payload  # type: ignore[misc]
                    self._busy = False
                    self.deploy_local_btn.configure(state="normal")
                    self.install_btn.configure(state="normal")
                    self.progress.configure(value=100 if ok_m else 0)
                    self.llm_verify_var.set(str(msg_m))
                    self.status_var.set(str(msg_m))
                    if ok_m and fname_m:
                        lbl = f"[Downloaded] {fname_m}"
                        self._local_models_map[lbl] = {"filename": fname_m, "_downloaded": True}
                        opts = [lbl] + [x for x in list(self.local_model_cb["values"]) if x != lbl]
                        self.local_model_cb.configure(values=opts)
                        self.local_model_var.set(lbl)
                elif kind == "done":
                    self._busy = False
                    self._last_result = dict(payload) if isinstance(payload, dict) else {}
                    self.progress.configure(value=100)
                    self.install_btn.configure(state="normal", text="1. Re-Check / Add Tools")
                    self.cancel_btn.configure(state="disabled")
                    self.status_var.set(str(self._last_result.get("summary") or "Core tools ready. Complete Step 2 (LLM 1) and click Save & Launch."))
                    self._refresh_installed_states()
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
        if not self.launch_in_place:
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


def _model_family_key(entry: dict) -> str:
    """Return a normalized model-family key so downloaded & live HF entries for the same model deduplicate cleanly."""
    import re as _re
    repo = str(entry.get("repo") or entry.get("repo_id") or "").strip().lower()
    fn = str(entry.get("filename") or "").replace("\\", "/").strip()
    if repo:
        base = repo.rsplit("/", 1)[-1]
    elif "/" in fn:
        folder = fn.split("/", 1)[0].lower()
        base = folder.split("_", 1)[-1] if "_" in folder else folder
    else:
        base = Path(fn or str(entry.get("alias") or entry.get("name") or "")).stem.lower()
    base = _re.sub(r"(?i)-gguf$", "", base)
    base = _re.sub(r"(?i)-\d{5}-of-\d{5}$", "", base)
    base = _re.sub(r"(?i)[-_](?:ud[-_])?(?:iq[1-4]_[a-z0-9]+|q[2-8]_[a-z0-9_]+|bf16|f16).*$", "", base)
    return _re.sub(r"[^a-z0-9]+", "", base)


def build_deduped_model_dropdown_items(
    recs: list[dict], downloaded: list[dict],
) -> tuple[list[str], dict[str, dict]]:
    """Build a deduplicated Recommended/Downloaded dropdown list (never lists the same model twice)."""
    opts: list[str] = []
    mapping: dict[str, dict] = {}
    dl_by_key: dict[str, dict] = {}
    for d in (downloaded or []):
        k = _model_family_key(d)
        if k and k not in dl_by_key:
            dl_by_key[k] = dict(d, _downloaded=True)

    seen_keys: set[str] = set()
    used_dl_keys: set[str] = set()
    for r in (recs or []):
        k = _model_family_key(r)
        if k and k in seen_keys:
            continue
        if k:
            seen_keys.add(k)
        star = "\u2605 Best Match \u00b7 " if r.get("best_match") else ""
        fit_t = r.get("fit_label") or r.get("badge") or "Fits"
        dl_hit = dl_by_key.get(k) if k else None
        if dl_hit is not None:
            used_dl_keys.add(k)
            lbl = f"{star}[Downloaded] {r.get('name', dl_hit.get('filename', ''))} ({float(dl_hit.get('size_gb') or r.get('size_gb') or 0):.1f} GB) \u2014 {fit_t}"
            entry = dict(dl_hit, _downloaded=True)
        else:
            lbl = f"{star}{r.get('name', r.get('filename', ''))} ({float(r.get('size_gb') or 0):.1f} GB) \u2014 {fit_t}"
            entry = dict(r)
        if lbl not in mapping:
            opts.append(lbl)
            mapping[lbl] = entry

    for d in (downloaded or []):
        k = _model_family_key(d)
        if k and (k in used_dl_keys or k in seen_keys):
            continue
        if k:
            seen_keys.add(k)
        lbl = f"[Downloaded] {d['filename']} ({float(d.get('size_gb') or 0):.1f} GB)"
        if lbl not in mapping:
            opts.append(lbl)
            mapping[lbl] = dict(d, _downloaded=True)
    return opts, mapping


class LocalLLMModelPickerFrame(ttk.LabelFrame):
    """Reusable hardware-adaptive LocalLLM Model Picker (same UX as First-Run Setup) for LLM Setup & OOM recovery."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        app_root: Path,
        on_model_ready: Callable[[str, str], None] | None = None,
        allow_network: bool = True,
    ) -> None:
        super().__init__(parent, text="Bundled LocalLLM — Hardware-Matched Model Picker (Hugging Face / Local .gguf)", padding=6)
        self._root = Path(app_root)
        self._on_model_ready = on_model_ready or (lambda _alias, _fname: None)
        self._allow_network = bool(allow_network)
        self._detected_hw: dict = {}
        self._models_map: dict[str, dict] = {}
        self._busy = False
        self._q: queue.Queue = queue.Queue()

        self.columnconfigure(1, weight=1)
        self.hw_info_var = tk.StringVar(value="Detecting hardware & discovering best live models from Hugging Face...")
        self.gpu_var = tk.StringVar(value="")
        self._gpu_opts_map: dict[str, dict] = {}
        self.model_var = tk.StringVar(value="")
        self.hf_q_var = tk.StringVar(value="")
        self.url_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Select a hardware-matched model, search Hugging Face, or browse a local .gguf.")

        hw_r = ttk.Frame(self)
        hw_r.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 3))
        tk.Label(hw_r, textvariable=self.hw_info_var, bg=UI_BG, fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Button(hw_r, text="\u21bb Refresh Live", command=self.refresh_recommendations, width=14).pack(side="right")

        ttk.Label(self, text="GPU Device:", font=("Segoe UI", 8, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        self.gpu_cb = ttk.Combobox(self, textvariable=self.gpu_var, values=[], state="readonly")
        self.gpu_cb.grid(row=1, column=1, columnspan=2, sticky="ew", pady=2)
        self.gpu_cb.bind("<<ComboboxSelected>>", self._on_gpu_selected)

        ttk.Label(self, text="Recommended Model:", font=("Segoe UI", 8, "bold")).grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        self.model_cb = ttk.Combobox(self, textvariable=self.model_var, values=[], state="readonly")
        self.model_cb.grid(row=2, column=1, columnspan=2, sticky="ew", pady=2)

        ttk.Label(self, text="Search Hugging Face:", font=("Segoe UI", 8, "bold")).grid(row=3, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self, textvariable=self.hf_q_var).grid(row=3, column=1, sticky="ew", padx=(0, 6), pady=2)
        ttk.Button(self, text="Search HF", command=self._search_hf, width=12).grid(row=3, column=2, sticky="e", pady=2)

        ttk.Label(self, text="Or URL / Local .gguf:", font=("Segoe UI", 8, "bold")).grid(row=4, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self, textvariable=self.url_var).grid(row=4, column=1, sticky="ew", padx=(0, 6), pady=2)
        ar = ttk.Frame(self)
        ar.grid(row=4, column=2, sticky="e", pady=2)
        self.browse_btn = ttk.Button(ar, text="Browse Local...", command=self._browse_local, width=13)
        self.browse_btn.pack(side="left", padx=(0, 4))
        self.download_btn = ttk.Button(ar, text="Download & Activate", command=self._download_and_activate, width=19)
        self.download_btn.pack(side="left")

        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100)
        self.progress.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(3, 2))
        ttk.Label(self, textvariable=self.status_var, foreground="#374151", font=("Segoe UI", 8)).grid(row=6, column=0, columnspan=3, sticky="w")
        self.refresh_recommendations()
        self._poll()

    def _on_gpu_selected(self, _e=None) -> None:
        opt = self._gpu_opts_map.get(self.gpu_var.get().strip())
        if not opt or not self._detected_hw:
            return
        try:
            import hub_portable_llm as pllm
            pllm.save_manifest(self._root, {"gpu_device": str(opt.get("id") or ""), "gpu_label": str(opt.get("label") or "")})
            scoped = pllm.hardware_for_gpu_option(self._detected_hw, opt)
            self._detected_hw = scoped
            self.hw_info_var.set(
                f"{float(scoped.get('ram_total_gb') or 0):.0f} GB RAM | {scoped.get('gpu_name', 'CPU')}"
                + (f" ({float(scoped.get('vram_total_gb') or 0):.0f} GB VRAM)" if float(scoped.get('vram_total_gb') or 0) > 0 else "")
                + " — refreshing models..."
            )
            self.refresh_recommendations(hw_override=scoped)
        except Exception as ex:
            self.status_var.set(f"GPU update note: {ex}")

    def refresh_recommendations(self, hw_override: dict | None = None) -> None:
        if hw_override is None:
            self.hw_info_var.set("Detecting hardware & discovering best live models from Hugging Face...")

        def _w() -> None:
            try:
                import hub_portable_llm as pllm
                hw = dict(hw_override) if isinstance(hw_override, dict) else pllm.detect_host_hardware(self._root)
                man = pllm.load_manifest(self._root)
                gpu_opts = pllm.build_gpu_selector_options(hw.get("gpus") or [])
                sel_id = str(man.get("gpu_device") or "")
                if hw_override is None and gpu_opts:
                    chosen_opt = pllm.resolve_selected_gpu(hw, man)
                    sel_id = str(chosen_opt.get("id") or sel_id)
                    hw = pllm.hardware_for_gpu_option(hw, chosen_opt)
                self._q.put(("hw_fast", (hw, gpu_opts, sel_id)))
                downloaded = pllm.list_downloaded_models(self._root)
                tier_info, recs, used_live = pllm.discover_recommended_models_for_hardware(
                    hw, limit=8, allow_network=self._allow_network,
                )
                self._q.put(("hw", (hw, tier_info, recs, downloaded, used_live)))
            except Exception as ex:
                self._q.put(("err", f"Hardware/model probe note: {ex}"))

        threading.Thread(target=_w, daemon=True).start()

    def _search_hf(self) -> None:
        q = self.hf_q_var.get().strip()
        if not q:
            self.status_var.set("Enter a Hugging Face model name or 'owner/repo' (e.g. gemma-4, qwen3.8, or unsloth/Qwen3.8-27B-GGUF).")
            return
        self.status_var.set(f"Searching Hugging Face for '{q}'...")

        def _w() -> None:
            try:
                import hub_portable_llm as pllm
                rows = pllm.search_huggingface_gguf_models(
                    q, hw=(self._detected_hw or None), limit=12, include_oversized=True, max_quants_per_repo=3,
                )
                self._q.put(("hf", rows))
            except Exception as ex:
                self._q.put(("err", f"Hugging Face search error: {ex}"))

        threading.Thread(target=_w, daemon=True).start()

    def _browse_local(self) -> None:
        picked = filedialog.askopenfilename(
            parent=self.winfo_toplevel(), title="Select Local GGUF Model File",
            filetypes=[("GGUF Models", "*.gguf"), ("All Files", "*.*")],
        )
        if picked:
            self.url_var.set(picked)
            self.status_var.set(f"Selected local file: {Path(picked).name} — click Download & Activate.")

    def _download_and_activate(self) -> None:
        if self._busy:
            return
        raw_u = self.url_var.get().strip()
        chosen = self._models_map.get(self.model_var.get().strip())
        if not raw_u and not chosen:
            messagebox.showwarning("Model Required", "Select a recommended/Hugging Face model, paste a URL, or browse a local .gguf file.", parent=self.winfo_toplevel())
            return
        self._busy = True
        self.download_btn.configure(state="disabled")
        self.progress.configure(value=5)
        self.status_var.set("Preparing LocalLLM model...")

        def _w() -> None:
            try:
                import hub_portable_llm as pllm
                if raw_u:
                    entry = pllm.resolve_user_gguf_input(raw_u, hw=(self._detected_hw or None))
                    if entry.get("source") == "local_file":
                        self._q.put(("st", f"Importing local model {entry['filename']}..."))
                        imp = pllm.import_local_gguf_model(entry["local_path"], self._root)
                        fname = str(imp.relative_to(pllm.models_dir(self._root))).replace("\\", "/")
                        alias = pllm._strip_shard_suffix(imp.stem)
                        self._q.put(("done", (True, alias, fname, f"Local model ready: {alias}")))
                        return
                else:
                    entry = dict(chosen or {})
                fname = str(entry.get("filename") or "model.gguf")
                if (not entry.get("_downloaded")) and (not (pllm.models_dir(self._root) / fname).is_file()):
                    sh_n = len(entry.get("shard_files") or [])
                    self._q.put(("st", f"Downloading {fname}" + (f" ({sh_n} shards, {entry.get('size_gb', 0):.1f} GB)..." if sh_n > 1 else "...")))
                    def _prog(done: int, tot: int) -> None:
                        if tot > 0:
                            self._q.put(("prog", min(95, max(5, int(done * 100 / tot)))))
                    dest = pllm.download_gguf_model(entry, self._root, progress_cb=_prog)
                    fname = str(dest.relative_to(pllm.models_dir(self._root))).replace("\\", "/")
                alias = str(entry.get("alias") or pllm._strip_shard_suffix(Path(fname).stem))
                pllm.set_active_model(self._root, fname, alias=alias)
                self._q.put(("done", (True, alias, fname, f"Activated LocalLLM model: {alias}")))
            except Exception as ex:
                self._q.put(("done", (False, "", "", f"Model setup failed: {ex}")))

        threading.Thread(target=_w, daemon=True).start()
    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, payload = self._q.get_nowait()
                if kind == "hw_fast":
                    hw_f, gpu_opts, saved_gid = payload
                    self._detected_hw = dict(hw_f) if isinstance(hw_f, dict) else {}
                    ram_f = float(hw_f.get("ram_total_gb") or 0) if isinstance(hw_f, dict) else 0.0
                    gpu_f = str(hw_f.get("gpu_name") or "CPU") if isinstance(hw_f, dict) else "CPU"
                    vram_f = float(hw_f.get("vram_total_gb") or 0) if isinstance(hw_f, dict) else 0.0
                    self.hw_info_var.set(
                        f"{ram_f:.0f} GB RAM | {gpu_f}"
                        + (f" ({vram_f:.0f} GB VRAM)" if vram_f > 0 else "")
                        + " — finding best models..."
                    )
                    self._gpu_opts_map.clear()
                    glbls: list[str] = []
                    pick_lbl = ""
                    for opt in (gpu_opts or []):
                        lbl = str(opt.get("label") or "").strip()
                        if not lbl:
                            continue
                        glbls.append(lbl)
                        self._gpu_opts_map[lbl] = dict(opt)
                        if saved_gid and str(opt.get("id") or "").lower() == saved_gid.lower():
                            pick_lbl = lbl
                    if not pick_lbl and glbls:
                        import hub_portable_llm as _pllm_p
                        best_o = _pllm_p.pick_default_gpu([o for o in (gpu_opts or []) if o.get("id") not in ("all", "none")]) or (gpu_opts[0] if gpu_opts else None)
                        pick_lbl = str((best_o or {}).get("label") or glbls[0])
                    self.gpu_cb.configure(values=glbls)
                    if pick_lbl and not self.gpu_var.get():
                        self.gpu_var.set(pick_lbl)
                elif kind == "hw":
                    hw, tier_info, recs, downloaded, used_live = payload
                    self._detected_hw = dict(hw) if isinstance(hw, dict) else {}
                    ram = float(hw.get("ram_total_gb") or 0) if isinstance(hw, dict) else 0.0
                    gpu = str(hw.get("gpu_name") or "CPU") if isinstance(hw, dict) else "CPU"
                    vram = float(hw.get("vram_total_gb") or 0) if isinstance(hw, dict) else 0.0
                    tier_lbl = str(tier_info.get("tier") or "") if isinstance(tier_info, dict) else ""
                    src = "Live Hugging Face matches" if used_live else "Offline fallback list"
                    self.hw_info_var.set(f"{ram:.0f} GB RAM | {gpu}" + (f" ({vram:.0f} GB VRAM)" if vram else "") + (f" [{tier_lbl}]" if tier_lbl else "") + f" — {src}")
                    self._models_map.clear()
                    opts, self._models_map = build_deduped_model_dropdown_items(recs or [], downloaded or [])
                    self.model_cb.configure(values=opts)
                    if opts and (not self.model_var.get() or self.model_var.get() not in opts):
                        self.model_var.set(opts[0])
                elif kind == "hf":
                    rows = list(payload or [])
                    if rows:
                        opts = list(self.model_cb["values"])
                        first_new = ""
                        for r in rows:
                            r_repo = str(r.get("repo") or "").strip()
                            r_fn = Path(str(r.get("filename") or "")).name
                            fit_s = f" \u2014 {r['fit_label']}" if r.get("fit_label") else ""
                            lbl = f"[HF] {r_repo}: {r_fn} ({r.get('size_gb', 0):.1f} GB){fit_s}"
                            if lbl not in self._models_map:
                                opts.insert(0, lbl)
                                self._models_map[lbl] = dict(r)
                            if not first_new:
                                first_new = lbl
                        self.model_cb.configure(values=opts)
                        self.model_var.set(first_new or opts[0])
                        self.status_var.set(f"Found {len(rows)} GGUF model(s) on Hugging Face.")
                    else:
                        self.status_var.set("No matching GGUF models found.")
                elif kind == "prog":
                    self.progress.configure(value=int(payload))
                elif kind in ("st", "err"):
                    self.status_var.set(str(payload))
                elif kind == "done":
                    ok, alias, fname, msg = payload
                    self._busy = False
                    self.download_btn.configure(state="normal")
                    self.progress.configure(value=100 if ok else 0)
                    self.status_var.set(msg)
                    if ok and alias:
                        self._on_model_ready(alias, fname)
                    elif not ok:
                        messagebox.showerror("LocalLLM Model Error", msg, parent=self.winfo_toplevel())
        except queue.Empty:
            pass
        try:
            self.after(120, self._poll)
        except tk.TclError:
            pass


def run_setup_wizard(argv: list[str] | None = None, *, return_to_app_on_complete: bool = False) -> int:
    """Entry point for built-in first-run setup (supports GUI, --smoke-test, and --silent CLI installs)."""
    parser = argparse.ArgumentParser(description="AI Primer Agent — First-Run Setup")
    parser.add_argument("--setup", action="store_true", help="Launch First-Run Setup Wizard")
    parser.add_argument("--smoke-test", action="store_true", help="Headless setup wizard verification")
    parser.add_argument("--smoke-out", default="", help="Optional output file for --smoke-test")
    parser.add_argument("--install-dir", default="", help="Target portable folder (defaults to execution folder)")
    parser.add_argument("--preset", default="core", choices=("recommended", "core", "full"))
    parser.add_argument("--silent", action="store_true", help="Run non-interactive CLI install")
    parser.add_argument("--dry-run", action="store_true", help="Stage core files and simulate component downloads")
    args, _unknown = parser.parse_known_args(argv)

    if args.smoke_test:
        app = SetupWizardApp(initial_dir=args.install_dir, start_hidden=True)
        try:
            app.update_idletasks()
            plan = resolve_install_plan(app.get_selected_ids())
            info = f"SETUP_SMOKE_OK frozen={_hp.is_frozen()} preset=core items={len(plan)} default_dir={app.dir_var.get()}"
            if args.smoke_out:
                Path(args.smoke_out).write_text(info + "\n", encoding="utf-8")
            else:
                print(info)
        finally:
            app._on_close()
        return 0

    if args.silent:
        target = Path(args.install_dir or str(default_install_dir()))
        ids = list(SETUP_PRESETS.get(args.preset, SETUP_PRESETS["core"]))
        res = run_setup_install(target, ids, log=print, dry_run=bool(args.dry_run))
        return 0 if res.get("ok") else 1

    app = SetupWizardApp(initial_dir=args.install_dir)
    app.mainloop()
    if return_to_app_on_complete and app.launch_in_place:
        return SETUP_COMPLETE_IN_PLACE_RC
    return 0


if __name__ == "__main__":
    raise SystemExit(run_setup_wizard())
