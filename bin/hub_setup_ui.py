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
PROGRESS_BAR_STYLE = "Blue.Horizontal.TProgressbar"
PROGRESS_BAR_BLUE = "#2563eb"


def _configure_blue_progressbar_style(widget: tk.Misc) -> str:
    """Configure a crisp blue moving bar on the clam Horizontal.TProgressbar style."""
    try:
        st = ttk.Style(widget)
        st.configure(
            PROGRESS_BAR_STYLE,
            background=PROGRESS_BAR_BLUE,
            lightcolor="#3b82f6",
            darkcolor="#1d4ed8",
            troughcolor="#e2e8f0",
            bordercolor="#cbd5e1",
        )
    except tk.TclError:
        pass
    return PROGRESS_BAR_STYLE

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

# High-level Project Types (identical to Project Explorer's taxonomy + 'All Services' full-suite option)
ALL_SERVICES_PROJECT_TYPE = "All Services"

SETUP_PROJECT_TYPES: tuple[str, ...] = (
    "IT Services",
    "Software Application",
    "WordPress & Websites",
    ALL_SERVICES_PROJECT_TYPE,
)


def list_setup_project_types(custom_types: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """Return Project Type choices for First-Run Setup (Project Explorer types + 'All Services' + custom types)."""
    import hub_projects as proj

    out = list(proj.HIGH_LEVEL_PROJECT_TYPES)
    if ALL_SERVICES_PROJECT_TYPE not in out:
        out.append(ALL_SERVICES_PROJECT_TYPE)
    for ct in (custom_types or ()):
        s = str(ct or "").strip()
        if s and s not in out:
            out.append(s)
    return out


PROJECT_TYPE_CORE_COMPONENTS: tuple[str, ...] = ("thonny", "nodejs", "git", "github_cli", "cline")

SETUP_GROUPS: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("Core Software (Required for Console & Cline)", [
        ("cline", "Cline CLI (Embedded AI coding agent)", "~85 MB"),
        ("git", "Git / Git Bash (Portable version control)", "~55 MB"),
        ("github_cli", "GitHub CLI (gh) — GitHub repo sync & audit", "~13 MB"),
        ("portable_llm", "LocalLLM Engine (Latest llama.cpp Vulkan/CPU + DDG MCP)", "~45 MB"),
        ("nodejs", "Node.js LTS (Required by Cline & MCP tools)", "~32 MB"),
        ("thonny", "Python 3 + Thonny (Portable venv/pip runtime)", "~55 MB"),
    ]),
    ("3rd-Party Software (Auto-Selected by Project Type & Focus Areas)", [
        ("chrome_devtools_mcp", "Chrome DevTools MCP (Headless Web/DOM inspection)", "~25 MB"),
        ("excel_cli", "Excel CLI (Excel VBA workbook automation)", "~45 MB"),
        ("mcp_debugger", "MCP Debugger (Python / JS / C# / C++ / Java)", "~25 MB"),
        ("openssh", "Portable OpenSSH (Only if Windows ssh.exe is missing)", "~5 MB"),
        ("wp_cli", "WP-CLI (WordPress CLI automation)", "~6 MB"),
        ("xampp", "XAMPP (Apache / PHP / MariaDB for WordPress & PHP)", "~155 MB"),
        ("xdebug_mcp", "Xdebug MCP (Live PHP / WordPress debugging :9003)", "~12 MB"),
    ]),
]


def components_for_project_type(
    project_type: str,
    *,
    subcategories: list[str] | tuple[str, ...] | None = None,
    include_local_llm: bool = False,
    has_system_ssh: bool | None = None,
) -> list[str]:
    """Return ordered required Core + 3rd-Party component IDs from Project Explorer's Project Type & Focus Areas taxonomy."""
    import hub_projects as proj

    raw_pt = str(project_type or "IT Services").strip() or "IT Services"
    selected: set[str] = set(PROJECT_TYPE_CORE_COMPONENTS)
    if include_local_llm:
        selected.add("portable_llm")

    sys_ssh = (
        bool(has_system_ssh)
        if has_system_ssh is not None
        else (IS_WINDOWS and Path(r"C:\Windows\System32\OpenSSH\ssh.exe").is_file())
    )

    if raw_pt.lower() == ALL_SERVICES_PROJECT_TYPE.lower():
        chosen_types = [
            t for t in (subcategories or proj.HIGH_LEVEL_PROJECT_TYPES)
            if str(t).strip() in proj.PROJECT_TAXONOMY
        ] or list(proj.HIGH_LEVEL_PROJECT_TYPES)
        tools_low: set[str] = set()
        mcps_low: set[str] = set()
        for pt_i in chosen_types:
            all_subs_i = list((proj.PROJECT_TAXONOMY.get(pt_i) or {}).keys())
            b_i = proj.resolve_subcategory_bundle(pt_i, all_subs_i)
            tools_low.update(str(t).strip().lower() for t in (b_i.get("tools") or ()))
            mcps_low.update(str(m).strip().lower() for m in (b_i.get("mcps") or ()))
        hi_pt = ALL_SERVICES_PROJECT_TYPE
    else:
        hi_pt, norm_subs = proj.normalize_project_type_and_subcategories(raw_pt, subcategories)
        bundle = proj.resolve_subcategory_bundle(hi_pt, norm_subs)
        tools_low = {str(t).strip().lower() for t in (bundle.get("tools") or ())}
        mcps_low = {str(m).strip().lower() for m in (bundle.get("mcps") or ())}

    if any("xampp" in t for t in tools_low):
        selected.add("xampp")
    if any("wp-cli" in t for t in tools_low):
        selected.add("wp_cli")
    if any("excelcli" in t or "excel cli" in t for t in tools_low):
        selected.add("excel_cli")
    if "xdebug" in mcps_low:
        selected.add("xdebug_mcp")
    if "chrome-devtools" in mcps_low:
        selected.add("chrome_devtools_mcp")
    if "mcp-debugger" in mcps_low:
        selected.add("mcp_debugger")
    if (hi_pt in ("IT Services", ALL_SERVICES_PROJECT_TYPE) or any("ssh" in t for t in tools_low)) and (not sys_ssh):
        selected.add("openssh")
    return resolve_install_plan(selected)


def describe_project_type_requirements(
    project_type: str,
    *,
    subcategories: list[str] | tuple[str, ...] | None = None,
    include_local_llm: bool = False,
    has_system_ssh: bool | None = None,
) -> str:
    """Return a concise plain-English summary of Core + 3rd-Party software selected for Project Type & Focus Areas."""
    import hub_projects as proj

    hi_pt, norm_subs = proj.normalize_project_type_and_subcategories(project_type or "IT Services", subcategories)
    ids = components_for_project_type(
        hi_pt, subcategories=norm_subs, include_local_llm=include_local_llm, has_system_ssh=has_system_ssh,
    )
    short_names = {
        "cline": "Cline",
        "git": "Git",
        "github_cli": "GitHub CLI",
        "portable_llm": "LocalLLM",
        "nodejs": "Node.js",
        "thonny": "Python",
        "chrome_devtools_mcp": "Chrome DevTools MCP",
        "excel_cli": "Excel CLI",
        "mcp_debugger": "MCP Debugger",
        "openssh": "OpenSSH",
        "wp_cli": "WP-CLI",
        "xampp": "XAMPP",
        "xdebug_mcp": "Xdebug MCP",
    }
    core_set = set(PROJECT_TYPE_CORE_COMPONENTS) | {"portable_llm"}
    core_lbls = [short_names.get(c, c) for c in ids if c in core_set]
    third_lbls = [short_names.get(c, c) for c in ids if c not in core_set]
    third_s = ", ".join(third_lbls) if third_lbls else "None extra needed (uses built-in OS tools)"
    sub_s = f" [{', '.join(norm_subs[:2])}{'...' if len(norm_subs) > 2 else ''}]" if norm_subs else ""
    return f"Auto-selected for {hi_pt}{sub_s} — Core: {', '.join(core_lbls)}  |  3rd-Party: {third_s}"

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


def seed_workspace_from_install_root(work_root: Path) -> bool:
    """When launched via a shortcut into a new project folder without Data\\hub.db, seed LLMs from install root."""
    import hub_db as hdb

    root = Path(work_root).resolve()
    inst = _hp.get_install_root().resolve()
    if root == inst:
        return False
    dst_db = root / "Data" / "hub.db"
    src_db = inst / "Data" / "hub.db"
    if dst_db.is_file() or (not src_db.is_file()):
        return False
    try:
        src_slots = hdb.load_llm_slots(db_path=src_db, seed_defaults=False)
    except Exception:
        return False
    usable = [s for s in src_slots if bool(s.get("enabled", 1)) and str(s.get("model") or "").strip()]
    if not usable:
        return False
    try:
        dst_db.parent.mkdir(parents=True, exist_ok=True)
        hdb.init_db(dst_db)
        for s in src_slots:
            hdb.save_llm_slot(
                int(s["slot"]),
                str(s.get("name") or f"LLM {s['slot']}"),
                str(s.get("tier") or "Local"),
                str(s.get("provider") or "openai"),
                str(s.get("base_url") or ""),
                str(s.get("model") or ""),
                int(s.get("context_window") or 32768),
                int(s.get("max_tokens") or 16384),
                bool(s.get("enabled", 1)),
                db_path=dst_db,
            )
        return True
    except Exception:
        return False


def needs_first_run_setup(app_root: Path | None = None) -> bool:
    """Return True when core tools (Python, Node, Cline) or primary LLM 1 are not yet configured."""
    import hub_db as hdb
    import hub_installer as inst

    root = Path(app_root).resolve() if app_root is not None else _hp.get_app_root()
    is_sc = _hp.is_shortcut_work_root(root)
    inst_root = _hp.get_install_root().resolve()
    by_id = {str(it["id"]): it for it in inst.CATALOG}
    for req_id in ("thonny", "nodejs", "cline"):
        item = by_id.get(req_id)
        if not item:
            continue
        if is_component_installed_portable(item, root):
            continue
        if is_sc and is_component_installed_portable(item, inst_root):
            continue
        if req_id == "nodejs" and shutil.which("node"):
            continue
        return True
    db_path = root / "Data" / "hub.db"
    if not db_path.is_file():
        if is_sc and seed_workspace_from_install_root(root):
            pass
        else:
            return True
    try:
        slots = hdb.load_llm_slots(db_path=db_path, seed_defaults=False)
    except Exception:
        return True
    usable = [s for s in slots if bool(s.get("enabled", 1)) and str(s.get("model") or "").strip()]
    return len(usable) == 0


def resolve_install_plan(
    selected_ids: list[str] | tuple[str, ...] | set[str],
    *,
    skip_ids: set[str] | list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    """Expand required dependencies (respecting skip_ids for already-installed tools) in strict install order."""
    skip_set = {str(x).strip() for x in (skip_ids or ()) if str(x).strip()}
    wanted = {str(x).strip() for x in (selected_ids or []) if str(x).strip()}
    changed = True
    while changed:
        changed = False
        for cid in list(wanted):
            for dep in SETUP_DEPS.get(cid, ()):
                if dep not in wanted and dep not in skip_set:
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

_APP_ISOLATED_IDS = frozenset({"cline", "thonny", "mcp_debugger", "chrome_devtools_mcp", "xdebug_mcp"})

_SHORT_SW_NAMES: dict[str, str] = {
    "cline": "Cline CLI",
    "git": "Git",
    "github_cli": "GitHub CLI (gh)",
    "portable_llm": "LocalLLM",
    "nodejs": "Node.js",
    "thonny": "Python 3 + Thonny",
    "chrome_devtools_mcp": "Chrome DevTools MCP",
    "excel_cli": "Excel CLI",
    "mcp_debugger": "MCP Debugger",
    "openssh": "OpenSSH",
    "wp_cli": "WP-CLI",
    "xampp": "XAMPP (Apache/PHP/MariaDB)",
    "xdebug_mcp": "Xdebug MCP",
}


def _find_in_project_roots(cid: str, item: dict, project_roots: list[Path]) -> str:
    """Check if a component already exists inside the chosen Target Project Folder (or immediate parent)."""
    for pr in project_roots:
        if not pr.is_dir():
            continue
        if cid == "xampp":
            for rel in (
                r"xampp\apache\bin\httpd.exe",
                r"xampp\php\php.exe",
                r"xampp\xampp-control.exe",
                r"Software\XAMPP\xampp-control.exe",
                r"Software\XAMPP\php\php.exe",
            ):
                p = pr / rel
                if p.is_file():
                    return str(pr / "xampp") if (pr / "xampp").is_dir() else str(p.parent)
        elif cid == "wp_cli":
            for rel in (
                r"xampp\wp-cli\wp.bat",
                r"xampp\wp-cli\wp-cli.phar",
                r"wp-cli\wp.bat",
                r"wp-cli\wp-cli.phar",
                r"wp.bat",
                r"wp-cli.phar",
                r"Software\WP-CLI\wp.bat",
            ):
                p = pr / rel
                if p.is_file():
                    return str(p)
        elif cid == "excel_cli":
            for rel in (r"ExcelCLI\excelcli.exe", r"Software\ExcelCLI\excelcli.exe", r"excelcli.exe"):
                p = pr / rel
                if p.is_file():
                    return str(p)
        elif cid == "portable_llm":
            import hub_portable_llm as pllm
            info = pllm.inspect_existing_local_llm_dir(pr)
            if info.get("ok"):
                return str(info.get("resolved_dir") or pr)
        else:
            rel = item.get("portable_rel")
            if rel:
                for p in (pr / "Software" / rel, pr / rel):
                    if p.is_file():
                        return str(p)
            for alt in item.get("alt_portable_rels", []):
                for p in (pr / "Software" / alt, pr / alt):
                    if p.is_file():
                        return str(p)
    return ""


def _find_on_system(cid: str, item: dict) -> str:
    """Check if a shareable tool is already installed on the workstation PATH or standard install locations."""
    if cid in _APP_ISOLATED_IDS or cid == "portable_llm":
        return ""
    if cid == "xampp":
        for cand_root in (Path(r"C:\xampp"), Path(r"D:\xampp"), Path(r"C:\laragon"), Path(r"C:\wamp64")):
            if cand_root.is_dir() and any(
                (cand_root / r).is_file()
                for r in (r"apache\bin\httpd.exe", r"php\php.exe", r"xampp-control.exe", r"laragon.exe", r"wampmanager.exe")
            ):
                return str(cand_root)
        php_w = shutil.which("php")
        if php_w:
            pp = Path(php_w).resolve()
            if pp.parent.name.lower() == "php" and (pp.parent.parent / "apache").is_dir():
                return str(pp.parent.parent)
            return str(pp)
        httpd_w = shutil.which("httpd")
        return str(Path(httpd_w).resolve()) if httpd_w else ""
    if cid == "wp_cli":
        wp_w = shutil.which("wp") or shutil.which("wp.bat")
        if wp_w:
            return str(Path(wp_w).resolve())
        for cand in (Path(r"C:\xampp\wp-cli\wp.bat"), Path(r"C:\wp-cli\wp.bat")):
            if cand.is_file():
                return str(cand)
        return ""
    if cid == "git":
        w = shutil.which("git")
        if w:
            return str(Path(w).resolve())
        for cand in (Path(r"C:\Program Files\Git\cmd\git.exe"), Path(r"C:\Program Files (x86)\Git\cmd\git.exe")):
            if cand.is_file():
                return str(cand)
        return ""
    if cid == "github_cli":
        w = shutil.which("gh")
        if w:
            return str(Path(w).resolve())
        cand = Path(r"C:\Program Files\GitHub CLI\gh.exe")
        return str(cand) if cand.is_file() else ""
    if cid == "nodejs":
        w = shutil.which("node")
        if w:
            return str(Path(w).resolve())
        cand = Path(r"C:\Program Files\nodejs\node.exe")
        return str(cand) if cand.is_file() else ""
    if cid == "openssh":
        for ep in item.get("extra_paths", []):
            p = Path(os.path.expandvars(ep))
            if p.is_file():
                return str(p)
        w = shutil.which("ssh")
        return str(Path(w).resolve()) if w else ""
    if cid == "excel_cli":
        w = shutil.which("excelcli")
        return str(Path(w).resolve()) if w else ""
    return ""


def _is_installed_in_software_dir(item: dict, target_dir: Path) -> bool:
    """Return True if component is installed inside AI Primer Agent's own <target_dir>\\Software\\ (or <target_dir>\\LocalLLM)."""
    root = Path(target_dir)
    iid = str(item.get("id") or "")
    if iid == "portable_llm":
        import hub_portable_llm as pllm
        return pllm.llama_server_exe(root).is_file()
    if iid == "thonny":
        return (root / "Software" / "Thonny" / "python.exe").is_file() or (root / "Thonny" / "python.exe").is_file()
    rel = item.get("portable_rel")
    if rel and (root / "Software" / rel).is_file():
        return True
    for alt in item.get("alt_portable_rels", []):
        if (root / "Software" / alt).is_file():
            return True
    return False


def detect_existing_software(
    app_root: Path,
    project_dir: str | Path | None = None,
    *,
    include_system: bool = True,
) -> dict[str, dict]:
    """Detect already-installed software across Portable (<Target>\\Software), Project Folder tools, and Workstation System."""
    import hub_installer as inst

    root = Path(app_root).resolve()
    proj_roots: list[Path] = []
    for cand_raw in (project_dir, root):
        if cand_raw and str(cand_raw).strip():
            try:
                pr = Path(cand_raw).expanduser().resolve()
                if pr.is_dir() and pr not in proj_roots:
                    proj_roots.append(pr)
                    if pr.parent.is_dir() and pr.parent != pr and pr.parent not in proj_roots:
                        if (pr.parent / "xampp").is_dir() or (pr.parent / "LocalLLM").is_dir():
                            proj_roots.append(pr.parent)
            except OSError:
                pass

    out: dict[str, dict] = {}
    for item in inst.CATALOG:
        cid = str(item.get("id") or "").strip()
        if not cid or cid not in SETUP_COMPONENT_ORDER:
            continue
        name = _SHORT_SW_NAMES.get(cid, str(item.get("name") or cid))
        if cid != "openssh" and root.is_dir() and _is_installed_in_software_dir(item, root):
            out[cid] = {"installed": True, "scope": "portable", "badge": "Installed", "path": str(root / ("LocalLLM" if cid == "portable_llm" else "Software")), "name": name}
            continue
        if proj_roots and cid not in _APP_ISOLATED_IDS:
            p_hit = _find_in_project_roots(cid, item, proj_roots)
            if p_hit:
                out[cid] = {"installed": True, "scope": "project", "badge": "Found (Project)", "path": p_hit, "name": name}
                continue
        if include_system:
            s_hit = _find_on_system(cid, item)
            if s_hit:
                out[cid] = {"installed": True, "scope": "system", "badge": "Found (System)", "path": s_hit, "name": name}
                continue
        out[cid] = {"installed": False, "scope": "missing", "badge": "Pending", "path": "", "name": name}
    return out


def build_install_confirmation_summary(
    selected_ids: list[str] | tuple[str, ...],
    existing_map: dict[str, dict],
    *,
    project_type: str = "IT Services",
    project_dir: str | Path | None = None,
    required_ids: list[str] | tuple[str, ...] | None = None,
    update_available_ids: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict:
    """Build a clear pre-install confirmation summary: preserved existing tools, available updates & missing installs."""
    existing_ids = {cid for cid, info in (existing_map or {}).items() if info.get("installed")}
    upd_ids = {
        str(c).strip() for c in (update_available_ids or ())
        if str(c).strip() in existing_ids and (existing_map.get(str(c).strip()) or {}).get("scope") == "portable"
    }
    # Only genuinely missing selected items (+ portable items with available updates) enter the install plan
    missing_selected = [cid for cid in (selected_ids or ()) if cid not in existing_ids]
    plan = resolve_install_plan(list(missing_selected) + list(upd_ids), skip_ids=(existing_ids - upd_ids))
    req_set = set(required_ids or ()) | set(selected_ids or ()) | set(plan)
    reusing: list[dict] = []
    to_install: list[dict] = []
    to_update: list[dict] = []
    for cid in SETUP_COMPONENT_ORDER:
        info = (existing_map or {}).get(cid) or {"installed": False, "scope": "missing", "badge": "Pending", "path": "", "name": _SHORT_SW_NAMES.get(cid, cid)}
        if cid in upd_ids and cid in plan:
            to_update.append({"id": cid, "name": info["name"], "path": info.get("path", "")})
        elif cid in plan and not info.get("installed"):
            to_install.append({"id": cid, "name": info["name"]})
        elif cid in req_set and info.get("installed"):
            reusing.append({"id": cid, "name": info["name"], "scope": info["scope"], "path": info["path"], "badge": info["badge"]})

    lines: list[str] = [f"Project Type: {project_type}"]
    if project_dir:
        lines.append(f"Target Project Folder: {project_dir}")
    lines.append("")
    if reusing:
        lines.append("Already Installed — Preserved Untouched (will NOT be overwritten):")
        for r in reusing:
            p_note = f"  [{r['path']}]" if r.get("path") else ""
            lines.append(f"  \u2713 {r['name']} ({r['badge']}){p_note}")
        lines.append("")
    if to_update:
        lines.append("Updates Available (will update portable tools only):")
        for u in to_update:
            lines.append(f"  \u21bb {u['name']}")
        lines.append("")
    if to_install:
        dest_note = f"into {project_dir}\\Software\\" if project_dir else "isolated inside AI Primer Agent"
        lines.append(f"Missing Software to Install ({dest_note}):")
        for it in to_install:
            lines.append(f"  + {it['name']}")
        lines.append("")
    elif not to_update:
        lines.append("All required software is already installed & up to date — only core config/templates will be staged.")
        lines.append("")
    lines.append("Existing files in your Target Project Folder (.clinerules, .gitignore, wp-config.php, configs, source code) will NOT be overwritten.")
    return {
        "plan": plan, "reusing": reusing, "to_install": to_install, "to_update": to_update, "conflicts": [],
        "title": "Confirm First-Run Software Setup", "message": "\n".join(lines),
    }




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


def save_step3_access_config(
    target_dir: Path,
    project_type: str,
    config: dict[str, str],
    log: Callable[[str], None] | None = None,
) -> dict:
    """Persist Step 3 Administrator / Developer access settings (metadata in hub.db, all secrets strictly in DPAPI vault)."""
    import json as _json
    import hub_db as hdb
    import hub_vault as hv

    root = Path(target_dir).resolve()
    data_dir = root / "Data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "hub.db"
    vault_path = data_dir / "vault.dpapi"
    hdb.init_db(db_path=db_path)

    pt = str(project_type or "IT Services").strip() or "IT Services"
    cfg = {k: str(v or "").strip() for k, v in (config or {}).items()}
    saved_meta: dict[str, object] = {"project_type": pt}
    secrets_saved: list[str] = []

    if pt == "WordPress & Websites":
        url = cfg.get("site_url") or "http://localhost/"
        src_dir = cfg.get("source_folder") or str(root)
        wp_user, wp_pw = cfg.get("wp_admin_user") or "", cfg.get("wp_admin_password") or ""
        nm_val = cfg.get("novamira_endpoint") or ""
        db_hp = cfg.get("db_host_port") or "127.0.0.1:3306"
        db_name, db_user, db_pw = cfg.get("db_name") or "", cfg.get("db_user") or "root", cfg.get("db_password") or ""

        parsed_u = urllib.parse.urlparse(url if "://" in url else f"http://{url}")
        web_host = parsed_u.hostname or "127.0.0.1"
        web_port = int(parsed_u.port or (443 if parsed_u.scheme == "https" else 80))
        db_parts = db_hp.rsplit(":", 1)
        db_host = db_parts[0].strip() or "127.0.0.1"
        db_port = int(db_parts[1].strip()) if (len(db_parts) == 2 and db_parts[1].strip().isdigit()) else 3306

        if wp_user or wp_pw:
            hv.save_target_credential(web_host, web_port, "wordpress_admin", wp_user or "admin", wp_pw, vault_path=vault_path)
            if wp_pw:
                secrets_saved.append("wp_admin_password")
        if db_user or db_pw:
            hv.save_target_credential(db_host, db_port, "mysql", db_user or "root", db_pw, vault_path=vault_path)
            if db_pw:
                secrets_saved.append("db_password")
        nm_is_url = nm_val.lower().startswith(("http://", "https://"))
        if nm_val and not nm_is_url:
            hv.save_api_key("novamira_token", nm_val, vault_path=vault_path)
            secrets_saved.append("novamira_token")

        saved_meta.update({
            "site_url": url, "source_folder": src_dir,
            "wp_admin_user": wp_user, "has_wp_password": bool(wp_pw),
            "novamira_url": (nm_val if nm_is_url else ""), "has_novamira_token": bool(nm_val and not nm_is_url),
            "db_host": db_host, "db_port": db_port, "db_name": db_name, "db_user": db_user, "has_db_password": bool(db_pw),
        })
        try:
            ws_rows = [t for t in hdb.list_targets(db_path=db_path) if t.get("target_type") == "computer"]
            ws_id = int(ws_rows[0]["id"]) if ws_rows else None
            if ws_id is not None:
                hdb.upsert_child_service(ws_id, "Web Server", target_type="url", protocol=(parsed_u.scheme or "http"), service_app="WordPress", uri_or_path=url, port=web_port, db_path=db_path)
                hdb.upsert_child_service(ws_id, "LAMP / Database", target_type="service", protocol="mysql", service_app="MariaDB/MySQL", uri_or_path=f"{db_host}:{db_port}/{db_name}".rstrip("/"), port=db_port, db_path=db_path)
                if src_dir:
                    hdb.upsert_child_service(ws_id, "Website Source Folder", target_type="folder", protocol="local", service_app="Website Source", uri_or_path=src_dir, db_path=db_path)
        except Exception:
            pass
    elif pt == "IT Services":
        host = cfg.get("it_host") or "127.0.0.1"
        proto_lbl = cfg.get("it_protocol") or "Localhost"
        proto, def_p = {"Localhost": ("local", 0), "WinRM / PowerShell (:5985)": ("winrm", 5985), "OpenSSH (:22)": ("ssh", 22), "RDP (:3389)": ("rdp", 3389)}.get(proto_lbl, ("ssh", 22))
        port = int(cfg.get("it_port") or def_p) if str(cfg.get("it_port") or "").isdigit() else def_p
        user, pw = cfg.get("it_admin_user") or "", cfg.get("it_admin_password") or ""
        if (user or pw) and host:
            hv.save_target_credential(host, port, proto, user, pw, vault_path=vault_path)
            if pw:
                secrets_saved.append("it_admin_password")
        saved_meta.update({"host": host, "protocol": proto, "port": port, "admin_user": user, "has_admin_password": bool(pw)})
        if host not in ("", "127.0.0.1", "localhost"):
            try:
                hdb.upsert_target(name=f"Target ({host})", host=host, protocol=proto, port=port, target_type="computer", db_path=db_path)
            except Exception:
                pass
    else:
        src_dir = cfg.get("dev_source_folder") or str(root)
        ide = cfg.get("dev_ide") or "Embedded Cline / CLI"
        dev_url, dev_tok = cfg.get("dev_endpoint") or "", cfg.get("dev_token") or ""
        if dev_tok:
            hv.save_api_key("project_dev_token", dev_tok, vault_path=vault_path)
            secrets_saved.append("project_dev_token")
        saved_meta.update({"source_folder": src_dir, "preferred_ide": ide, "dev_endpoint": dev_url, "has_dev_token": bool(dev_tok)})
        try:
            hdb.set_project_properties(str(root), preferred_ide=ide, db_path=db_path)
        except Exception:
            pass

    hdb.set_kv("project_access_config_json", _json.dumps(saved_meta, indent=2), db_path=db_path)
    if log:
        sec_note = f" ({len(secrets_saved)} credential(s) encrypted in DPAPI)" if secrets_saved else ""
        log(f"  [PASS] Saved Step 3 access configuration for {pt}{sec_note}.")
    return {"ok": True, "meta": saved_meta, "secrets_saved": secrets_saved}


def finalize_default_root_project(
    target_dir: Path,
    log: Callable[[str], None],
    *,
    llm1_cfg: dict | None = None,
    api_key: str = "",
    project_type: str = "IT Services",
    project_dir: str | Path | None = None,
    subcategories: list[str] | tuple[str, ...] | None = None,
    custom_project_types: list[str] | tuple[str, ...] | None = None,
    detected_tools: dict[str, object] | None = None,
) -> dict:
    """Save optional LLM 1 and initialize the chosen Target Project Folder (defaulting to <target_dir>)."""
    import hub_llm_discovery as ldisc
    import hub_projects as proj

    dst = Path(target_dir).resolve()
    hi_ptype, norm_subs = proj.normalize_project_type_and_subcategories(project_type or "IT Services", subcategories)
    eff_pdir = Path(project_dir).resolve() if (project_dir and str(project_dir).strip()) else dst
    saved_slot = None
    if llm1_cfg and str(llm1_cfg.get("model") or "").strip():
        saved_slot = ldisc.configure_primary_llm_slot(dst, llm1_cfg, api_key=api_key)
        log(f"  [PASS] Configured LLM 1: {saved_slot['name']} ({saved_slot['model']})")
    pinfo = ldisc.initialize_default_root_project(
        dst,
        llm_slots=[saved_slot] if saved_slot else None,
        project_type=hi_ptype,
        project_dir=eff_pdir,
        subcategories=norm_subs,
        custom_project_types=custom_project_types,
        detected_tools=detected_tools,
    )
    ign_note = " (Software/, Data/, LocalLLM/ auto-ignored)" if eff_pdir == dst else ""
    log(f"  [PASS] Initial {hi_ptype} Project ready at {eff_pdir}{ign_note}.")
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
    project_dir: str | Path | None = None,
    protect_existing: bool = True,
    update_available_ids: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict:
    """Execute portable installation in dependency order; NEVER overwrites already-installed software unless an update is available."""
    import hub_installer as inst

    dst = Path(target_dir).resolve()
    existing_map = detect_existing_software(dst, project_dir=project_dir, include_system=protect_existing) if protect_existing else {}
    upd_ids = {
        str(c).strip() for c in (update_available_ids or ())
        if (existing_map.get(str(c).strip()) or {}).get("scope") == "portable"
    }
    skip_deps = {cid for cid, info in existing_map.items() if info.get("installed") and cid not in upd_ids}
    plan = resolve_install_plan(selected_ids, skip_ids=skip_deps)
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
        ex_info = existing_map.get(cid) or {}
        if is_component_installed_portable(item, dst) and cid not in upd_ids:
            skipped.append(cid)
            log(f"  [{idx}/{len(plan)}] {item['name']}: already installed & up to date (skipped).")
            if on_item_state:
                on_item_state(cid, "Installed")
            continue
        if protect_existing and ex_info.get("installed") and cid not in upd_ids:
            skipped.append(cid)
            log(f"  [{idx}/{len(plan)}] {item['name']}: already configured ({ex_info.get('badge')}: {ex_info.get('path')}) — preserved untouched.")
            if on_item_state:
                on_item_state(cid, str(ex_info.get("badge") or "Installed"))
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
    ok_all = len(failed) == 0 and not (cancel_event and cancel_event.is_set())
    shortcut_path = ""
    if ok_all and not dry_run:
        lnk_out = _hp.ensure_app_launch_shortcut(dst)
        if lnk_out is not None:
            shortcut_path = str(lnk_out)
            log(f"  [+] Created copyable project shortcut: {lnk_out.name} (copy to any project folder)")
    summary = (
        f"Setup finished: {len(installed)} installed, {len(skipped)} already present, {len(failed)} failed."
    )
    log(f"\n=== {summary} ===")
    return {
        "ok": ok_all,
        "target_dir": str(dst),
        "exe_path": stage_info["exe_path"],
        "shortcut_path": shortcut_path,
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
    """Built-in First-Run Setup Wizard inside AI_Primer_Agent.exe (Project Type + Target Project Folder + Auto Software + LLM 1)."""

    def __init__(
        self,
        *,
        initial_dir: str = "",
        initial_project_type: str = "IT Services",
        initial_project_dir: str = "",
        detect_system_software: bool = True,
        start_hidden: bool = False,
    ) -> None:
        super().__init__()
        self._start_hidden = bool(start_hidden)
        self._measuring_layout = False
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

        # Always keep the window hidden & invisible until all widgets and sizing are completely finalized (zero startup redraws/flicker)
        self.withdraw()
        try:
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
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
        _configure_blue_progressbar_style(self)

        import hub_projects as _proj_init
        eff_app_dir = initial_dir or str(default_install_dir())
        self._custom_project_types: list[str] = []
        try:
            db_cand = Path(eff_app_dir) / "Data" / "hub.db"
            if db_cand.is_file():
                import hub_db as _hdb_init
                self._custom_project_types = _hdb_init.get_custom_project_types(db_path=db_cand)
        except Exception:
            self._custom_project_types = []
        hi_init, subs_init = _proj_init.normalize_project_type_and_subcategories(initial_project_type or "IT Services", [])
        self._init_subcategories: list[str] = list(subs_init)
        self._proj_subcat_vars: dict[str, tk.BooleanVar] = {}
        self._existing_sw: dict[str, dict] = {}
        self._detect_system_sw: bool = bool(detect_system_software)
        self._step2_complete: bool = False
        self._step2_configured_slot: dict | None = None
        self._step2_configured_key: str = ""
        self._step3_complete: bool = False
        self.project_type_var = tk.StringVar(value=hi_init)
        # Single unified Target Project Folder: ALL software, Data\hub.db, and AI_Primer_Agent.exe install here (never into Downloads)
        self.project_dir_var = tk.StringVar(value=initial_project_dir or eff_app_dir)
        self.dir_var = self.project_dir_var
        self.ptype_summary_var = tk.StringVar(value="")
        self.dir_tip_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Step 1: Choose Project Type & Target Project Folder, install required software, then configure LLM 1.")
        self._chk_vars: dict[str, tk.BooleanVar] = {}
        self._chk_widgets: dict[str, ttk.Checkbutton] = {}
        self._state_lbls: dict[str, tk.Label] = {}
        self._available_updates: set[str] = set()

        # Step 2 (LLM 1) state
        self.llm_mode_var = tk.StringVar(value="existing")
        self.det_srv_var = tk.StringVar(value="")
        self.custom_url_var = tk.StringVar(value="")
        self.existing_model_var = tk.StringVar(value="")
        self.llm_detect_status_var = tk.StringVar(value="Scanning localhost & LAN for running LLM servers...")
        self.existing_local_llm_dir_var = tk.StringVar(value="")
        self.existing_local_llm_model_var = tk.StringVar(value="")
        self.existing_local_llm_info_var = tk.StringVar(value="Choose an existing LocalLLM folder (containing llama-server & .gguf models) to reuse without re-downloading.")
        self._existing_local_llm_models: list[dict] = []
        self.hw_info_var = tk.StringVar(value="Detecting PC memory & GPU...")
        self.local_model_var = tk.StringVar(value="")
        self.hf_query_var = tk.StringVar(value="")
        self.custom_gguf_url_var = tk.StringVar(value="")
        self.cloud_prov_var = tk.StringVar(value="Google Gemini")
        self.cloud_key_var = tk.StringVar(value="")
        self.cloud_model_var = tk.StringVar(value="gemini-2.5-flash")
        self.llm_verify_var = tk.StringVar(value="")

        # Step 3 (Administrator / Developer Access — shown when Project Type != 'All Services')
        self.s3_wp_url_var = tk.StringVar(value="http://localhost/")
        self.s3_wp_src_var = tk.StringVar(value=initial_project_dir or eff_app_dir)
        self.s3_wp_user_var = tk.StringVar(value="")
        self.s3_wp_pw_var = tk.StringVar(value="")
        self.s3_wp_nm_var = tk.StringVar(value="")
        self.s3_wp_db_hp_var = tk.StringVar(value="127.0.0.1:3306")
        self.s3_wp_db_name_var = tk.StringVar(value="")
        self.s3_wp_db_user_var = tk.StringVar(value="root")
        self.s3_wp_db_pw_var = tk.StringVar(value="")
        self.s3_it_host_var = tk.StringVar(value="127.0.0.1")
        self.s3_it_proto_var = tk.StringVar(value="Localhost")
        self.s3_it_port_var = tk.StringVar(value="0")
        self.s3_it_user_var = tk.StringVar(value="")
        self.s3_it_pw_var = tk.StringVar(value="")
        self.s3_dev_src_var = tk.StringVar(value=initial_project_dir or eff_app_dir)
        self.s3_dev_ide_var = tk.StringVar(value="Embedded Cline / CLI")
        self.s3_dev_url_var = tk.StringVar(value="")
        self.s3_dev_tok_var = tk.StringVar(value="")
        self.step3_status_var = tk.StringVar(value="Complete Steps 1 & 2 to configure optional access details.")

        self._build_ui()
        self.apply_project_type(self.project_type_var.get(), subcategories=self._init_subcategories)
        self._refresh_dir_tip()
        self._sync_llm_mode_ui()
        self.project_dir_var.trace_add("write", lambda *_a: (self._refresh_software_for_project_selection(), self._refresh_dir_tip(), self._sync_step3_defaults(), self._sync_step_gating()))
        for _s2v in (self.custom_url_var, self.existing_model_var, self.existing_local_llm_dir_var, self.existing_local_llm_model_var, self.local_model_var, self.cloud_prov_var, self.cloud_key_var, self.cloud_model_var):
            _s2v.trace_add("write", lambda *_a: self._invalidate_step2())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._apply_fit_minsize()
        self._poll_job = self.after(100, self._poll_queue)
        if not self._start_hidden:
            # Reveal finished frame atomically after layout/sizing is 100% settled (zero visible control redraws)
            self.deiconify()
            self.update()
            try:
                self.attributes("-alpha", 1.0)
            except tk.TclError:
                pass
            self.after(150, self._start_llm_discovery)
            self.after(200, self._load_hardware_and_local_models)
            self.after(450, self._start_portable_update_check)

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
            text="Choose your Project Type and Target Project Folder — required Core & 3rd-Party software is selected automatically, then configure your primary AI model (LLM 1).",
            bg=UI_HDR_BG, fg="#333333", font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=(2, 0))

        # Direct main container (no unnecessary vertical scrollbar; sized cleanly to fit Step 1 + Step 2)
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=10, pady=(2, 4))
        self._scroll_cv = None
        self._scroll_body = body
        self._hdr_frame = hdr

        # Step 1: Project Type -> Target Project Folder -> Auto-Selected Core & 3rd-Party Software
        s1 = ttk.LabelFrame(body, text="  Step 1 — Project Type, Target Project Folder & Required Software  ", style="SetupStep.TLabelframe", padding=(8, 6))
        s1.pack(fill="x", pady=(0, 8))
        top = ttk.Frame(s1)
        top.pack(fill="x", pady=(0, 2))
        top.columnconfigure(1, weight=1)

        import hub_projects as _proj_ui
        ttk.Label(top, text="1. Project Type *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=2)
        pt_row = ttk.Frame(top)
        pt_row.grid(row=0, column=1, columnspan=2, sticky="ew", pady=2)
        pt_vals = list_setup_project_types(self._custom_project_types)
        if self.project_type_var.get().strip() and self.project_type_var.get().strip() not in pt_vals:
            pt_vals.append(self.project_type_var.get().strip())
        self.project_type_cb = ttk.Combobox(
            pt_row, textvariable=self.project_type_var, values=pt_vals, state="readonly",
        )
        self.project_type_cb.pack(side="left", fill="x", expand=True)
        self.project_type_cb.bind("<<ComboboxSelected>>", lambda _e: self.apply_project_type())
        self.proj_add_type_btn = tk.Button(
            pt_row, text="+", command=self._add_custom_project_type,
            font=("Segoe UI", 9, "bold"), relief="raised", bd=1, cursor="hand2",
            bg=BTN_BG, fg=BTN_FG, activebackground=BTN_ACT, width=3,
        )
        self.proj_add_type_btn.pack(side="right", padx=(4, 0))

        ttk.Label(top, text="Project Focus Areas:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="nw", padx=(0, 8), pady=(4, 2))
        self._proj_subcats_frame = ttk.Frame(top)
        self._proj_subcats_frame.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(2, 2))
        for _ci in range(3):
            self._proj_subcats_frame.columnconfigure(_ci, weight=1)

        ttk.Label(top, text="2. Target Project Folder *:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=2)
        self.project_dir_ent = ttk.Entry(top, textvariable=self.project_dir_var)
        self.project_dir_ent.grid(row=2, column=1, sticky="ew", padx=(0, 6), pady=2)
        self._make_btn(top, "Browse...", self._browse_project_dir, width=10).grid(row=2, column=2, sticky="e", pady=2)
        self._s1_top_frame = top

        tk.Label(s1, textvariable=self.ptype_summary_var, bg=UI_BG, fg="#1d4ed8", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(2, 1))
        tk.Label(s1, textvariable=self.dir_tip_var, bg=UI_BG, fg="#b45309", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

        pbar = ttk.Frame(s1)
        pbar.pack(fill="x", pady=(0, 4))
        ttk.Label(pbar, text="Quick Selection:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 8))
        self._make_btn(pbar, "Auto for Project Type", lambda: self.apply_project_type(), width=22).pack(side="left", padx=(0, 6))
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
                chk = ttk.Checkbutton(lf, text=f"{label} ({sz_hint})", variable=var, command=self._refresh_installed_states)
                chk.grid(row=row_i, column=0, sticky="w", pady=1)
                self._chk_widgets[cid] = chk
                slbl = tk.Label(lf, text="Pending", bg=UI_BG, fg="#555555", font=("Segoe UI", 8, "bold"), width=15, anchor="e")
                slbl.grid(row=row_i, column=1, sticky="e", padx=(4, 2))
                self._state_lbls[cid] = slbl

        s1_act = ttk.Frame(s1)
        s1_act.pack(fill="x", pady=(6, 0))
        self.install_btn = self._make_btn(s1_act, "1. Install / Update Software", self._start_install, width=26)
        self.install_btn.pack(side="left", padx=(0, 6))
        self.cancel_btn = self._make_btn(s1_act, "Cancel", self._cancel_install, width=10, state="disabled")
        self.cancel_btn.pack(side="left")

        # Step 2: Rationalised Primary AI Model (LLM 1) — locked until Step 1 completes
        s2 = ttk.LabelFrame(body, text="  Step 2 — Configure Primary AI Model (Complete Step 1 first)  ", style="SetupStep.TLabelframe", padding=(8, 6))
        s2.pack(fill="x", pady=(0, 4))
        self._step2_frame = s2
        mrow = ttk.Frame(s2)
        mrow.pack(fill="x", pady=(0, 4))
        self._llm_mode_row = mrow
        ttk.Radiobutton(mrow, text="Localhost / LAN Server", variable=self.llm_mode_var, value="existing", command=self._on_llm_mode_changed).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Use Existing LocalLLM", variable=self.llm_mode_var, value="existing_local_llm", command=self._on_use_existing_local_llm_radio).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Deploy LocalLLM & Download", variable=self.llm_mode_var, value="local_llm", command=self._on_llm_mode_changed).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mrow, text="Cloud AI (API Key)", variable=self.llm_mode_var, value="cloud", command=self._on_llm_mode_changed).pack(side="left")

        # 2a. Localhost / LAN Server (compact 2 rows: editable Server URL combobox + Model)
        self._llm_existing_f = ttk.Frame(s2)
        self._llm_existing_f.columnconfigure(1, weight=1)
        ttk.Label(self._llm_existing_f, text="Server URL *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        self.det_srv_cb = ttk.Combobox(self._llm_existing_f, textvariable=self.custom_url_var, values=[])
        self.det_srv_cb.grid(row=0, column=1, sticky="ew", padx=(0, 6), pady=2)
        self.det_srv_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_detected_server_selected())
        self._make_btn(self._llm_existing_f, "Scan / Test", self._scan_or_test_endpoint, width=13).grid(row=0, column=2, sticky="e", pady=2)
        ttk.Label(self._llm_existing_f, text="Model Name *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        self.existing_model_cb = ttk.Combobox(self._llm_existing_f, textvariable=self.existing_model_var, values=[])
        self.existing_model_cb.grid(row=1, column=1, columnspan=2, sticky="ew", pady=2)

        # 2b. Use Existing LocalLLM Folder (compact 2 rows: Folder picker + Model)
        self._llm_existing_local_f = ttk.Frame(s2)
        self._llm_existing_local_f.columnconfigure(1, weight=1)
        ttk.Label(self._llm_existing_local_f, text="LocalLLM Folder *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_existing_local_f, textvariable=self.existing_local_llm_dir_var).grid(row=0, column=1, sticky="ew", padx=(0, 6), pady=2)
        self.browse_existing_local_llm_btn = self._make_btn(
            self._llm_existing_local_f, "Browse Folder...", self._browse_existing_local_llm_dir, width=15,
        )
        self.browse_existing_local_llm_btn.grid(row=0, column=2, sticky="e", pady=2)
        ttk.Label(self._llm_existing_local_f, text="Model Name *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        self.existing_local_llm_model_cb = ttk.Combobox(
            self._llm_existing_local_f, textvariable=self.existing_local_llm_model_var, values=[], state="readonly",
        )
        self.existing_local_llm_model_cb.grid(row=1, column=1, columnspan=2, sticky="ew", pady=2)

        # 2c. Deploy LocalLLM & Download (compact 2 rows: Hardware-matched Model + unified HF Search / .gguf picker)
        self._llm_local_f = ttk.Frame(s2)
        self._llm_local_f.columnconfigure(1, weight=1)
        self._detected_hw: dict = {}
        ttk.Label(self._llm_local_f, text="Model:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        self.local_model_cb = ttk.Combobox(self._llm_local_f, textvariable=self.local_model_var, values=[], state="readonly")
        self.local_model_cb.grid(row=0, column=1, sticky="ew", padx=(0, 6), pady=2)
        self._make_btn(self._llm_local_f, "\u21bb Refresh", self._load_hardware_and_local_models, width=12).grid(row=0, column=2, sticky="e", pady=2)
        ttk.Label(self._llm_local_f, text="HF Search / .gguf:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_local_f, textvariable=self.custom_gguf_url_var).grid(row=1, column=1, sticky="ew", padx=(0, 6), pady=2)
        act_row = ttk.Frame(self._llm_local_f)
        act_row.grid(row=1, column=2, sticky="e", pady=2)
        self._local_act_row = act_row
        self._make_btn(act_row, "Search HF", self._search_hf_models, width=10).pack(side="left", padx=(0, 4))
        self.browse_gguf_btn = self._make_btn(act_row, "Browse .gguf...", self._browse_local_gguf, width=13)
        self.browse_gguf_btn.pack(side="left")

        # 2d. Cloud AI Provider (compact 2 rows: Provider + Model side-by-side, API Key below)
        self._llm_cloud_f = ttk.Frame(s2)
        self._llm_cloud_f.columnconfigure(1, weight=1)
        self._llm_cloud_f.columnconfigure(3, weight=1)
        ttk.Label(self._llm_cloud_f, text="Provider:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        cp_cb = ttk.Combobox(self._llm_cloud_f, textvariable=self.cloud_prov_var, values=list(_CLOUD_PROVIDERS.keys()), state="readonly")
        cp_cb.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=2)
        cp_cb.bind("<<ComboboxSelected>>", lambda _e: self.cloud_model_var.set(_CLOUD_PROVIDERS.get(self.cloud_prov_var.get(), ("openai", "", ""))[2]))
        ttk.Label(self._llm_cloud_f, text="Model *:", font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_cloud_f, textvariable=self.cloud_model_var).grid(row=0, column=3, sticky="ew", pady=2)
        ttk.Label(self._llm_cloud_f, text="API Key (DPAPI) *:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(self._llm_cloud_f, textvariable=self.cloud_key_var, show="*").grid(row=1, column=1, columnspan=3, sticky="ew", pady=2)

        # Unified Step 2 action bar (dedicated Configure / Deploy button + live status)
        s2_act = ttk.Frame(s2)
        s2_act.pack(fill="x", pady=(6, 0))
        self._step2_act_bar = s2_act
        self.step2_apply_btn = self._make_btn(s2_act, "2. Configure / Deploy AI Model", self._apply_step2_llm, width=28, state="disabled")
        self.step2_apply_btn.pack(side="left", padx=(0, 10))
        self.deploy_local_btn = self.step2_apply_btn
        self.llm_verify_lbl = tk.Label(s2_act, textvariable=self.llm_verify_var, bg=UI_BG, fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w")
        self.llm_verify_lbl.pack(side="left", fill="x", expand=True)

        # Step 3: Simple Administrator / Developer Access (hidden when 'All Services' is selected)
        self._build_step3_ui(body, _proj_ui.PREFERRED_IDES)

        # Progress + compact log
        self._prog_f = ttk.Frame(self)
        self._prog_f.pack(fill="x", padx=10, pady=(0, 4))
        self.progress = ttk.Progressbar(self._prog_f, mode="determinate", maximum=100, style=PROGRESS_BAR_STYLE)
        self.progress.pack(fill="x")
        ttk.Label(self._prog_f, textvariable=self.status_var, font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))

        self.log_box = scrolledtext.ScrolledText(
            self, height=3, bg=UI_CARD_BG, fg="#000000", font=("Consolas", 8), state="disabled", wrap="word",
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
        self.launch_btn = self._make_btn(self._btns_f, "Launch AI Primer Agent", self._save_and_launch, width=26, state="disabled")
        self.launch_btn.pack(side="left")
        self._make_btn(self._btns_f, "Close", self._on_close, width=10).pack(side="right")

    def _build_step3_ui(self, body: ttk.Frame, preferred_ides: tuple[str, ...]) -> None:
        """Build compact, Project-Type-specific Step 3 panel for Administrator / Developer Access."""
        s3 = ttk.LabelFrame(body, text="  Step 3 — Administrator / Developer Access (Complete Steps 1 & 2 first)  ", style="SetupStep.TLabelframe", padding=(8, 4))
        s3.pack(fill="x", pady=(0, 4))
        self._step3_frame = s3
        f9b = ("Segoe UI", 9, "bold")

        def _grid_frame() -> ttk.Frame:
            fr = ttk.Frame(s3)
            fr.columnconfigure(1, weight=1)
            fr.columnconfigure(3, weight=1)
            return fr

        def _pair(parent: ttk.Frame, r: int, c: int, v1: tk.StringVar, v2: tk.StringVar, s2: str = "") -> None:
            fr = ttk.Frame(parent)
            fr.grid(row=r, column=c, sticky="ew", padx=((0, 10) if c == 1 else (0, 0)), pady=2)
            ttk.Entry(fr, textvariable=v1, width=13).pack(side="left", fill="x", expand=True, padx=(0, 4))
            ttk.Entry(fr, textvariable=v2, show=s2, width=13).pack(side="left", fill="x", expand=True)

        # 3a. WordPress & Websites (3 simple rows: Web Server + Source Folder, WP Admin + Novamira, LAMP/DB)
        wp = _grid_frame()
        self._s3_wp_f = wp
        ttk.Label(wp, text="Site URL / Host:Port:", font=f9b).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(wp, textvariable=self.s3_wp_url_var).grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=2)
        ttk.Label(wp, text="Website Source Folder:", font=f9b).grid(row=0, column=2, sticky="w", padx=(0, 6), pady=2)
        r0 = ttk.Frame(wp)
        r0.grid(row=0, column=3, sticky="ew", pady=2)
        ttk.Entry(r0, textvariable=self.s3_wp_src_var).pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._make_btn(r0, "Browse...", lambda: self._browse_step3_dir(self.s3_wp_src_var, "Select Website Source Folder"), width=9).pack(side="right")
        ttk.Label(wp, text="WP Admin User / Pass:", font=f9b).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        _pair(wp, 1, 1, self.s3_wp_user_var, self.s3_wp_pw_var, "*")
        ttk.Label(wp, text="Novamira URL / Token:", font=f9b).grid(row=1, column=2, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(wp, textvariable=self.s3_wp_nm_var).grid(row=1, column=3, sticky="ew", pady=2)
        ttk.Label(wp, text="DB Host:Port / Name:", font=f9b).grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        _pair(wp, 2, 1, self.s3_wp_db_hp_var, self.s3_wp_db_name_var)
        ttk.Label(wp, text="DB User / Pass (DPAPI):", font=f9b).grid(row=2, column=2, sticky="w", padx=(0, 6), pady=2)
        _pair(wp, 2, 3, self.s3_wp_db_user_var, self.s3_wp_db_pw_var, "*")

        self._build_step3_it_and_dev_panes(s3, _grid_frame, f9b, preferred_ides)

        s3_act = ttk.Frame(s3)
        s3_act.pack(fill="x", pady=(4, 0))
        self._step3_act_bar = s3_act
        self.step3_save_btn = self._make_btn(s3_act, "3. Save Access Config", self._apply_step3_access, width=22, state="disabled")
        self.step3_save_btn.pack(side="left", padx=(0, 6))
        self.step3_detect_btn = self._make_btn(s3_act, "Auto-Detect", self._redetect_step3_defaults, width=12, state="disabled")
        self.step3_detect_btn.pack(side="left", padx=(0, 6))
        self.step3_skip_btn = self._make_btn(s3_act, "Skip for Now", self._skip_step3, width=13, state="disabled")
        self.step3_skip_btn.pack(side="left", padx=(0, 10))
        tk.Label(s3_act, textvariable=self.step3_status_var, bg=UI_BG, fg="#1e7a46", font=("Segoe UI", 8, "bold"), anchor="w").pack(side="left", fill="x", expand=True)

    def _build_step3_it_and_dev_panes(self, s3: ttk.LabelFrame, grid_frame, f9b: tuple, preferred_ides: tuple[str, ...]) -> None:
        # 3b. IT Services (2 simple rows: Target Host/Protocol/Port + Admin Credentials)
        it = grid_frame()
        self._s3_it_f = it
        ttk.Label(it, text="Target Host / IP:", font=f9b).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(it, textvariable=self.s3_it_host_var).grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=2)
        ttk.Label(it, text="Protocol / Port:", font=f9b).grid(row=0, column=2, sticky="w", padx=(0, 6), pady=2)
        ipr = ttk.Frame(it)
        ipr.grid(row=0, column=3, sticky="ew", pady=2)
        self._s3_it_proto_cb = ttk.Combobox(ipr, textvariable=self.s3_it_proto_var, state="readonly", values=("Localhost", "WinRM / PowerShell (:5985)", "OpenSSH (:22)", "RDP (:3389)"))
        self._s3_it_proto_cb.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._s3_it_proto_cb.bind("<<ComboboxSelected>>", lambda _e: self.s3_it_port_var.set({"Localhost": "0", "WinRM / PowerShell (:5985)": "5985", "OpenSSH (:22)": "22", "RDP (:3389)": "3389"}.get(self.s3_it_proto_var.get(), "22")))
        ttk.Entry(ipr, textvariable=self.s3_it_port_var, width=7).pack(side="right")
        ttk.Label(it, text="Admin Username:", font=f9b).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(it, textvariable=self.s3_it_user_var).grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=2)
        ttk.Label(it, text="Admin Password (DPAPI):", font=f9b).grid(row=1, column=2, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(it, textvariable=self.s3_it_pw_var, show="*").grid(row=1, column=3, sticky="ew", pady=2)

        # 3c. Software Application / Custom Project Type (2 simple rows)
        dv = grid_frame()
        self._s3_dev_f = dv
        ttk.Label(dv, text="Source Code Folder:", font=f9b).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        dr0 = ttk.Frame(dv)
        dr0.grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=2)
        ttk.Entry(dr0, textvariable=self.s3_dev_src_var).pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._make_btn(dr0, "Browse...", lambda: self._browse_step3_dir(self.s3_dev_src_var, "Select Source Code Folder"), width=9).pack(side="right")
        ttk.Label(dv, text="Code Editor / IDE:", font=f9b).grid(row=0, column=2, sticky="w", padx=(0, 6), pady=2)
        self._s3_dev_ide_cb = ttk.Combobox(dv, textvariable=self.s3_dev_ide_var, state="readonly", values=list(preferred_ides))
        self._s3_dev_ide_cb.grid(row=0, column=3, sticky="ew", pady=2)
        ttk.Label(dv, text="Dev Server / DB URL:", font=f9b).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(dv, textvariable=self.s3_dev_url_var).grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=2)
        ttk.Label(dv, text="Dev Token / Pass (DPAPI):", font=f9b).grid(row=1, column=2, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(dv, textvariable=self.s3_dev_tok_var, show="*").grid(row=1, column=3, sticky="ew", pady=2)

    def _apply_fit_minsize(self) -> None:
        """Compute & apply minimum window size invisibly without mutating checkboxes or triggering redundant redraws."""
        self.update_idletasks()
        max_body_w = self._scroll_body.winfo_reqwidth()
        max_body_h = self._scroll_body.winfo_reqheight()
        orig_mode = self.llm_mode_var.get()
        orig_pt = self.project_type_var.get()
        self._measuring_layout = True
        try:
            # Measure worst-case Step 3 height across Project Types (independent of Step 2 modes)
            for pt_probe in ("WordPress & Websites", "IT Services", "Software Application"):
                self.project_type_var.set(pt_probe)
                self._sync_step3_ui()
                self.update_idletasks()
                max_body_w = max(max_body_w, self._scroll_body.winfo_reqwidth())
                max_body_h = max(max_body_h, self._scroll_body.winfo_reqheight())
            # Measure worst-case Step 2 height across LLM modes (with tallest Step 3 mounted)
            self.project_type_var.set("WordPress & Websites")
            self._sync_step3_ui()
            for m in ("existing", "existing_local_llm", "local_llm", "cloud"):
                self.llm_mode_var.set(m)
                self._sync_llm_mode_ui()
                self.update_idletasks()
                max_body_w = max(max_body_w, self._scroll_body.winfo_reqwidth())
                max_body_h = max(max_body_h, self._scroll_body.winfo_reqheight())
            self.project_type_var.set(orig_pt)
            self.llm_mode_var.set(orig_mode)
            self._sync_llm_mode_ui()
            self._sync_step3_ui()
            self.update_idletasks()
        finally:
            self._measuring_layout = False

        chrome_h = (
            self._hdr_frame.winfo_reqheight()
            + self._prog_f.winfo_reqheight()
            + self.log_box.winfo_reqheight()
            + self._disc_lbl.winfo_reqheight()
            + self._btns_f.winfo_reqheight()
            + 30
        )
        needed_w = max(1060, max_body_w + 36)
        needed_h = max(760, max_body_h + chrome_h)
        try:
            scr_w = max(800, int(self.winfo_screenwidth() or 1920) - 40)
            scr_h = max(640, int(self.winfo_screenheight() or 1080) - 70)
        except Exception:
            scr_w, scr_h = 1880, 1010
        fit_w = min(needed_w, scr_w)
        fit_h = min(needed_h, scr_h)
        if getattr(self, "_scroll_cv", None) is not None:
            self._scroll_cv.configure(height=min(max_body_h + 8, max(260, fit_h - chrome_h)))
        self._fit_minsize = (fit_w, fit_h)
        self.minsize(fit_w, fit_h)
        pos_x = max(10, (scr_w + 40 - fit_w) // 2)
        pos_y = max(10, (scr_h + 40 - fit_h) // 2)
        self.geometry(f"{fit_w}x{fit_h}+{pos_x}+{pos_y}")

    def _is_step1_complete(self) -> bool:
        """Return True once all required Step 1 core runtimes (Python/Thonny, Node.js, Cline) are present."""
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
        pdir = self.project_dir_var.get().strip() or str(tdir)
        ex = detect_existing_software(tdir, project_dir=pdir, include_system=self._detect_system_sw)
        self._existing_sw = ex
        return all(bool((ex.get(cid) or {}).get("installed")) for cid in ("thonny", "nodejs", "cline"))

    def _invalidate_step2(self) -> None:
        if getattr(self, "_step2_complete", False):
            self._step2_complete = False
            self._step2_configured_slot = None
            self._step2_configured_key = ""
            self._step3_complete = False
            self._sync_step_gating()

    def _set_subtree_enabled(self, parent: tk.Misc, enabled: bool) -> None:
        for ch in parent.winfo_children():
            cls = ch.winfo_class()
            if cls in ("TFrame", "Frame", "TLabelframe", "Labelframe"):
                self._set_subtree_enabled(ch, enabled)
                continue
            if cls in ("TLabel", "Label"):
                continue
            try:
                if cls == "TCombobox":
                    ro = ch in (
                        getattr(self, "existing_local_llm_model_cb", None),
                        getattr(self, "local_model_cb", None),
                        getattr(self, "_s3_it_proto_cb", None),
                        getattr(self, "_s3_dev_ide_cb", None),
                    ) or (str(ch.cget("textvariable")) == str(self.cloud_prov_var))
                    ch.configure(state=("readonly" if (enabled and ro) else ("normal" if enabled else "disabled")))
                else:
                    ch.configure(state=("normal" if enabled else "disabled"))
            except tk.TclError:
                pass

    def _step3_required(self) -> bool:
        """Step 3 captures service access configuration unless 'All Services' is selected."""
        return self.project_type_var.get().strip() != ALL_SERVICES_PROJECT_TYPE

    def _browse_step3_dir(self, var: tk.StringVar, title: str) -> None:
        chosen = filedialog.askdirectory(title=title, initialdir=var.get() or self.project_dir_var.get() or str(default_install_dir()))
        if chosen:
            var.set(chosen)
            if var is self.s3_wp_src_var:
                self._sync_step3_defaults(source_override=chosen)

    def _redetect_step3_defaults(self) -> None:
        pt = self.project_type_var.get().strip()
        src_ov = self.s3_wp_src_var.get().strip() if pt == "WordPress & Websites" else ""
        self._sync_step3_defaults(source_override=src_ov)

    def _sync_step3_defaults(self, source_override: str = "") -> dict[str, object]:
        """Auto-populate Step 3 fields by reading Apache/Nginx/XAMPP/MySQL/PHP/WordPress/Project configs (read-only)."""
        import hub_access_discovery as had

        pdir_str = self.project_dir_var.get().strip()
        if not pdir_str:
            return {}
        pt = self.project_type_var.get().strip() or "IT Services"
        if pt == ALL_SERVICES_PROJECT_TYPE:
            return {}
        det = had.discover_step3_access_defaults(
            pdir_str, pt, include_system=self._detect_system_sw, source_folder_override=source_override,
        )
        if pt == "WordPress & Websites":
            if det.get("site_url"):
                self.s3_wp_url_var.set(str(det["site_url"]))
            if det.get("source_folder"):
                self.s3_wp_src_var.set(str(det["source_folder"]))
            if det.get("db_host_port"):
                self.s3_wp_db_hp_var.set(str(det["db_host_port"]))
            self.s3_wp_db_name_var.set(str(det.get("db_name") or ""))
            if det.get("db_user"):
                self.s3_wp_db_user_var.set(str(det["db_user"]))
            self.s3_wp_db_pw_var.set(str(det.get("db_password") or ""))
            if det.get("novamira_endpoint"):
                self.s3_wp_nm_var.set(str(det["novamira_endpoint"]))
        elif pt == "IT Services":
            if det.get("it_host"):
                self.s3_it_host_var.set(str(det["it_host"]))
            if det.get("it_protocol"):
                self.s3_it_proto_var.set(str(det["it_protocol"]))
            if det.get("it_port") is not None:
                self.s3_it_port_var.set(str(det["it_port"]))
            if det.get("it_admin_user"):
                self.s3_it_user_var.set(str(det["it_admin_user"]))
        else:
            if det.get("dev_source_folder"):
                self.s3_dev_src_var.set(str(det["dev_source_folder"]))
            if det.get("dev_ide"):
                self.s3_dev_ide_var.set(str(det["dev_ide"]))
            if det.get("dev_endpoint"):
                self.s3_dev_url_var.set(str(det["dev_endpoint"]))
        srcs = [str(x) for x in (det.get("sources") or []) if str(x).strip()]
        self._step3_detected_sources = srcs
        if srcs and not self._step3_complete:
            self.step3_status_var.set(f"Auto-detected from {', '.join(srcs[:4])}")
        return det

    def _sync_step3_ui(self) -> None:
        """Show Step 3 for specific Project Types (matching active type's fields); hide it for 'All Services'."""
        if not hasattr(self, "_step3_frame"):
            return
        if not self._step3_required():
            for pane in (self._s3_wp_f, self._s3_it_f, self._s3_dev_f):
                if pane.winfo_manager():
                    pane.pack_forget()
            if self._step3_frame.winfo_manager():
                self._step3_frame.pack_forget()
            return
        if not self._step3_frame.winfo_manager():
            self._step3_frame.pack(fill="x", pady=(0, 4))
        pt = self.project_type_var.get().strip()
        active = self._s3_wp_f if pt == "WordPress & Websites" else (self._s3_it_f if pt == "IT Services" else self._s3_dev_f)
        for pane in (self._s3_wp_f, self._s3_it_f, self._s3_dev_f):
            if pane is not active and pane.winfo_manager():
                pane.pack_forget()
        if not active.winfo_manager():
            active.pack(fill="x", before=self._step3_act_bar)

    def _collect_step3_config(self) -> dict[str, str]:
        pt = self.project_type_var.get().strip()
        if pt == "WordPress & Websites":
            return {
                "site_url": self.s3_wp_url_var.get(), "source_folder": self.s3_wp_src_var.get(),
                "wp_admin_user": self.s3_wp_user_var.get(), "wp_admin_password": self.s3_wp_pw_var.get(),
                "novamira_endpoint": self.s3_wp_nm_var.get(),
                "db_host_port": self.s3_wp_db_hp_var.get(), "db_name": self.s3_wp_db_name_var.get(),
                "db_user": self.s3_wp_db_user_var.get(), "db_password": self.s3_wp_db_pw_var.get(),
            }
        if pt == "IT Services":
            return {
                "it_host": self.s3_it_host_var.get(), "it_protocol": self.s3_it_proto_var.get(),
                "it_port": self.s3_it_port_var.get(), "it_admin_user": self.s3_it_user_var.get(),
                "it_admin_password": self.s3_it_pw_var.get(),
            }
        return {
            "dev_source_folder": self.s3_dev_src_var.get(), "dev_ide": self.s3_dev_ide_var.get(),
            "dev_endpoint": self.s3_dev_url_var.get(), "dev_token": self.s3_dev_tok_var.get(),
        }

    def _apply_step3_access(self) -> None:
        if self._busy or not (self._is_step1_complete() and self._step2_complete):
            return
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
        pt = self.project_type_var.get().strip() or "IT Services"
        try:
            res = save_step3_access_config(tdir, pt, self._collect_step3_config(), log=self._append_log)
            sec_cnt = len(res.get("secrets_saved") or [])
            sec_txt = f" ({sec_cnt} encrypted in DPAPI)" if sec_cnt else ""
            self._step3_complete = True
            self.step3_status_var.set(f"\u2713 Saved {pt} access config{sec_txt}. Ready to Launch!")
            self.status_var.set("Steps 1, 2 & 3 complete! Click 'Launch AI Primer Agent'.")
            self._sync_step_gating()
        except Exception as exc:
            self.step3_status_var.set(f"Save failed: {exc}")
            self._append_log(f"[WARN] Step 3 access config error: {exc}")

    def _skip_step3(self) -> None:
        if self._busy or not (self._is_step1_complete() and self._step2_complete):
            return
        self._step3_complete = True
        self.step3_status_var.set("Skipped — you can configure access details anytime in Project Explorer.")
        self.status_var.set("Ready to launch! Click 'Launch AI Primer Agent'.")
        self._sync_step_gating()

    def _sync_step_gating(self) -> None:
        """Enforce progressive wizard flow: Step 1 -> Step 2 -> Step 3 (unless All Services) -> Launch."""
        if not hasattr(self, "_step2_frame"):
            return
        s1_done = self._is_step1_complete()
        s2_done = bool(s1_done and self._step2_complete)
        s3_req = self._step3_required()
        s3_done = (not s3_req) or bool(s2_done and self._step3_complete)
        try:
            self._step2_frame.configure(
                text=(
                    "  Step 2 — Configure Primary AI Model (LLM 1 — Ready \u2713)  " if s2_done
                    else ("  Step 2 — Configure Primary AI Model (LLM 1)  " if s1_done
                          else "  Step 2 — Configure Primary AI Model (Complete Step 1 first)  ")
                ),
            )
            self._set_subtree_enabled(self._step2_frame, s1_done and (not self._busy))
            if not s1_done:
                self.llm_verify_var.set("Complete Step 1 first to unlock AI model configuration.")
            elif not self._step2_complete and self.llm_verify_var.get().startswith("Complete Step 1"):
                self.llm_verify_var.set("Configure your AI model and click '2. Configure / Deploy AI Model'.")
            if hasattr(self, "_step3_frame") and s3_req:
                pt = self.project_type_var.get().strip() or "Project"
                self._step3_frame.configure(
                    text=(
                        f"  Step 3 — {pt}: Administrator / Developer Access (Ready \u2713)  " if s3_done
                        else (f"  Step 3 — {pt}: Administrator / Developer Access (Optional — Save or Skip)  " if s2_done
                              else "  Step 3 — Administrator / Developer Access (Complete Steps 1 & 2 first)  ")
                    ),
                )
                self._set_subtree_enabled(self._step3_frame, s2_done and (not self._busy))
                det_srcs = getattr(self, "_step3_detected_sources", [])
                if not s2_done:
                    if det_srcs:
                        self.step3_status_var.set(f"Auto-detected ({', '.join(det_srcs[:3])}) — finish Steps 1 & 2 to save.")
                    else:
                        self.step3_status_var.set("Complete Steps 1 & 2 to configure optional access details.")
                elif not self._step3_complete:
                    if det_srcs:
                        self.step3_status_var.set(f"Auto-detected from {', '.join(det_srcs[:4])} — review & Save or Skip.")
                    elif self.step3_status_var.get().startswith("Complete Steps"):
                        self.step3_status_var.set("Enter access details & click '3. Save Access Config', or 'Skip for Now'.")
            all_ready = bool(s1_done and s2_done and s3_done and not self._busy)
            if hasattr(self, "launch_btn"):
                self.launch_btn.configure(state=("normal" if all_ready else "disabled"))
            if all_ready and not getattr(self, "_measuring_layout", False):
                tdir_sc = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
                if str(tdir_sc) != getattr(self, "_shortcut_created_for", "") and (tdir_sc / "AI_Primer_Agent.exe").is_file():
                    self._shortcut_created_for = str(tdir_sc)
                    lnk_sc = _hp.ensure_app_launch_shortcut(tdir_sc)
                    if lnk_sc is not None:
                        self._append_log(f"[+] Created copyable shortcut: {lnk_sc.name} (copy to any project folder).")
        except tk.TclError:
            pass

    def _refresh_dir_tip(self) -> None:
        raw = self.project_dir_var.get().strip()
        if raw and is_downloads_or_temp_dir(Path(raw)):
            self.dir_tip_var.set("Tip: Target Project Folder is inside Downloads / Desktop / Temp — click Browse... to choose your Project Folder (AI_Primer_Agent.exe and all required tools will be installed there).")
        else:
            self.dir_tip_var.set("")

    def _on_llm_mode_changed(self) -> None:
        self._invalidate_step2()
        self._sync_llm_mode_ui()

    def _scan_or_test_endpoint(self) -> None:
        url = self.custom_url_var.get().strip()
        if url and ("http://" in url.lower() or "https://" in url.lower() or ":" in url):
            self._test_custom_endpoint()
        else:
            self._start_llm_discovery()

    def _apply_step2_llm(self) -> bool:
        """Execute Step 2: deploy/validate/save LLM 1 and unlock 'Launch AI Primer Agent' on success."""
        if self._busy:
            return False
        if not self._is_step1_complete():
            if not self._start_hidden:
                messagebox.showwarning("Step 1 Required", "Complete Step 1 (Install / Update Software) before configuring Step 2.", parent=self)
            return False
        mode = self.llm_mode_var.get()
        if mode == "local_llm":
            self._deploy_local_llm_and_model()
            return True
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
        ptype = self.project_type_var.get().strip() or "IT Services"
        pdir_raw = self.project_dir_var.get().strip() or str(tdir)
        slot_cfg, api_key, err = self.build_llm1_config()
        if err or not slot_cfg:
            if not self._start_hidden:
                messagebox.showwarning("LLM 1 Required", err or "Complete the required AI Model fields.", parent=self)
            self.llm_verify_var.set(err or "Complete the required AI Model fields.")
            return False
        detected_paths = {
            cid: {"scope": info["scope"], "path": info["path"]}
            for cid, info in self._existing_sw.items()
            if info.get("installed") and info.get("scope") in ("project", "system") and info.get("path")
        }
        try:
            stage_core_suite_files(tdir, self._append_log)
            finalize_default_root_project(
                tdir,
                self._append_log,
                llm1_cfg=slot_cfg,
                api_key=api_key,
                project_type=ptype,
                project_dir=pdir_raw,
                subcategories=self.get_selected_subcategories(),
                custom_project_types=self._custom_project_types,
                detected_tools=detected_paths or None,
            )
            finalize_portable_mcp_wiring(tdir, self._append_log)
        except Exception as ex:
            if not self._start_hidden:
                messagebox.showerror("Step 2 Error", f"Could not configure AI Model:\n\n{ex}", parent=self)
            self.llm_verify_var.set(f"Error: {ex}")
            return False
        self._step2_configured_slot = dict(slot_cfg)
        self._step2_configured_key = str(api_key or "")
        self._step2_complete = True
        next_hint = "complete or skip Step 3 below." if self._step3_required() else "click Launch AI Primer Agent."
        self.llm_verify_var.set(f"\u2713 Ready: {slot_cfg['name']} ({slot_cfg['model']}) — {next_hint}")
        self.status_var.set(f"Step 1 & Step 2 complete — {next_hint}")
        self.progress.configure(value=100)
        self._sync_step_gating()
        return True

    def _on_use_existing_local_llm_radio(self) -> None:
        self._invalidate_step2()
        self._sync_llm_mode_ui()
        if (not self._start_hidden) and (not self.existing_local_llm_dir_var.get().strip()):
            self.after(20, self._browse_existing_local_llm_dir)

    def _browse_existing_local_llm_dir(self) -> None:
        picked = filedialog.askdirectory(
            parent=self,
            title="Select Existing LocalLLM Server Folder",
            initialdir=self.existing_local_llm_dir_var.get().strip() or self.dir_var.get().strip() or None,
        )
        if not picked:
            return
        res = self.apply_existing_local_llm_folder(picked)
        if not res.get("ok"):
            messagebox.showwarning("Existing LocalLLM Not Found", str(res.get("detail") or "Invalid LocalLLM folder."), parent=self)

    def apply_existing_local_llm_folder(self, folder: str | Path) -> dict:
        """Validate & configure the application to use a user-selected existing LocalLLM directory."""
        import hub_portable_llm as pllm

        tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
        res = pllm.configure_existing_local_llm_dir(tdir, folder)
        if not res.get("ok"):
            self.existing_local_llm_info_var.set(str(res.get("detail") or "Could not locate llama-server in selected folder."))
            return res
        self.llm_mode_var.set("existing_local_llm")
        self._sync_llm_mode_ui()
        self.existing_local_llm_dir_var.set(str(res["local_llm_dir"]))
        models = list(res.get("models") or [])
        self._existing_local_llm_models = models
        aliases = [str(m.get("alias") or Path(str(m.get("filename") or "")).stem) for m in models]
        self.existing_local_llm_model_cb.configure(values=aliases)
        act_alias = str(res.get("active_alias") or (aliases[0] if aliases else ""))
        self.existing_local_llm_model_var.set(act_alias)
        if "portable_llm" in self._chk_vars:
            self._chk_vars["portable_llm"].set(False)
        self._refresh_installed_states()
        info_txt = str(res.get("detail") or f"Using existing LocalLLM at {res['local_llm_dir']}")
        self.existing_local_llm_info_var.set(info_txt)
        self.llm_verify_var.set(f"Ready: {info_txt} (Port :{res.get('port', pllm.DEFAULT_PORT)})")
        return res

    def _sync_llm_mode_ui(self) -> None:
        mode = self.llm_mode_var.get()
        target_f = (
            self._llm_existing_local_f if mode == "existing_local_llm"
            else (self._llm_local_f if mode == "local_llm"
                  else (self._llm_cloud_f if mode == "cloud" else self._llm_existing_f))
        )
        for f in (self._llm_existing_f, self._llm_existing_local_f, self._llm_local_f, self._llm_cloud_f):
            if f is not target_f and f.winfo_manager():
                f.pack_forget()
        act_anchor = getattr(self, "_step2_act_bar", None)
        pack_kw = {"fill": "x", "pady": (2, 2)}
        if act_anchor is not None and act_anchor.winfo_manager():
            pack_kw["before"] = act_anchor
        if not target_f.winfo_manager():
            target_f.pack(**pack_kw)
        if getattr(self, "_measuring_layout", False):
            return
        if mode == "local_llm":
            if "portable_llm" in self._chk_vars and not (self._existing_sw.get("portable_llm") or {}).get("installed"):
                self._chk_vars["portable_llm"].set(True)
                self.ptype_summary_var.set(
                    describe_project_type_requirements(
                        self.project_type_var.get(),
                        subcategories=self.get_selected_subcategories(),
                        include_local_llm=True,
                    )
                )
        if hasattr(self, "_step2_frame"):
            self._sync_step_gating()

    def _start_portable_update_check(self) -> None:
        """Quietly check if any already-installed portable tools have upstream updates available."""
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
        if not (tdir / "Software").is_dir():
            return

        def _chk():
            try:
                import hub_installer as inst
                res = inst.check_updates(tdir, force=False)
                upds = {cid for cid, info in (res or {}).items() if isinstance(info, dict) and info.get("has_update")}
            except Exception:
                upds = set()
            self._q.put(("updates_checked", upds))

        threading.Thread(target=_chk, daemon=True).start()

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
        sel = self.custom_url_var.get().strip()
        srv = next((s for s in self._detected_servers if sel in (f"{s['name']} — {s['base_url']}", s["base_url"])), None)
        if not srv:
            return
        self.custom_url_var.set(srv["base_url"])
        models = list(srv.get("models") or [])
        self.existing_model_cb.configure(values=models)
        if models:
            self.existing_model_var.set(models[0])
            self.llm_verify_var.set(f"Detected {srv['name']} ({len(models)} model(s)) — click '2. Configure / Deploy AI Model'.")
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
        q = (self.custom_gguf_url_var.get().strip() or self.hf_query_var.get().strip())
        if not q:
            self.llm_verify_var.set("Enter a Hugging Face search term or 'owner/repo' (e.g. gemma-4, qwen3) in HF Search / .gguf.")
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
            det_match = next(
                (s for s in (self._detected_servers or []) if str(s.get("base_url") or "").strip().rstrip("/").lower() == norm.rstrip("/").lower()),
                None,
            )
            if det_match and str(det_match.get("name") or "").strip():
                srv_name = str(det_match["name"]).strip()
            else:
                known_loc = {1234: "LM Studio", 11434: "Ollama", 1337: "Jan"}
                if is_loc and port in known_loc:
                    srv_name = f"{known_loc[port]} (:{port})"
                else:
                    srv_name = f"{'Local' if is_loc else f'LAN ({host})'} LLM (:{port})"
            return {
                "name": srv_name,
                "tier": tier, "provider": "openai", "base_url": norm, "model": mdl,
            }, "", ""
        if mode == "existing_local_llm":
            tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
            folder = self.existing_local_llm_dir_var.get().strip()
            if not folder:
                return None, "", "Click 'Select LocalLLM Folder...' to choose where your existing LocalLLM server is located."
            import hub_portable_llm as pllm
            pref_m = self.existing_local_llm_model_var.get().strip()
            cfg_res = pllm.configure_existing_local_llm_dir(tdir, folder, preferred_model=pref_m)
            if not cfg_res.get("ok"):
                return None, "", str(cfg_res.get("detail") or "Selected folder does not contain a valid LocalLLM server.")
            if not cfg_res.get("slot1_cfg"):
                return None, "", "No .gguf models were found in the selected LocalLLM folder. Add a .gguf model or use 'Deploy LocalLLM & Download Model'."
            return dict(cfg_res["slot1_cfg"]), "", ""
        if mode == "local_llm":
            tdir = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
            import hub_portable_llm as pllm
            dl = pllm.list_downloaded_models(tdir)
            sel = self._local_models_map.get(self.local_model_var.get().strip())
            fname = str((sel or {}).get("filename") or (dl[0]["filename"] if dl else ""))
            if not fname or not (pllm.models_dir(tdir) / fname).is_file():
                return None, "", "Click 'Deploy LocalLLM & Download' first so a local GGUF model is ready for LLM 1."
            stem = Path(fname).stem
            man = pllm.load_manifest(tdir)
            lport = int(man.get("port") or pllm.DEFAULT_PORT)
            return {
                "name": f"LocalLLM (llama-server :{lport})",
                "tier": "Local", "provider": "openai", "base_url": f"http://127.0.0.1:{lport}/v1", "model": stem,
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

    def get_selected_subcategories(self) -> list[str]:
        return [name for name, v in self._proj_subcat_vars.items() if bool(v.get())]

    def _render_project_subcategories(self, selected: list[str] | tuple[str, ...] | None = None) -> None:
        """Render Project Explorer's 3-column Project Focus Areas checkboxes for the active Project Type."""
        import hub_projects as proj

        if not hasattr(self, "_proj_subcats_frame") or not self._proj_subcats_frame.winfo_exists():
            return
        hi_pt = self.project_type_var.get().strip() or "IT Services"
        is_all = (hi_pt.lower() == ALL_SERVICES_PROJECT_TYPE.lower())
        opts = list(proj.HIGH_LEVEL_PROJECT_TYPES) if is_all else proj.list_subcategories_for_type(hi_pt)
        if selected is None:
            cur_sel = set(opts) if is_all else {s for s in self.get_selected_subcategories() if s in opts}
        else:
            cur_sel = {s for s in selected if s in opts}
        if not cur_sel and opts:
            cur_sel = set(opts) if is_all else {opts[0]}
        for ch in list(self._proj_subcats_frame.winfo_children()):
            try:
                ch.destroy()
            except Exception:
                pass
        self._proj_subcat_vars.clear()
        for idx, name in enumerate(opts):
            v = tk.BooleanVar(value=(name in cur_sel))
            self._proj_subcat_vars[name] = v
            cb = ttk.Checkbutton(
                self._proj_subcats_frame, text=name, variable=v,
                command=self._refresh_software_for_project_selection,
            )
            cb.grid(row=idx // 3, column=idx % 3, sticky="w", padx=(0, 8), pady=1)

    def _add_custom_project_type(self, custom_name: str | None = None) -> str:
        """Allow the user to add a new custom high-level Project Type (identical to Project Explorer)."""
        import hub_projects as proj

        if custom_name is None:
            from tkinter import simpledialog
            custom_name = simpledialog.askstring(
                "Add Custom Project Type",
                "Enter a new high-level Project Type (e.g. Data & AI, IoT & Automation):",
                parent=self,
            ) or ""
        clean = str(custom_name or "").strip()
        if not clean:
            return ""
        if clean not in self._custom_project_types and clean not in proj.HIGH_LEVEL_PROJECT_TYPES and clean != ALL_SERVICES_PROJECT_TYPE:
            self._custom_project_types.append(clean)
        vals = list_setup_project_types(self._custom_project_types)
        self.project_type_cb.configure(values=vals)
        self.apply_project_type(clean)
        return clean

    def _refresh_software_for_project_selection(self) -> list[str]:
        """Scan existing software: keep found tools checked & read-only (never overwritten unless update available) and select missing required tools."""
        pt = self.project_type_var.get().strip() or "IT Services"
        subs = self.get_selected_subcategories()
        want_local = (self.llm_mode_var.get() == "local_llm")
        tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
        pdir = self.project_dir_var.get().strip() or str(tdir)
        self._existing_sw = detect_existing_software(tdir, project_dir=pdir, include_system=self._detect_system_sw)
        required = components_for_project_type(pt, subcategories=subs, include_local_llm=want_local)
        existing_ids = {cid for cid, info in self._existing_sw.items() if info.get("installed")}
        to_install = [cid for cid in required if cid not in existing_ids]
        # Found software stays checked [x] & read-only so the user cannot unselect it; missing required software is checked & editable
        for cid, var in self._chk_vars.items():
            var.set((cid in existing_ids) or (cid in to_install))
        self._refresh_installed_states()
        reused = [_SHORT_SW_NAMES.get(c, c) for c in required if c in existing_ids]
        missing = [_SHORT_SW_NAMES.get(c, c) for c in to_install]
        if reused and missing:
            self.ptype_summary_var.set(
                f"{pt} — Preserving existing (read-only): {', '.join(reused)}  |  Missing to install: {', '.join(missing)}"
            )
        elif reused and not missing:
            self.ptype_summary_var.set(
                f"{pt} — All required software already installed/configured ({', '.join(reused)}); nothing to overwrite."
            )
        else:
            self.ptype_summary_var.set(describe_project_type_requirements(pt, subcategories=subs, include_local_llm=want_local))
        return resolve_install_plan(to_install, skip_ids=existing_ids)

    def apply_project_type(
        self,
        project_type: str | None = None,
        *,
        subcategories: list[str] | tuple[str, ...] | None = None,
    ) -> list[str]:
        """Select Project Type (same 2-level taxonomy as Project Explorer), render Focus Areas & auto-select software."""
        import hub_projects as proj

        raw_pt = str(project_type if project_type is not None else self.project_type_var.get()).strip() or "IT Services"
        if raw_pt.lower() == ALL_SERVICES_PROJECT_TYPE.lower():
            hi_pt = ALL_SERVICES_PROJECT_TYPE
            norm_subs = [str(x).strip() for x in (subcategories or ()) if str(x).strip()] or list(proj.HIGH_LEVEL_PROJECT_TYPES)
        else:
            hi_pt, norm_subs = proj.normalize_project_type_and_subcategories(raw_pt, subcategories)
        if hi_pt not in list_setup_project_types(self._custom_project_types):
            self._custom_project_types.append(hi_pt)
            if hasattr(self, "project_type_cb"):
                self.project_type_cb.configure(values=list_setup_project_types(self._custom_project_types))
        if self.project_type_var.get() != hi_pt:
            self.project_type_var.set(hi_pt)
        self._render_project_subcategories(selected=(norm_subs if norm_subs else None))
        plan = self._refresh_software_for_project_selection()
        self._step3_complete = False
        self._sync_step3_defaults()
        self._sync_step3_ui()
        self._sync_step_gating()
        return plan

    def apply_preset(self, preset_name: str) -> None:
        chosen = set(SETUP_PRESETS.get(preset_name, SETUP_PRESETS["core"]))
        if preset_name == "full" and IS_WINDOWS and Path(r"C:\Windows\System32\OpenSSH\ssh.exe").is_file():
            chosen.discard("openssh")
        existing_ids = {cid for cid, info in (self._existing_sw or {}).items() if info.get("installed")}
        for cid, var in self._chk_vars.items():
            var.set((cid in existing_ids) or (cid in chosen))
        self._refresh_installed_states()

    def get_selected_ids(self) -> list[str]:
        return [cid for cid, var in self._chk_vars.items() if bool(var.get())]

    def _browse_project_dir(self) -> None:
        chosen = filedialog.askdirectory(
            title="Select Target Project Folder",
            initialdir=self.project_dir_var.get() or self.dir_var.get() or None,
            parent=self,
        )
        if chosen:
            self.project_dir_var.set(chosen)

    def _refresh_installed_states(self) -> None:
        if self._busy:
            return
        try:
            tdir = Path(self.dir_var.get().strip() or str(default_install_dir()))
            pdir = self.project_dir_var.get().strip() or str(tdir)
            ex_map = detect_existing_software(tdir, project_dir=pdir, include_system=self._detect_system_sw)
            self._existing_sw = ex_map
            upd_ids = getattr(self, "_available_updates", set())
            for cid, lbl in self._state_lbls.items():
                info = ex_map.get(cid) or {}
                chk = self._chk_widgets.get(cid)
                var = self._chk_vars.get(cid)
                if info.get("installed"):
                    if var is not None and not var.get():
                        var.set(True)
                    if chk is not None:
                        chk.configure(state="disabled")
                    if cid in upd_ids and info.get("scope") == "portable":
                        lbl.configure(text="Update Avail.", fg="#b45309")
                    else:
                        lbl.configure(text=str(info.get("badge") or "Installed"), fg="#1e7a46")
                else:
                    if chk is not None:
                        chk.configure(state="normal")
                    if bool(var and var.get()):
                        lbl.configure(text="Will Install", fg="#1d4ed8")
                    else:
                        lbl.configure(text="Optional", fg="#64748b")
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
        col = (
            "#1e7a46" if state in ("Installed", "Done", "Found (Project)", "Found (System)")
            else ("#b45309" if state == "Downloading..." else ("#c62828" if state == "Failed" else "#555555"))
        )
        lbl.configure(text=state, fg=col)

    def _start_install(self) -> None:
        if self._busy:
            return
        tdir_str = self.dir_var.get().strip()
        if not tdir_str:
            messagebox.showwarning("Folder Required", "Please choose a folder first.", parent=self)
            return
        pdir_str = self.project_dir_var.get().strip() or tdir_str
        pt = self.project_type_var.get().strip() or "IT Services"
        subs = self.get_selected_subcategories()
        want_local = (self.llm_mode_var.get() == "local_llm")
        ex_map = detect_existing_software(Path(tdir_str), project_dir=pdir_str, include_system=self._detect_system_sw)
        self._existing_sw = ex_map
        sel = self.get_selected_ids()
        req_ids = components_for_project_type(pt, subcategories=subs, include_local_llm=want_local)
        upd_ids = set(getattr(self, "_available_updates", set()) or ())
        conf = build_install_confirmation_summary(
            sel, ex_map, project_type=pt, project_dir=pdir_str, required_ids=req_ids, update_available_ids=upd_ids,
        )
        if not self._start_hidden:
            choice = _hcui.show_centered_dialog(
                self,
                conf["title"],
                conf["message"],
                kind="info",
                buttons=("Confirm & Install", "Cancel"),
                default_button="Confirm & Install",
                cancel_value="Cancel",
            )
            if choice != "Confirm & Install":
                return
        plan = list(conf["plan"])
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
                if st in ("Done", "Installed", "Found (Project)", "Found (System)", "Failed"):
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
                    project_dir=pdir_str,
                    protect_existing=True,
                    update_available_ids=upd_ids,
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
        ptype = self.project_type_var.get().strip() or "IT Services"
        pdir_raw = self.project_dir_var.get().strip() or str(tdir)
        # Ensure core tools are installed first (reusing already-installed system Node.js if present)
        ex_now = detect_existing_software(tdir, project_dir=pdir_raw, include_system=self._detect_system_sw)
        missing_core = [cid for cid in ("thonny", "nodejs", "cline") if not (ex_now.get(cid) or {}).get("installed")]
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
        detected_paths = {
            cid: {"scope": info["scope"], "path": info["path"]}
            for cid, info in ex_now.items()
            if info.get("installed") and info.get("scope") in ("project", "system") and info.get("path")
        }
        try:
            stage_core_suite_files(tdir, self._append_log)
            finalize_default_root_project(
                tdir,
                self._append_log,
                llm1_cfg=slot_cfg,
                api_key=api_key,
                project_type=ptype,
                project_dir=pdir_raw,
                subcategories=self.get_selected_subcategories(),
                custom_project_types=self._custom_project_types,
                detected_tools=detected_paths or None,
            )
            finalize_portable_mcp_wiring(tdir, self._append_log)
            lnk_fin = _hp.ensure_app_launch_shortcut(tdir)
            if lnk_fin is not None and str(tdir) != getattr(self, "_shortcut_created_for", ""):
                self._shortcut_created_for = str(tdir)
                self._append_log(f"[+] Created copyable shortcut: {lnk_fin.name} (copy to any project folder).")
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
                elif kind == "updates_checked":
                    self._available_updates = set(payload or ())  # type: ignore[arg-type]
                    self._refresh_installed_states()
                elif kind == "llm_discovered":
                    self._detected_servers = list(payload or [])  # type: ignore[arg-type]
                    labels = [f"{s['name']} — {s['base_url']}" for s in self._detected_servers]
                    self.det_srv_cb.configure(values=labels)
                    if labels:
                        if not self.custom_url_var.get().strip():
                            self.custom_url_var.set(labels[0])
                            self._on_detected_server_selected()
                    elif self._is_step1_complete() and not self._step2_complete:
                        self.llm_verify_var.set("No running Localhost/LAN server detected — enter a URL, pick LocalLLM, or use Cloud.")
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
                        # Persist LLM 1 & Project config automatically and unlock Launch
                        tdir_m = Path(self.dir_var.get().strip() or str(default_install_dir())).resolve()
                        slot_m, _k_m, err_m = self.build_llm1_config()
                        if slot_m and not err_m:
                            try:
                                finalize_default_root_project(
                                    tdir_m, self._append_log, llm1_cfg=slot_m,
                                    project_type=self.project_type_var.get().strip() or "IT Services",
                                    project_dir=self.project_dir_var.get().strip() or str(tdir_m),
                                    subcategories=self.get_selected_subcategories(),
                                    custom_project_types=self._custom_project_types,
                                )
                                finalize_portable_mcp_wiring(tdir_m, self._append_log)
                                self._step2_configured_slot = dict(slot_m)
                                self._step2_complete = True
                                self.llm_verify_var.set(f"\u2713 Ready: {slot_m['name']} ({slot_m['model']}) — click Launch AI Primer Agent.")
                            except Exception as ex_m:
                                self.llm_verify_var.set(f"Deployed model; config note: {ex_m}")
                    self._sync_step_gating()
                elif kind == "done":
                    self._busy = False
                    self._last_result = dict(payload) if isinstance(payload, dict) else {}
                    self.progress.configure(value=100)
                    self.install_btn.configure(state="normal", text="1. Re-Check / Update Software")
                    self.cancel_btn.configure(state="disabled")
                    self._refresh_installed_states()
                    self._sync_step_gating()
                    if self._is_step1_complete():
                        self.status_var.set("Step 1 complete! Step 2 is now unlocked — configure your AI Model and click '2. Configure / Deploy AI Model'.")
                    else:
                        self.status_var.set(str(self._last_result.get("summary") or "Step 1 finished — check log for any missing required core tools."))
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

        _configure_blue_progressbar_style(self)
        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100, style=PROGRESS_BAR_STYLE)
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
    parser.add_argument("--project-type", default="IT Services", help="Initial Project Type (auto-selects Core & 3rd-Party software)")
    parser.add_argument("--project-dir", default="", help="Target Project Folder (defaults to portable folder)")
    parser.add_argument("--preset", default="core", choices=("recommended", "core", "full"))
    parser.add_argument("--silent", action="store_true", help="Run non-interactive CLI install")
    parser.add_argument("--dry-run", action="store_true", help="Stage core files and simulate component downloads")
    args, _unknown = parser.parse_known_args(argv)
    sc_proj_dir = _hp.get_launch_shortcut_dir()
    eff_proj_dir = args.project_dir or (str(sc_proj_dir) if sc_proj_dir is not None else "")

    if args.smoke_test:
        app = SetupWizardApp(
            initial_dir=args.install_dir,
            initial_project_type=args.project_type,
            initial_project_dir=eff_proj_dir,
            start_hidden=True,
        )
        try:
            app.update_idletasks()
            plan = resolve_install_plan(app.get_selected_ids())
            info = (
                f"SETUP_SMOKE_OK frozen={_hp.is_frozen()} project_type={app.project_type_var.get()} "
                f"preset=core items={len(plan)} default_dir={app.dir_var.get()}"
            )
            if args.smoke_out:
                Path(args.smoke_out).write_text(info + "\n", encoding="utf-8")
            else:
                print(info)
        finally:
            app._on_close()
        return 0

    if args.silent:
        target = Path(args.install_dir or str(default_install_dir()))
        ids = components_for_project_type(args.project_type, include_local_llm=(args.preset == "recommended"))
        if args.preset == "full":
            ids = list(SETUP_PRESETS["full"])
        res = run_setup_install(target, ids, log=print, dry_run=bool(args.dry_run))
        return 0 if res.get("ok") else 1

    app = SetupWizardApp(
        initial_dir=args.install_dir,
        initial_project_type=args.project_type,
        initial_project_dir=eff_proj_dir,
    )
    app.mainloop()
    if return_to_app_on_complete and app.launch_in_place:
        return SETUP_COMPLETE_IN_PLACE_RC
    return 0


if __name__ == "__main__":
    raise SystemExit(run_setup_wizard())
