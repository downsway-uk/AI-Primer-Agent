"""Project lifecycle, topic templates, and living Project.md synchronization.

Manages portable per-project folders containing:
  - Project.md   (Context Restoration Prompt, Active Folders, Active Targets, Specifications)
  - .clinerules  (Topic-appropriate agent instructions + living-doc update rules)
  - .clineignore (Topic-appropriate exclusions + credential/secret protection)

Hub UI changes update only fenced <!-- HUB:*:START/END --> blocks inside Project.md
so human and AI edits to Context Restoration Prompt and Specifications are never clobbered.
Zero passwords, API keys, or DPAPI blobs are ever written to Project.md.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
from pathlib import Path

import hub_paths as _hp
import hub_vault as vault

IDE_ROOT = _hp.get_app_root()
PROJECTS_ROOT = IDE_ROOT / "Projects"
TEMPLATES_ROOT = _hp.get_templates_root()

PROJECT_MD_NAME = "Project.md"
SPECIFICATIONS_MD_NAME = "Specifications.md"
TESTING_MD_NAME = "Testing.md"
TASK_PACKS_JSON_NAME = "task_packs.json"
CLINERULES_NAME = ".clinerules"
CLINEIGNORE_NAME = ".clineignore"
GITIGNORE_NAME = ".gitignore"
RGIGNORE_NAME = ".ignore"
COMMON_TEMPLATE_DIR_NAME = "_Common"
TASKS_DIR_NAME = "Tasks"
LOGS_DIR_NAME = "Logs"
HISTORY_DIR_NAME = "History"
TASK_MD_NAME = "task.md"
TASK_JSON_NAME = "task.json"

PLATFORM_TEMPLATE_DIRS: dict[str, str] = {
    "IT Services": "IT Services",
    "Software Application": "Python",
    "WordPress & Websites": "WordPress & Websites",
    "Python": "Python",
    "PowerShell": "PowerShell",
    "PHP": "PHP",
    "C / C++": "C - C++",
    "Excel VBA": "Excel VBA",
    "C# / VB.NET": "C# - VB.NET",
}

HIGH_LEVEL_PROJECT_TYPES: tuple[str, ...] = (
    "IT Services",
    "Software Application",
    "WordPress & Websites",
)

PREFERRED_IDES: tuple[str, ...] = (
    "Embedded Cline / CLI",
    "VS Code",
    "Visual Studio",
    "JetBrains IDE",
    "Thonny",
    "Cursor / Windsurf",
    "Other",
)

PROJECT_TAXONOMY: dict[str, dict[str, dict]] = {
    "IT Services": {
        "Microsoft Windows & Active Directory / Entra": {
            "skills": ("powershell-scripting", "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Apple macOS": {
            "skills": ("bash-scripting", "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Linux (Debian/Ubuntu, Arch/Manjaro, RHEL)": {
            "skills": ("bash-scripting", "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Proxmox VE & Virtualization": {
            "skills": ("bash-scripting", "devops-engineer", "monitoring-expert", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"),
            "tools": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "Proxmox CLI (qm/pct/pvesh)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Docker & Docker Compose": {
            "skills": ("devops-engineer", "bash-scripting", "monitoring-expert"),
            "tools": ("Docker", "Docker Compose", "SSH (OpenSSH / DPAPI)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Monitoring & Application Logs": {
            "skills": ("monitoring-expert", "sre-engineer", "sysadmin-incident-diagnosis"),
            "tools": ("Log Collectors", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Network & Devices": {
            "skills": ("sysadmin-it-discovery", "sysadmin-incident-diagnosis", "security-reviewer"),
            "tools": ("SSH (OpenSSH / DPAPI)", "HTTP/SNMP Diagnostics"),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
        "Information Security": {
            "skills": ("security-reviewer", "sysadmin-incident-diagnosis", "monitoring-expert"),
            "tools": ("Security Audit / Secret Scanner",),
            "mcps": ("remote-ops",),
            "template_dir": "IT Services",
        },
    },
    "Software Application": {
        "Python": {"skills": ("python-pro", "sql-pro", "security-reviewer", "mcp-live-debugging"), "tools": ("Python", "Thonny"), "mcps": ("mcp-debugger",), "template_dir": "Python"},
        "PowerShell": {"skills": ("powershell-scripting", "security-reviewer"), "tools": ("PowerShell (WinRM)",), "mcps": ("mcp-debugger",), "template_dir": "PowerShell"},
        "JavaScript / TypeScript / Node.js": {"skills": ("web-design-guidelines", "debugging-wizard", "security-reviewer"), "tools": ("NodeJS",), "mcps": ("mcp-debugger", "chrome-devtools"), "template_dir": "Python"},
        "PHP": {"skills": ("php-pro", "sql-pro", "security-reviewer", "mcp-live-debugging"), "tools": ("XAMPP",), "mcps": ("xdebug", "mcp-debugger"), "template_dir": "PHP"},
        "C# / VB.NET": {"skills": ("csharp-expert", "msbuild", "sql-pro", "mcp-live-debugging"), "tools": (".NET SDK",), "mcps": ("mcp-debugger",), "template_dir": "C# - VB.NET"},
        "C / C++": {"skills": ("cpp-pro", "security-reviewer", "mcp-live-debugging"), "tools": ("CMake",), "mcps": ("mcp-debugger",), "template_dir": "C - C++"},
        "Go": {"skills": ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), "tools": ("Go (golang)",), "mcps": ("mcp-debugger",), "template_dir": "_Common"},
        "Rust": {"skills": ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), "tools": ("Rust (rustc / cargo)",), "mcps": ("mcp-debugger",), "template_dir": "_Common"},
        "Excel VBA & Office Automation": {"skills": ("excel-vba-ops", "xlsx"), "tools": ("ExcelCLI",), "mcps": ("mcp-debugger",), "template_dir": "Excel VBA"},
        "SQL & Databases": {"skills": ("sql-pro", "security-reviewer"), "tools": ("SQLite / DB CLI",), "mcps": ("mcp-debugger",), "template_dir": "Python"},
        "Other / Custom Language": {"skills": ("debugging-wizard", "security-reviewer"), "tools": (), "mcps": ("mcp-debugger",), "template_dir": "_Common"},
    },
    "WordPress & Websites": {
        "WordPress (Local & Remote — Novamira / WP-CLI)": {
            "skills": ("wp-project-triage", "wp-plugin-development", "wp-wpcli-and-ops", "wp-performance", "php-pro", "sql-pro", "web-design-guidelines"),
            "tools": ("XAMPP", "WP-CLI", "Novamira", "SSH (OpenSSH / DPAPI)"),
            "mcps": ("xdebug", "chrome-devtools", "mcp-debugger"),
            "template_dir": "WordPress & Websites",
        },
        "Static / Custom Websites & Web Apps": {
            "skills": ("web-design-guidelines", "devops-engineer", "security-reviewer", "bash-scripting"),
            "tools": ("NodeJS", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"),
            "mcps": ("chrome-devtools", "remote-ops"),
            "template_dir": "WordPress & Websites",
        },
        "E-Commerce / WooCommerce & Hosting Ops": {
            "skills": ("wp-wpcli-and-ops", "wp-performance", "sql-pro", "security-reviewer"),
            "tools": ("WP-CLI", "Novamira", "MySQL/MariaDB", "SSH (OpenSSH / DPAPI)"),
            "mcps": ("xdebug", "chrome-devtools", "remote-ops"),
            "template_dir": "WordPress & Websites",
        },
    },
}

_LEGACY_FLAT_TO_HIGH: dict[str, tuple[str, str]] = {
    "python": ("Software Application", "Python"),
    "powershell": ("Software Application", "PowerShell"),
    "php": ("Software Application", "PHP"),
    "c / c++": ("Software Application", "C / C++"),
    "excel vba": ("Software Application", "Excel VBA & Office Automation"),
    "c# / vb.net": ("Software Application", "C# / VB.NET"),
}


def list_project_types(custom_types: list[str] | tuple[str, ...] | None = None) -> list[str]:
    out = list(HIGH_LEVEL_PROJECT_TYPES)
    for ct in (custom_types or ()):
        s = str(ct or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def list_subcategories_for_type(
    project_type: str, custom_subcats: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    pt = str(project_type or "").strip()
    base = list((PROJECT_TAXONOMY.get(pt) or {}).keys())
    if not base:
        base = ["General"]
    for sc in (custom_subcats or ()):
        s = str(sc or "").strip()
        if s and s not in base:
            base.append(s)
    return base


def normalize_project_type_and_subcategories(
    raw_type: str, subcategories: list[str] | tuple[str, ...] | None = None,
) -> tuple[str, list[str]]:
    """Map legacy flat language Project Types to high-level ('Software Application', [subcat]) cleanly."""
    rt = str(raw_type or "IT Services").strip() or "IT Services"
    subs = [str(x).strip() for x in (subcategories or ()) if str(x).strip()]
    mapped = _LEGACY_FLAT_TO_HIGH.get(rt.lower())
    if mapped:
        hi, def_sub = mapped
        if def_sub not in subs:
            subs.insert(0, def_sub)
        return hi, subs
    return rt, subs


def resolve_subcategory_bundle(
    project_type: str, subcategories: list[str] | tuple[str, ...] | None = None,
) -> dict[str, list[str]]:
    """Aggregate baseline skills, tools, mcps, and template dirs for a high-level Type + Sub-Categories."""
    hi, subs = normalize_project_type_and_subcategories(project_type, subcategories)
    cat_map = PROJECT_TAXONOMY.get(hi) or {}
    skills: list[str] = []
    tools: list[str] = []
    mcps: list[str] = []
    tpl_dirs: list[str] = []
    use_subs = subs or (list(cat_map.keys())[:1] if cat_map else [])
    for sc in use_subs:
        info = cat_map.get(sc)
        if not isinstance(info, dict):
            continue
        for k, dst in (("skills", skills), ("tools", tools), ("mcps", mcps)):
            for it in (info.get(k) or ()):
                if it not in dst:
                    dst.append(it)
        td = str(info.get("template_dir") or "").strip()
        if td and td not in tpl_dirs:
            tpl_dirs.append(td)
    return {"project_type": [hi], "subcategories": subs, "skills": skills, "tools": tools, "mcps": mcps, "template_dirs": tpl_dirs}


def detect_installed_ides(app_root: Path | None = None) -> list[dict[str, str]]:
    """Detect already-installed IDEs/editors on Windows 11, macOS, and Linux (fast, zero-network)."""
    import shutil
    import sys

    root = Path(app_root) if app_root else _hp.get_app_root()
    found: list[dict[str, str]] = [
        {"id": "cline", "name": "Embedded Cline / CLI", "path": "built-in"},
    ]
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        lad = os.environ.get("LOCALAPPDATA", "")
        vs_hits = [
            p for base in (pf, pf86) if Path(base, "Microsoft Visual Studio").is_dir()
            for p in Path(base, "Microsoft Visual Studio").glob("*/*/Common7/IDE/devenv.exe")
        ]
        if vs_hits:
            found.append({"id": "visual_studio", "name": "Visual Studio", "path": str(vs_hits[0])})
        code_p = shutil.which("code") or (str(Path(lad, "Programs", "Microsoft VS Code", "Code.exe")) if lad and Path(lad, "Programs", "Microsoft VS Code", "Code.exe").is_file() else "")
        if code_p:
            found.append({"id": "vscode", "name": "VS Code", "path": code_p})
        nb_hits = list(Path(pf).glob("NetBeans*/netbeans/bin/netbeans64.exe")) if Path(pf).is_dir() else []
        if nb_hits or shutil.which("netbeans"):
            found.append({"id": "netbeans", "name": "Apache NetBeans", "path": str(nb_hits[0] if nb_hits else shutil.which("netbeans"))})
        jb_dir = Path(pf, "JetBrains")
        if jb_dir.is_dir() and any(jb_dir.iterdir()):
            found.append({"id": "jetbrains", "name": "JetBrains IDE", "path": str(jb_dir)})
        th = _hp.resolve_software_path(Path("Thonny") / "thonny.exe", root)
        if th.is_file() or shutil.which("thonny"):
            found.append({"id": "thonny", "name": "Thonny", "path": str(th if th.is_file() else shutil.which("thonny"))})
    else:
        for iid, nm, bins, app_p in (
            ("vscode", "VS Code", ("code",), "/Applications/Visual Studio Code.app"),
            ("netbeans", "Apache NetBeans", ("netbeans",), "/Applications/Apache NetBeans.app"),
            ("jetbrains", "JetBrains IDE", ("idea", "pycharm", "rider"), "/Applications/IntelliJ IDEA.app"),
            ("thonny", "Thonny", ("thonny",), "/Applications/Thonny.app"),
        ):
            hit = next((shutil.which(b) for b in bins if shutil.which(b)), None)
            if not hit and sys.platform == "darwin" and Path(app_p).exists():
                hit = app_p
            if hit:
                found.append({"id": iid, "name": nm, "path": str(hit)})
    return found
def _cap(
    cid: str, label: str, default: bool, subcat: str,
    skills: tuple[str, ...], tools: tuple[str, ...], mcps: tuple[str, ...],
    install_kind: str, install_label: str, install_id: str = "",
) -> dict:
    return {
        "id": cid, "label": label, "default": default, "subcat": subcat,
        "skills": skills, "tools": tools, "mcps": mcps,
        "install_kind": install_kind, "install_label": install_label, "install_id": install_id,
    }


PROJECT_TYPE_CAPABILITY_CHOICES: dict[str, list[dict]] = {
    "IT Services": [
        _cap("ssh_bash", "SSH & Bash (Linux / macOS)", True, "Linux (Debian/Ubuntu, Arch/Manjaro, RHEL)", ("bash-scripting", "cross-os-target-admin", "sysadmin-it-discovery"), ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)"), ("remote-ops",), "builtin", "Built-in OpenSSH / Git Bash"),
        _cap("ps_winrm", "PowerShell & WinRM (Windows)", True, "Microsoft Windows & Active Directory / Entra", ("powershell-scripting", "cross-os-target-admin", "sysadmin-incident-diagnosis"), ("PowerShell (WinRM)",), ("remote-ops",), "builtin", "Built-in PowerShell"),
        _cap("rdp", "Remote Desktop (RDP :3389)", False, "Microsoft Windows & Active Directory / Entra", ("cross-os-target-admin",), ("Remote Desktop UI (RDP :3389)",), ("remote-ops",), "builtin", "Built-in RDP"),
        _cap("docker", "Docker & Containers", False, "Docker & Docker Compose", ("devops-engineer", "bash-scripting"), ("Docker", "Docker Compose"), ("remote-ops",), "pkg_mgr", "Install Docker (winget / brew / apt)", "docker"),
        _cap("proxmox", "Proxmox & Virtualization", False, "Proxmox VE & Virtualization", ("devops-engineer", "monitoring-expert", "bash-scripting"), ("Proxmox CLI (qm/pct/pvesh)", "SSH (OpenSSH / DPAPI)"), ("remote-ops",), "builtin", "Uses SSH CLI"),
        _cap("open_interpreter", "Open Interpreter Support", False, "", ("open-interpreter-ops",), ("Open Interpreter",), ("open-interpreter",), "cline_guided", "Install Open Interpreter (isolated venv)", "open_interpreter"),
    ],
    "Software Application": [
        _cap("python", "Python", True, "Python", ("python-pro", "sql-pro", "security-reviewer"), ("Python", "Thonny"), ("mcp-debugger",), "builtin", "Bundled Portable Python"),
        _cap("csharp", "C# / .NET", False, "C# / VB.NET", ("csharp-expert", "msbuild", "sql-pro"), (".NET SDK",), ("mcp-debugger",), "pkg_mgr", "Install .NET SDK (winget / brew / apt)", "dotnet_sdk"),
        _cap("cpp", "C / C++", False, "C / C++", ("cpp-pro", "security-reviewer"), ("CMake",), ("mcp-debugger",), "pkg_mgr", "Install C/C++ Compiler & CMake", "cpp_toolchain"),
        _cap("go", "Go (Golang)", False, "Go", ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), ("Go (golang)",), ("mcp-debugger",), "pkg_mgr", "Install Go (winget / brew / apt)", "golang"),
        _cap("rust", "Rust (Cargo / rustc)", False, "Rust", ("debugging-wizard", "security-reviewer", "mcp-live-debugging"), ("Rust (rustc / cargo)",), ("mcp-debugger",), "pkg_mgr", "Install Rust (rustup / winget / brew)", "rustup"),
        _cap("java", "Java (JDK + NetBeans)", False, "Other / Custom Language", ("debugging-wizard", "security-reviewer"), ("Java JDK", "Apache NetBeans"), ("mcp-debugger",), "pkg_mgr", "Install OpenJDK + Apache NetBeans", "openjdk_netbeans"),
        _cap("nodejs", "JavaScript / TypeScript / Node.js", False, "JavaScript / TypeScript / Node.js", ("web-design-guidelines", "debugging-wizard"), ("NodeJS",), ("mcp-debugger",), "builtin", "Bundled Portable Node.js"),
        _cap("php", "PHP", False, "PHP", ("php-pro", "sql-pro"), ("XAMPP",), ("xdebug",), "portable", "Download Portable XAMPP", "xampp"),
        _cap("powershell", "PowerShell Scripting", False, "PowerShell", ("powershell-scripting", "security-reviewer"), ("PowerShell (WinRM)",), (), "builtin", "Built-in PowerShell"),
        _cap("excel_vba", "Excel VBA", False, "Excel VBA & Office Automation", ("excel-vba-ops", "xlsx"), ("ExcelCLI",), (), "portable", "Download Portable ExcelCLI", "excel_cli"),
        _cap("live_debug", "Live Step Debugger (MCP)", True, "", ("mcp-live-debugging",), ("mcp-debugger MCP",), ("mcp-debugger",), "portable", "Download Portable Debugger MCP", "mcp_debugger"),
    ],
    "WordPress & Websites": [
        _cap("xampp_stack", "Local Web Stack (XAMPP)", True, "WordPress (Local & Remote — Novamira / WP-CLI)", ("wp-project-triage", "wp-plugin-development", "php-pro"), ("XAMPP",), (), "portable", "Download Portable XAMPP", "xampp"),
        _cap("wp_cli", "WP-CLI & WordPress Ops", True, "WordPress (Local & Remote — Novamira / WP-CLI)", ("wp-wpcli-and-ops", "wp-performance"), ("WP-CLI", "Novamira"), (), "portable", "Download Portable WP-CLI", "wp_cli"),
        _cap("xdebug", "PHP Live Debugging (Xdebug MCP)", False, "", ("mcp-live-debugging",), ("xdebug MCP",), ("xdebug",), "portable", "Download Portable Xdebug MCP", "xdebug_mcp"),
        _cap("web_devtools", "Browser DevTools Inspector (MCP)", True, "Static / Custom Websites & Web Apps", ("web-design-guidelines",), ("chrome-devtools MCP",), ("chrome-devtools",), "portable", "Download Chrome DevTools MCP", "chrome_devtools_mcp"),
        _cap("ssh_deploy", "Remote Hosting (SSH / SFTP)", True, "E-Commerce / WooCommerce & Hosting Ops", ("bash-scripting", "security-reviewer"), ("SSH (OpenSSH / DPAPI)",), ("remote-ops",), "builtin", "Built-in OpenSSH"),
    ],
    "Custom": [
        _cap("python", "Python", True, "", ("python-pro",), ("Python",), (), "builtin", "Bundled Portable Python"),
        _cap("nodejs", "Node.js / JS / TS", False, "", ("debugging-wizard",), ("NodeJS",), (), "builtin", "Bundled Portable Node.js"),
        _cap("ssh_bash", "SSH & Bash / Remote Ops", False, "", ("bash-scripting", "cross-os-target-admin"), ("SSH (OpenSSH / DPAPI)",), ("remote-ops",), "builtin", "Built-in OpenSSH"),
        _cap("ps_winrm", "PowerShell Scripting", False, "", ("powershell-scripting",), ("PowerShell (WinRM)",), (), "builtin", "Built-in PowerShell"),
        _cap("open_interpreter", "Open Interpreter Support", False, "", ("open-interpreter-ops",), ("Open Interpreter",), ("open-interpreter",), "cline_guided", "Install Open Interpreter", "open_interpreter"),
        _cap("live_debug", "Live Step Debugger (MCP)", False, "", ("mcp-live-debugging",), ("mcp-debugger MCP",), ("mcp-debugger",), "portable", "Download Portable Debugger MCP", "mcp_debugger"),
    ],
}
def detect_capability_software(cap_id: str, app_root: Path | None = None) -> tuple[bool, str]:
    """Fast local check returning (is_installed, human_status_badge) for a capability choice."""
    import shutil
    import sys

    root = Path(app_root) if app_root else _hp.get_app_root()
    cid = str(cap_id or "").strip().lower()
    if cid in ("ssh_bash", "ssh_deploy", "proxmox"):
        hit = shutil.which("ssh") or (r"C:\Windows\System32\OpenSSH\ssh.exe" if sys.platform == "win32" and Path(r"C:\Windows\System32\OpenSSH\ssh.exe").is_file() else "")
        return (bool(hit), "Installed (OpenSSH)" if hit else "Not detected")
    if cid in ("ps_winrm", "powershell"):
        hit = shutil.which("pwsh") or shutil.which("powershell")
        return (bool(hit), "Installed (PowerShell)" if hit else "Not detected")
    if cid == "rdp":
        return (True, "Built-in (RDP)") if sys.platform == "win32" else (bool(shutil.which("xfreerdp")), "Installed" if shutil.which("xfreerdp") else "Optional RDP client")
    if cid == "python":
        py = _hp.resolve_software_path(Path("Thonny") / "python.exe", root)
        return (True, "Installed (Python)") if (py.is_file() or shutil.which("python") or shutil.which("python3")) else (False, "Not detected")
    if cid == "nodejs":
        nd = _hp.resolve_software_path(Path("NodeJS") / "node.exe", root)
        return (True, "Installed (Node.js)") if (nd.is_file() or shutil.which("node")) else (False, "Not detected")
    if cid == "docker":
        return (True, "Installed (Docker)") if shutil.which("docker") else (False, "Not detected")
    if cid == "open_interpreter":
        oi = shutil.which("interpreter") or str(root / "Software" / "OpenInterpreter" / "Scripts" / "interpreter.exe")
        ok = bool(oi and Path(oi).is_file())
        return (ok, "Installed (Open Interpreter)" if ok else "Not detected")
    if cid == "csharp":
        ides = [i["name"] for i in detect_installed_ides(root) if i["id"] == "visual_studio"]
        if shutil.which("dotnet") or ides:
            lbl = " & ".join((["Visual Studio"] if ides else []) + ([".NET SDK"] if shutil.which("dotnet") else []))
            return True, f"Installed ({lbl})"
        return False, "Not detected"
    if cid == "cpp":
        if shutil.which("g++") or shutil.which("clang++") or shutil.which("cl") or shutil.which("cmake"):
            return True, "Installed (C/C++ toolchain)"
        return False, "Not detected"
    if cid == "go":
        go_bin = shutil.which("go") or (r"C:\Program Files\Go\bin\go.exe" if sys.platform == "win32" and Path(r"C:\Program Files\Go\bin\go.exe").is_file() else "")
        if not go_bin and sys.platform != "win32" and Path("/usr/local/go/bin/go").is_file():
            go_bin = "/usr/local/go/bin/go"
        return (True, "Installed (Go)") if go_bin else (False, "Not detected")
    if cid == "rust":
        cargo_home = Path.home() / ".cargo" / "bin" / ("rustc.exe" if sys.platform == "win32" else "rustc")
        if shutil.which("rustc") or shutil.which("cargo") or cargo_home.is_file():
            return True, "Installed (Rust / Cargo)"
        return False, "Not detected"
    if cid == "java":
        ides = [i["name"] for i in detect_installed_ides(root) if i["id"] in ("netbeans", "jetbrains")]
        if shutil.which("javac"):
            return True, f"Installed (JDK{(' + ' + ides[0]) if ides else ''})"
        return False, "Not detected"
    if cid in ("php", "xampp_stack"):
        return (True, "Installed (XAMPP / PHP)") if (Path(r"C:\xampp\php\php.exe").is_file() or shutil.which("php")) else (False, "Not detected")
    if cid == "wp_cli":
        wp_p = _hp.resolve_software_path(Path("WP-CLI") / "wp-cli.phar", root)
        return (True, "Installed (WP-CLI)") if (wp_p.is_file() or shutil.which("wp")) else (False, "Not detected")
    if cid == "excel_vba":
        ex_p = _hp.resolve_software_path(Path("ExcelCLI") / "vba-edit.exe", root)
        return (True, "Installed (ExcelCLI)") if (ex_p.is_file() or shutil.which("vba-edit")) else (False, "Not detected")
    if cid in ("live_debug", "xdebug", "web_devtools"):
        dbg_d = root / "Software" / "DebugTools"
        ok = dbg_d.is_dir() and any(dbg_d.iterdir())
        return (ok, "Installed (Portable MCP)" if ok else "Not detected")
    return False, "Optional"


def list_capability_choices_for_type(project_type: str, app_root: Path | None = None) -> list[dict]:
    """Return context-filtered Skills & Tools choices annotated with live local detection + 1 curated FOSS install option."""
    pt = str(project_type or "").strip()
    base = PROJECT_TYPE_CAPABILITY_CHOICES.get(pt) or PROJECT_TYPE_CAPABILITY_CHOICES["Custom"]
    out: list[dict] = []
    for item in base:
        row = dict(item)
        inst_ok, det_txt = detect_capability_software(row["id"], app_root=app_root)
        row["installed"] = inst_ok
        row["detected_detail"] = det_txt
        out.append(row)
    return out


def get_common_template_dir(templates_root: Path | None = None) -> Path:
    """Return the shared cross-platform reusable template folder under Templates\\_Common."""
    base = templates_root or TEMPLATES_ROOT
    return base / COMMON_TEMPLATE_DIR_NAME


def get_platform_template_dir(
    platform: str,
    templates_root: Path | None = None,
    *,
    subcategories: list[str] | tuple[str, ...] | None = None,
) -> Path:
    """Return the disk template folder for the given Platform / high-level Type + Sub-Category under Templates\\."""
    base = templates_root or TEMPLATES_ROOT
    if subcategories:
        bundle = resolve_subcategory_bundle(platform, subcategories)
        for td in bundle.get("template_dirs") or []:
            cand = base / td
            if cand.is_dir():
                return cand
    sub = PLATFORM_TEMPLATE_DIRS.get(platform, platform.replace("/", "-").strip() or "IT Services")
    cand = base / sub
    return cand if cand.is_dir() else (base / COMMON_TEMPLATE_DIR_NAME)


def _substitute_placeholders(obj, variables: dict[str, str]):
    if isinstance(obj, str):
        out = obj
        for k, v in variables.items():
            out = out.replace("{{" + k + "}}", str(v))
        return out
    if isinstance(obj, list):
        return [_substitute_placeholders(x, variables) for x in obj]
    if isinstance(obj, dict):
        return {k: _substitute_placeholders(v, variables) for k, v in obj.items()}
    return obj


def build_merged_task_packs(
    platform: str,
    variables: dict[str, str] | None = None,
    templates_root: Path | None = None,
) -> dict:
    """Merge Projects\\Templates\\_Common\\task_packs.json + <Platform>\\task_packs.json with placeholder substitution."""
    vars_map = dict(variables or {})
    merged: list[dict] = []
    seen_ids: set[str] = set()
    for path in (
        get_common_template_dir(templates_root) / TASK_PACKS_JSON_NAME,
        get_platform_template_dir(platform, templates_root) / TASK_PACKS_JSON_NAME,
    ):
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        for pack in doc.get("packs") or []:
            if not isinstance(pack, dict):
                continue
            pid = str(pack.get("pack_id") or "").strip()
            if not pid or pid in seen_ids:
                continue
            seen_ids.add(pid)
            merged.append(_substitute_placeholders(pack, vars_map))
    return {
        "schema_version": "1.0",
        "project_name": vars_map.get("PROJECT_NAME", ""),
        "platform": platform,
        "generated_at": vars_map.get("DATE", _dt.date.today().isoformat()),
        "packs": merged,
    }


def _render_template_file(tpl_path: Path, variables: dict[str, str]) -> str | None:
    if not tpl_path.is_file():
        return None
    try:
        txt = tpl_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for k, v in variables.items():
        txt = txt.replace("{{" + k + "}}", str(v))
    return txt

_COMMON_ARTIFACT_IGNORES = """# Logs, transcripts, release binaries & non-code artifacts (prevent search pollution)
Logs/
History/
**/cline_session/
Releases/
**/*.log
**/*.jsonl
Cline_History*.txt
**/*.exe
**/*.lnk
**/*.docx
**/*.pdf
**/*.pptx
"""

_COMMON_SECRET_IGNORES = """# Credentials, keys, secrets & sensitive exports (never send to Cloud LLMs)
**/*.env
**/*.env.*
**/*.key
**/*.pem
**/*.pfx
**/*.p12
**/*.kdbx
**/*.dpapi
**/*vault*
**/*secret*
**/*credential*
**/*password*
"""

_TOPIC_IGNORES: dict[str, str] = {
    "IT Services": """# SysAdmin diagnostic artifacts, dumps & archives
**/*.evtx
**/*.dmp
**/*.zip
**/*.tar.gz
**/*.xml
""",
    "WordPress & Websites": """# WordPress sensitive config, media uploads, caches & archives
wp-config.php
wp-content/uploads/
wp-content/cache/
wp-content/wflogs/
wp-content/ai1wm-backups/
node_modules/
vendor/
**/*.sql
**/*.sql.gz
**/*.zip
""",
    "Python": """# Python virtualenvs, bytecode, build artifacts & caches (prefer .venv/)
.venv/
.build_venv/
*_venv/
venv/
env/
__pycache__/
*.py[cod]
.pytest_cache/
.mypy_cache/
.ruff_cache/
dist/
build/
*.egg-info/
""",
    "PowerShell": """# PowerShell transcripts, test outputs & archives
TestResults/
**/*.transcript
**/*.xml
**/*.zip
""",
    "PHP": """# PHP dependencies, caches & sensitive configs
vendor/
node_modules/
.phpunit.result.cache
**/*.sql
""",
    "C / C++": """# C/C++ build outputs, object files & CMake artifacts
build/
out/
cmake-build-*/
*.o
*.obj
*.dll
*.so
*.dylib
*.pdb
*.ilk
""",
    "Excel VBA": """# Excel backups, lock files & temporary artifacts
Backups/
~$*.xls*
*.tmp
*.bak
""",
    "C# / VB.NET": """# .NET build outputs, IDE caches & packages
bin/
obj/
.vs/
packages/
TestResults/
*.user
*.suo
""",
}

_TOPIC_CONTEXT_PROMPTS: dict[str, str] = {
    "IT Services": (
        "You are assisting with a SysAdmin diagnostics, administration, and repair project.\n"
        "Follow read-only-first diagnostics across all active targets and folders, summarize root cause, "
        "exact repair steps, and rollback commands before any mutating action, never expose credentials, "
        "and keep remote output truncated at the source."
    ),
    "WordPress & Websites": (
        "You are assisting with a WordPress & Websites development/maintenance project.\n"
        "Respect the configured Web Server and Database stack, isolate local development/testing settings "
        "from live production hosting, verify WordPress/PHP/plugin APIs before editing, and protect wp-config.php "
        "and database credentials."
    ),
    "Python": (
        "You are assisting with a Python software development and automation project.\n"
        "Keep all code clean, compact, and succinct; follow Python 3 conventions, keep dependencies minimal and well-documented, "
        "write repeatable automated verification tests, and validate all edits before finishing."
    ),
    "PowerShell": (
        "You are assisting with a PowerShell 5.1 / PowerShell 7 (pwsh) scripting and automation project.\n"
        "Keep all code clean, compact, and succinct; use ASCII-safe UTF-8 (no BOM), typed param() blocks, -LiteralPath, "
        "strict error handling, safe native quoting, and validate every edit via Parser::ParseFile and Pester."
    ),
    "PHP": (
        "You are assisting with a modern PHP 8.x application or API project.\n"
        "Use strict typing, parameterized queries, output escaping, Composer autoloading where appropriate, "
        "and validate syntax (php -l) and Xdebug/PHPUnit checks before finishing."
    ),
    "C / C++": (
        "You are assisting with a C / C++ systems or application project.\n"
        "Prefer modern C++ (RAII, smart pointers, const-correctness), clean CMake/compiler flags with warnings enabled, "
        "memory-safety verification, and repeatable build & test validation."
    ),
    "Excel VBA": (
        "You are assisting with an Excel VBA automation project.\n"
        "Use vba-edit (excel-vba CLI) workflows cleanly, keep workbook backups before modifying macros, "
        "maintain clean module exports under src/, and verify VBA syntax and Excel Win32 API calls."
    ),
    "C# / VB.NET": (
        "You are assisting with a C# / VB.NET (.NET) application project.\n"
        "Follow established solution/project structure, target the configured .NET SDK cleanly, "
        "keep build/test steps repeatable via dotnet CLI, and validate compilation and tests after changes."
    ),
}

_TOPIC_SPEC_TEMPLATES: dict[str, str] = {
    "IT Services": (
        "- **Scope:** Systems, services, and network paths covered by this project.\n"
        "- **Safety & Rollback:** Read-only diagnostics first; document exact repair & rollback commands.\n"
        "- **Verification:** Commands and expected outputs confirming healthy post-fix state."
    ),
    "WordPress & Websites": (
        "- **Site & Stack:** Web Server={web_server}, Database={database}.\n"
        "- **Functional Requirements:** Theme, plugin, layout, and performance goals.\n"
        "- **Deployment Guardrails:** Keep local dev flags/tools out of production."
    ),
    "Python": (
        "- **Runtime & Dependencies:** Python version, virtual environment / portable runtime, and packages.\n"
        "- **Functional Requirements:** CLI/GUI entry points, inputs, outputs, and edge cases.\n"
        "- **Verification:** Automated test commands and acceptance criteria."
    ),
    "PowerShell": (
        "- **Runtime & Compatibility:** Windows PowerShell 5.1 and/or PowerShell 7 (`pwsh`), required modules.\n"
        "- **Functional Requirements:** Script entry points, typed parameters, `-WhatIf` safety, and error handling.\n"
        "- **Verification:** AST `Parser::ParseFile`, `PSScriptAnalyzer`, and `Pester` acceptance criteria."
    ),
    "PHP": (
        "- **Runtime & Stack:** PHP 8.x version, XAMPP/Apache/PHP-FPM, Composer packages, and DB driver.\n"
        "- **Functional Requirements:** Routes, APIs, business logic, and security validation.\n"
        "- **Verification:** `php -l`, PHPUnit/Xdebug checks, and acceptance criteria."
    ),
    "C / C++": (
        "- **Toolchain & Standard:** Compiler (MSVC/GCC/Clang), C++17/20/23 standard, and CMake/build target.\n"
        "- **Functional Requirements:** Public headers, data ownership/RAII, performance & error handling.\n"
        "- **Verification:** Clean build, sanitizer/unit tests, and acceptance criteria."
    ),
    "Excel VBA": (
        "- **Workbook & Modules:** Target .xlsm/.xlsb workbook(s), exported modules in src/, and Backup policy.\n"
        "- **Functional Requirements:** Macro entry points, sheet layouts, formulas, and error handling.\n"
        "- **Verification:** Backup confirmation and macro execution checks."
    ),
    "C# / VB.NET": (
        "- **Target Framework:** .NET SDK / runtime version, solution & project layout.\n"
        "- **Functional Requirements:** Features, interfaces, data contracts, and error handling.\n"
        "- **Verification:** `dotnet build` and `dotnet test` acceptance criteria."
    ),
}

_TOPIC_RULES_BODY: dict[str, str] = {
    "IT Services": """## SysAdmin Operational Rules
- **Read-Only First:** Run non-mutating diagnostics before proposing any system change.
- **Two-Phase Repair:** Present root cause, exact repair command, and rollback step before mutating a host.
- **Remote Execution:** Use `SysAdmin\\bin\\sysadmin-run.ps1 -Target <alias> -Command '<cmd>'` for connected temporary targets; never invent raw ssh commands or install SSH keys on temporary client machines.
- **Credential Protection:** Never print, log, or upload passwords, API keys, private keys, or DPAPI files. Never inspect remote credential files while a Cloud LLM is active.
- **Output Discipline:** Truncate remote command output at the source (`| head -n 60`, `| tail -n 60`, `Select-Object -First 30`).
""",
    "WordPress & Websites": """## WordPress & Websites Rules
- **Local vs Live Safety:** Never push local dev flags (`WP_ENVIRONMENT_TYPE='local'`, debug toggles, local tooling) to live hosting.
- **Credential Protection:** Never expose `wp-config.php` secrets, database passwords, salts, or API keys.
- **Verification:** Verify PHP syntax (`php -l`), WordPress hooks/APIs, and browser rendering after changes.
""",
    "Python": """## Python Engineering Rules
- **Code Quality:** All coding must be clean, compact, and succinct; keep modules focused, readable, and compatible with the project's Python runtime.
- **Verification:** Compile (`py_compile`) and run automated tests after every change.
- **Environment Hygiene:** Keep secrets in local environment variables (excluded by `.clineignore`), never hardcoded.
""",
    "PowerShell": """## PowerShell Engineering Rules
- **Code Quality:** All coding must be clean, compact, and succinct; prefer built-in cmdlets, small focused functions, and minimal boilerplate.
- **PowerShell 5.1 / 7 Hygiene:** Keep `.ps1`/`.psm1` files ASCII-safe UTF-8 (no BOM), use `[CmdletBinding()]`, typed `param(...)`, `-LiteralPath`, and safe native executable quoting.
- **Verification:** Validate every `.ps1`/`.psm1` edit via `[System.Management.Automation.Language.Parser]::ParseFile(...)` and Pester / `-WhatIf` checks.
- **Secrets:** Keep credentials in Windows DPAPI or `.clineignore`-excluded env files, never hardcoded.
""",
    "PHP": """## PHP Engineering Rules
- **Type Safety & Security:** Use `declare(strict_types=1);`, parameterized SQL queries, and strict output escaping.
- **Verification:** Run `php -l` syntax checks, PHPUnit/automated tests, and Xdebug (:9003) live debugging when diagnosing runtime faults.
- **Secrets:** Keep DB credentials and API tokens in `.env` (excluded by `.clineignore`), never committed.
""",
    "C / C++": """## C / C++ Engineering Rules
- **Safety & Modern C++:** Prefer RAII, smart pointers, `const`-correctness, and warning-clean builds (`-Wall -Wextra` / `/W4`).
- **Verification:** Build cleanly, run unit tests/sanitizers, and use `mcp-debugger` (LLDB/GDB) for runtime crashes or memory faults.
""",
    "Excel VBA": """## Excel VBA Engineering Rules
- **Backup First:** Always ensure a fresh workbook backup exists under `Backups/` before importing or modifying VBA modules.
- **Source Control Friendly:** Keep exported `.bas` / `.cls` / `.frm` files clean under `src/` and avoid modifying binary workbooks blindly.
- **Verification:** Confirm Option Explicit, 64-bit `PtrSafe` declarations, error handling, and clean import/export round-trips.
""",
    "C# / VB.NET": """## C# / VB.NET Engineering Rules
- **Build & Test Gate:** Run `dotnet build` and `dotnet test` after code changes and confirm zero new warnings/errors.
- **Clean Architecture:** Follow existing solution conventions, naming standards, and dependency injection patterns.
- **Secrets:** Use user-secrets or environment variables; never commit connection strings or keys.
""",
}

_PLATFORM_DOCS_HINTS: dict[str, str] = {
    "IT Services": "Windows/AD/PowerShell -> `docs_ms_learn` | Networking/RFCs -> `docs_ietf_rfc` | macOS -> `docs_apple` | Linux -> `docs_linux_wiki`/`docs_tldr` | CVEs -> `docs_cve_intel` | Docker/Nginx -> `docs_context7`",
    "WordPress & Websites": "WordPress -> `docs_wordpress` | PHP 8 -> `docs_php` | HTML/CSS/JS/HTTP -> `docs_mdn`",
    "Python": "Python 3 stdlib/APIs -> `docs_python` | Third-party libs -> `docs_context7`",
    "PowerShell": "PowerShell/Windows/AD -> `docs_ms_learn` | CLI flags -> `docs_tldr`",
    "PHP": "PHP 8 -> `docs_php` | HTML/CSS/JS/HTTP -> `docs_mdn`",
    "C / C++": "CLI/compiler flags -> `docs_tldr` | Libraries -> `docs_context7`",
    "Excel VBA": "Excel/Office/Win32 -> `docs_ms_learn`",
    "C# / VB.NET": ".NET/C#/Azure -> `docs_ms_learn`",
}


def render_cross_os_rules_block(
    primary_platform: str = "IT Services",
    extra_platforms: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Render a concise, platform-scoped HUB:CROSS_OS_OPS block (zero unrelated domain bloat)."""
    plats: list[str] = []
    for p in [primary_platform, *(extra_platforms or ())]:
        s = str(p or "").strip()
        if s and s not in plats:
            plats.append(s)
    is_ops = any(p in ("IT Services", "PowerShell") for p in plats)
    docs_parts: list[str] = []
    for p in plats:
        hint = _PLATFORM_DOCS_HINTS.get(p)
        if hint and hint not in docs_parts:
            docs_parts.append(hint)
    docs_line = " | ".join(docs_parts) if docs_parts else "CLI flags -> `docs_tldr`"
    lines = [
        "<!-- HUB:CROSS_OS_OPS:START -->",
        "## Default Cross-OS Target Administration Rules",
        "- **Clean, Compact & Succinct Coding (Mandatory):** All code must be clean, compact, and succinct — clear, idiomatic, minimal, with zero dead code or boilerplate.",
        "- **Default OS Shell:** Use **PowerShell** (`powershell-scripting`) on Windows and **Bash** (`bash-scripting`) on Linux/macOS.",
        "- **Output & Session Discipline:** Cap directory/log commands (`-Depth 2`, `Select-Object -First 30`, `| head -n 60`); avoid re-reading unchanged files already in context; keep one focused phase per Cline session (<40 messages).",
    ]
    if is_ops:
        lines.append(
            "- **Remote Targets (Read-Only First):** Run `SysAdmin\\bin\\sysadmin-run.ps1 -Target <alias> -Command \"<cmd>\"` "
            "(WinRM for Windows, OpenSSH+DPAPI for macOS/Linux; zero SSH keys on temporary hosts). Present root cause, backup, exact change, and rollback before mutating."
        )
    lines.append(f"- **Authoritative Docs (only when `docs-hub` MCP is enabled):** {docs_line}.")
    lines.append("- **Strict Security:** Never print, log, or commit passwords, API keys, private keys, or DPAPI blobs; never send secrets to Cloud LLMs.")
    lines.append("<!-- HUB:CROSS_OS_OPS:END -->")
    return "\n".join(lines)


DEFAULT_CROSS_OS_RULES_BLOCK = render_cross_os_rules_block("IT Services")


def is_reparse_or_symlink(path: str | Path) -> bool:
    """Return True if path is a POSIX symlink or Windows NTFS directory junction / reparse point."""
    p = Path(path)
    try:
        if p.is_symlink():
            return True
    except OSError:
        pass
    is_junc = getattr(os.path, "isjunction", None)
    if callable(is_junc):
        try:
            if is_junc(str(p)):
                return True
        except OSError:
            pass
    if os.name == "nt":
        try:
            st = os.lstat(str(p))
            return bool(getattr(st, "st_file_attributes", 0) & 0x0400)
        except OSError:
            return False
    return False


def ensure_project_junction(
    project_dir: str | Path,
    project_name: str = "",
    *,
    projects_root: Path | None = None,
) -> dict:
    """Ensure an external project folder has a Directory Junction (Windows) or Symlink (macOS/Linux) inside Projects\\.

    Non-destructive & idempotent:
      - Skips projects already physically inside Projects\\ ('internal').
      - Skips ancestors of Projects\\ (e.g. APP_ROOT or drive root) to prevent infinite directory recursion ('ancestor_skipped').
      - Reuses any existing junction/symlink in Projects\\ already pointing to the same physical target ('already_linked').
      - Disambiguates colliding names cleanly without overwriting existing directories or other links.
    """
    import subprocess
    import sys

    raw = str(project_dir or "").strip()
    if not raw:
        return {"ok": False, "status": "missing", "link_path": "", "target_path": ""}
    try:
        target = Path(raw).resolve()
    except OSError:
        return {"ok": False, "status": "missing", "link_path": "", "target_path": raw}
    if not target.is_dir():
        return {"ok": False, "status": "missing", "link_path": "", "target_path": str(target)}

    proj_root = Path(projects_root).resolve() if projects_root is not None else PROJECTS_ROOT.resolve()
    proj_root.mkdir(parents=True, exist_ok=True)

    t_norm = os.path.normcase(str(target))
    r_norm = os.path.normcase(str(proj_root))
    if t_norm == r_norm or t_norm.startswith(r_norm.rstrip("\\/") + os.sep):
        return {"ok": True, "status": "internal", "link_path": "", "target_path": str(target)}
    if r_norm.startswith(t_norm.rstrip("\\/") + os.sep):
        return {"ok": True, "status": "ancestor_skipped", "link_path": "", "target_path": str(target)}

    # Check if any existing link pointer (.project_link.json) or legacy junction in Projects\ already points to this target
    try:
        for ent in proj_root.iterdir():
            if ent.is_file() and ent.name.lower().endswith(".project_link.json"):
                try:
                    meta = json.loads(ent.read_text(encoding="utf-8"))
                    tp = str(meta.get("target_path") or "").strip()
                    if tp and os.path.normcase(str(Path(tp).resolve())) == t_norm:
                        return {"ok": True, "status": "already_linked", "link_path": str(ent), "target_path": str(target)}
                except Exception:
                    continue
            elif is_reparse_or_symlink(ent):
                try:
                    if os.path.normcase(str(ent.resolve())) == t_norm:
                        return {"ok": True, "status": "already_linked", "link_path": str(ent), "target_path": str(target)}
                except OSError:
                    continue
    except OSError:
        pass

    base_name = re.sub(r'[<>:"/\\|?*]+', "_", (project_name or target.name or "Project").strip()).strip(" .") or "Project"
    # Use safe non-traversable .project_link.json pointer files instead of NTFS junctions so delete/sync tools
    # can NEVER traverse out of Projects\ into external project folders.
    cand = proj_root / f"{base_name}.project_link.json"
    if cand.exists():
        parent_tag = re.sub(r'[<>:"/\\|?*]+', "_", (target.parent.name or "").strip()).strip(" .")
        alt_name = f"{base_name} ({parent_tag})" if parent_tag else f"{base_name}_2"
        cand = proj_root / f"{alt_name}.project_link.json"
        idx = 2
        while cand.exists():
            cand = proj_root / f"{base_name}_{idx}.project_link.json"
            idx += 1

    try:
        payload = {
            "name": (project_name or target.name or "Project").strip(),
            "target_path": str(target),
            "kind": "project_link",
        }
        cand.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return {"ok": True, "status": "created", "kind": "pointer_file", "link_path": str(cand), "target_path": str(target)}
    except Exception as ex:
        return {"ok": False, "status": "error", "link_path": str(cand), "target_path": str(target), "error": str(ex)}


def _hub_state_path() -> Path:
    if _hp.is_portable_install():
        port = _hp.get_portable_data_dir() / "state.json"
        if not port.is_file():
            legacy = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "DevHub" / "state.json"
            if legacy.is_file():
                try:
                    port.parent.mkdir(parents=True, exist_ok=True)
                    port.write_text(legacy.read_text(encoding="utf-8", errors="ignore"), encoding="utf-8")
                except Exception:
                    pass
        return port
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DevHub" / "state.json"


def save_last_project(project_dir: str) -> None:
    p = _hub_state_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        norm = str(Path(project_dir))
        data["last_project_dir"] = norm
        recents = [str(Path(x)) for x in data.get("recent_projects", []) if str(x).strip()]
        recents = [norm] + [r for r in recents if r.lower() != norm.lower()]
        data["recent_projects"] = recents[:10]
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def clear_last_project() -> None:
    """Clear remembered last_project_dir so Hub starts cleanly without re-opening a closed project."""
    p = _hub_state_path()
    try:
        if not p.is_file():
            return
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "last_project_dir" in data:
            data["last_project_dir"] = ""
            p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_last_project() -> str:
    p = _hub_state_path()
    if not p.is_file():
        return ""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        d = str(data.get("last_project_dir") or "").strip()
        if d and (Path(d) / PROJECT_MD_NAME).is_file():
            return d
    except Exception:
        pass
    return ""


def clear_last_project(match_dir: str = "") -> None:
    """Clear last_project_dir in state.json (optionally only when matching match_dir)."""
    p = _hub_state_path()
    if not p.is_file():
        return
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        cur = str(data.get("last_project_dir") or "").strip()
        if not match_dir or (cur and cur.lower().rstrip("\\/") == str(Path(match_dir)).lower().rstrip("\\/")):
            data["last_project_dir"] = ""
            p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def resolve_project_root(folder: str | Path) -> dict:
    """Resolve the Project root folder containing Project.md (accepting Project.md file, root folder, or subfolder)."""
    raw = str(folder or "").strip()
    if not raw:
        return {"found": False, "root": "", "resolved_from_subfolder": False, "project_md": "", "message": "No Project.md or folder selected."}
    p = Path(raw).resolve()
    if p.is_file():
        if p.name.lower() == PROJECT_MD_NAME.lower():
            return {"found": True, "root": str(p.parent), "resolved_from_subfolder": False, "project_md": str(p), "message": ""}
        if (p.parent / PROJECT_MD_NAME).is_file():
            return {"found": True, "root": str(p.parent), "resolved_from_subfolder": False, "project_md": str(p.parent / PROJECT_MD_NAME), "message": ""}
        return {
            "found": False, "root": "", "resolved_from_subfolder": False, "project_md": "",
            "message": f"Selected file '{p.name}' is not {PROJECT_MD_NAME}. Select a {PROJECT_MD_NAME} file.",
        }
    if not p.is_dir():
        return {"found": False, "root": "", "resolved_from_subfolder": False, "project_md": "", "message": f"Path does not exist: {p}"}
    direct = p / PROJECT_MD_NAME
    if direct.is_file():
        return {"found": True, "root": str(p), "resolved_from_subfolder": False, "project_md": str(direct), "message": ""}
    for anc in p.parents:
        cand = anc / PROJECT_MD_NAME
        if cand.is_file():
            return {
                "found": True, "root": str(anc), "resolved_from_subfolder": True, "project_md": str(cand),
                "message": f"Resolved Project root '{anc}' (contains {PROJECT_MD_NAME}) from subfolder '{p}'.",
            }
    return {
        "found": False, "root": "", "resolved_from_subfolder": False, "project_md": "",
        "message": f"No {PROJECT_MD_NAME} found in '{p}'. Select a {PROJECT_MD_NAME} file.",
    }


def discover_projects(projects_root: Path | None = None) -> list[dict]:
    """List all valid Projects (root folders containing Project.md) under Projects\\, workspace root, and recents."""
    root = projects_root or PROJECTS_ROOT
    out: list[dict] = []
    seen: set[str] = set()

    def _add(cand: Path) -> None:
        if not cand.is_dir() or not (cand / PROJECT_MD_NAME).is_file():
            return
        key = str(cand.resolve()).lower().rstrip("\\/")
        if key in seen:
            return
        info = load_project(str(cand))
        if info.get("exists"):
            seen.add(key)
            out.append(info)

    if projects_root is None:
        _add(IDE_ROOT)
    if root.is_dir():
        for child in sorted(root.iterdir(), key=lambda x: x.name.lower()):
            if not child.is_dir() or child.name.lower() == "templates":
                continue
            _add(child)
    if projects_root is None:
        p_st = _hub_state_path()
        if p_st.is_file():
            try:
                data = json.loads(p_st.read_text(encoding="utf-8"))
                for rec in (data.get("recent_projects") or []):
                    if str(rec).strip():
                        _add(Path(str(rec)))
            except Exception:
                pass
    return out


def normalize_folders(project_dir: str, extra_folders: list[str] | None = None) -> list[str]:
    """Return deduplicated folder list with project_dir ALWAYS first."""
    primary = str(Path(project_dir)) if (project_dir or "").strip() else ""
    out: list[str] = []
    seen: set[str] = set()
    if primary:
        out.append(primary)
        seen.add(primary.lower().rstrip("\\/"))
    for f in extra_folders or []:
        s = (f or "").strip()
        if not s:
            continue
        norm = str(Path(s))
        key = norm.lower().rstrip("\\/")
        if key and key not in seen:
            out.append(norm)
            seen.add(key)
    return out


def _render_meta_block(
    project_name: str,
    platform: str,
    project_dir: str,
    web_server: str = "",
    database: str = "",
    description: str = "",
    cline_session_id: str = "",
) -> str:
    today = _dt.date.today().isoformat()
    lines = [
        "<!-- HUB:META:START -->",
        f"- **Project Name:** {project_name}",
        f"- **Platform:** {platform}",
        f"- **Project Folder:** `{project_dir}`",
    ]
    clean_desc = vault.redact_secrets((description or "").strip()).replace("\n", " ")[:300]
    if clean_desc:
        lines.append(f"- **Description:** {clean_desc}")
    if platform == "WordPress & Websites" and (web_server or database):
        lines.append(f"- **Web Server:** {web_server or 'unspecified'}")
        lines.append(f"- **Database:** {database or 'unspecified'}")
    if (cline_session_id or "").strip():
        lines.append(f"- **Cline Session ID:** `{cline_session_id.strip()}`")
    lines.append(f"- **Last Updated:** {today}")
    lines.append("<!-- HUB:META:END -->")
    return "\n".join(lines)


_STANDARD_ROOT_DOCS = frozenset({
    "project.md", "specifications.md", "testing.md", "readme.md", "changelog.md",
    "contributing.md", "security.md", "license", "license.md", "license.txt",
    "requirements.txt", "constraints.txt", "task_packs.json",
})
_BINARY_DISTRACTION_EXTS = frozenset({
    ".docx", ".doc", ".pdf", ".pptx", ".ppt", ".lnk", ".exe", ".dll", ".msi",
    ".zip", ".7z", ".rar", ".tar", ".gz", ".iso",
})
_MOVABLE_REF_EXTS = frozenset({".docx", ".doc", ".pdf", ".pptx", ".ppt", ".txt", ".md"})
_STALE_DIR_RE = re.compile(
    r"(?i)(?:--|_(?:old|bak|backup|copy|tmp)$|^(\.build_venv|.*_venv|build|dist|releases|__pycache__|node_modules|vendor)$)"
)


def scan_spurious_artifacts(project_dir: str | Path, platform: str = "") -> list[dict]:
    """Scan a project folder root for pre-existing non-code distractions, binaries, transcripts & stale folders."""
    root = Path(project_dir)
    if not root.is_dir():
        return []
    found: list[dict] = []
    seen: set[str] = set()
    pf = (platform or "").strip()
    try:
        entries = sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError:
        return []
    for ent in entries[:250]:
        name, low = ent.name, ent.name.lower()
        if low in (".git", ".cline", "tasks", "logs", "history", "bin", "src", "tests", "config", "docs"):
            continue
        if low in _STANDARD_ROOT_DOCS or low.startswith(".clinerules") or low in (".clineignore", ".gitignore", ".ignore"):
            continue
        if ent.is_dir():
            if is_reparse_or_symlink(ent):
                continue
            if _STALE_DIR_RE.search(name):
                rel = f"{name}/"
                if rel.lower() not in seen:
                    seen.add(rel.lower())
                    is_vb = any(k in low for k in ("venv", "build", "dist", "node_modules", "vendor", "pycache", "releases"))
                    found.append({
                        "rel_path": rel, "kind": "venv_build" if is_vb else "stale_dir",
                        "size_bytes": 0, "reason": "Build/venv/release folder" if is_vb else "Stale/backup folder",
                        "recommended_ignore": True, "movable_ref": False,
                    })
            continue
        if not ent.is_file():
            continue
        ext = ent.suffix.lower()
        try:
            sz = int(ent.stat().st_size)
        except OSError:
            sz = 0
        kind, reason, movable = "", "", False
        if low.startswith("cline_history") and ext in (".txt", ".md", ".log"):
            kind, reason = "transcript", "Past AI transcript (causes search self-poisoning)"
        elif ext in (".log", ".jsonl", ".bak", ".tmp"):
            kind, reason = "log_temp", "Log / temporary file"
        elif ext in _BINARY_DISTRACTION_EXTS or (ext in (".xlsx", ".xls", ".xlsm", ".xlsb") and pf != "Excel VBA"):
            kind, reason, movable = "binary", "Binary / Office / shortcut artifact", ext in _MOVABLE_REF_EXTS
        elif ext in (".txt", ".md"):
            kind, reason, movable = "reference_doc", "Unrecognized root reference note", True
        if kind and low not in seen:
            seen.add(low)
            found.append({
                "rel_path": name, "kind": kind, "size_bytes": sz, "reason": reason,
                "recommended_ignore": True, "movable_ref": movable,
            })
    return found


def organize_reference_artifacts(project_dir: str | Path, rel_paths: list[str] | None) -> list[str]:
    """Non-destructively move selected reference docs (.docx/.pdf/.txt/.md) into docs\\reference\\."""
    root = Path(project_dir)
    if not root.is_dir() or not rel_paths:
        return []
    dest_dir = root / "docs" / "reference"
    moved: list[str] = []
    for rp in rel_paths:
        clean = str(rp or "").strip().strip("/\\")
        if not clean or "/" in clean or "\\" in clean:
            continue
        src = root / clean
        if not src.is_file() or src.suffix.lower() not in _MOVABLE_REF_EXTS:
            continue
        dest_dir.mkdir(parents=True, exist_ok=True)
        dst = dest_dir / src.name
        if dst.exists():
            continue
        try:
            src.replace(dst)
            moved.append(clean)
        except OSError:
            continue
    return moved


def _render_llm_block(llm_slots: list[dict] | None = None) -> str:
    """Render High-Level LLM Server / Model configuration WITHOUT any API keys."""
    lines = [
        "<!-- HUB:LLM:START -->",
        "## Hub LLM Configuration",
        "*(AI Primer Agent coding LLM slots — distinct from any target application's own LLM configuration.)*",
        "",
        "| Slot | Server Name | Tier | Provider | Model | Base URL | Enabled |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :---: |",
    ]
    slots = sorted((llm_slots or []), key=lambda s: int(s.get("slot", 0) or 0))
    if not slots:
        lines.append("| - | *(default)* | - | - | - | - | - |")
    else:
        for s in slots:
            lines.append(
                f"| {_safe_cell(s.get('slot', ''))} | {_safe_cell(s.get('name', ''))} "
                f"| {_safe_cell(s.get('tier', ''))} | {_safe_cell(s.get('provider', ''))} "
                f"| {_safe_cell(s.get('model', ''))} | {_safe_cell(s.get('base_url', ''))} "
                f"| {'Yes' if s.get('enabled', 1) else 'No'} |"
            )
    lines.append("<!-- HUB:LLM:END -->")
    return "\n".join(lines)


def _render_folders_block(project_dir: str, extra_folders: list[str] | None = None) -> str:
    folders = normalize_folders(project_dir, extra_folders)
    lines = [
        "<!-- HUB:FOLDERS:START -->",
        "## Active Folders",
    ]
    if folders:
        lines.append(f"1. **Project Folder:** `{folders[0]}`")
        for idx, fld in enumerate(folders[1:], start=2):
            lines.append(f"{idx}. **Folder:** `{fld}`")
    else:
        lines.append("1. *(No project folder set)*")
    lines.append("<!-- HUB:FOLDERS:END -->")
    return "\n".join(lines)


def _safe_cell(val: object) -> str:
    return str(val if val is not None else "").replace("|", "/").replace("\n", " ").strip()


def _render_targets_block(
    targets: list[dict] | None = None,
    store_usernames: bool = True,
    vault_path: Path | None = None,
    db_targets: list[dict] | None = None,
) -> str:
    """Render Active Targets + Canonical Project Targets table WITHOUT usernames, passwords, or API keys."""
    lines = [
        "<!-- HUB:TARGETS:START -->",
        "## Active Targets",
        "",
        "| Slot | Alias | OS | Protocol | Host | Port | Working Folder |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    clean_targets = sorted((targets or []), key=lambda t: int(t.get("slot", 0) or 0))
    if not clean_targets:
        lines.append("| - | *(none)* | - | - | - | - | - |")
    else:
        for t in clean_targets:
            slot = _safe_cell(t.get("slot", ""))
            alias = _safe_cell(t.get("alias", ""))
            os_name = _safe_cell(t.get("os", ""))
            proto = _safe_cell(t.get("protocol", ""))
            host = _safe_cell(t.get("host") or t.get("hostname") or "")
            port = _safe_cell(t.get("port", 0))
            rpwd = _safe_cell(t.get("remote_pwd", ""))
            user = str(t.get("user") or "").strip()
            if store_usernames and user and host:
                try:
                    vault.save_target_username(host, port, proto, user, vault_path=vault_path)
                except Exception:
                    pass
            lines.append(f"| {slot} | {alias} | {os_name} | {proto} | {host} | {port} | {rpwd} |")
    if db_targets:
        lines.extend([
            "",
            "### Attached Project Targets (Canonical Registry)",
            "",
            "| Type | Name | Host / IP | Port | Protocol | OS | URL / Folder Path | Role | Enabled |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: |",
        ])
        for dt in db_targets:
            lines.append(
                f"| {_safe_cell(dt.get('target_type', ''))} | {_safe_cell(dt.get('name', ''))} "
                f"| {_safe_cell(dt.get('host', ''))} | {_safe_cell(dt.get('port', ''))} "
                f"| {_safe_cell(dt.get('protocol', ''))} | {_safe_cell(dt.get('os_type', ''))} "
                f"| {_safe_cell(dt.get('uri_or_path', ''))} | {_safe_cell(dt.get('role', 'primary'))} "
                f"| {'Yes' if dt.get('enabled', 1) else 'No'} |"
            )
    lines.append("<!-- HUB:TARGETS:END -->")
    return "\n".join(lines)


def validate_project_folder(folder_path: str | Path) -> dict:
    """Validate whether a folder already contains valid Cline project files (Project.md, .clinerules, .clineignore)."""
    raw = str(folder_path or "").strip()
    if not raw:
        return {"valid": False, "exists": False, "missing": [PROJECT_MD_NAME, CLINERULES_NAME, CLINEIGNORE_NAME], "project_dir": "", "info": {}}
    root = Path(raw).resolve()
    if root.is_file():
        root = root.parent
    if not root.is_dir():
        return {"valid": False, "exists": False, "missing": [PROJECT_MD_NAME, CLINERULES_NAME, CLINEIGNORE_NAME], "project_dir": str(root), "info": {}}
    missing: list[str] = []
    for fname in (PROJECT_MD_NAME, CLINERULES_NAME, CLINEIGNORE_NAME):
        fp = root / fname
        try:
            if not fp.is_file() or not fp.read_text(encoding="utf-8", errors="ignore").strip():
                missing.append(fname)
        except OSError:
            missing.append(fname)
    info = load_project(str(root)) if (root / PROJECT_MD_NAME).is_file() else {}
    return {
        "valid": len(missing) == 0 and bool(info.get("exists")),
        "exists": root.is_dir(),
        "has_project_md": (root / PROJECT_MD_NAME).is_file(),
        "missing": missing,
        "project_dir": str(root),
        "info": info,
    }


def render_supplemented_rules_block(extra_platforms: list[str] | tuple[str, ...] | None) -> str:
    """Render fenced rules for additional Project Types added to a Project or Task."""
    extras: list[str] = []
    for p in (extra_platforms or ()):
        s = str(p or "").strip()
        if s and s not in extras and s in _TOPIC_RULES_BODY:
            extras.append(s)
    if not extras:
        return ""
    sections = [_TOPIC_RULES_BODY[p].strip() for p in extras]
    return (
        "<!-- HUB:SUPPLEMENTED_RULES:START -->\n"
        + "\n\n".join(sections)
        + "\n<!-- HUB:SUPPLEMENTED_RULES:END -->"
    )


def ensure_clinerules_cross_os_and_types(
    project_dir: str | Path,
    primary_platform: str,
    extra_platforms: list[str] | tuple[str, ...] | None = None,
) -> Path | None:
    """Non-destructively ensure .clinerules contains the default Cross-OS Ops rules and any supplemented Project Type rules."""
    root = Path(project_dir)
    if not root.is_dir():
        return None
    rules_path = root / CLINERULES_NAME
    if not rules_path.is_file():
        rules_path.write_text(
            render_default_clinerules(primary_platform, root.name or "Project", str(root), extra_platforms=extra_platforms),
            encoding="utf-8", newline="\n",
        )
        return rules_path
    existing = rules_path.read_text(encoding="utf-8", errors="ignore")
    updated = existing
    xosos_blk = render_cross_os_rules_block(primary_platform, extra_platforms=extra_platforms)
    if "<!-- HUB:CROSS_OS_OPS:START -->" in updated:
        updated = _replace_or_append_block(updated, "CROSS_OS_OPS", xosos_blk)
    elif "Default Cross-OS Target Administration Rules" not in updated:
        updated = updated.rstrip() + "\n\n" + xosos_blk + "\n"
    clean_extras = [str(p).strip() for p in (extra_platforms or ()) if str(p).strip() and str(p).strip() != primary_platform]
    if clean_extras:
        supp_blk = render_supplemented_rules_block(clean_extras)
        if supp_blk:
            updated = _replace_or_append_block(updated, "SUPPLEMENTED_RULES", supp_blk)
    if updated != existing:
        rules_path.write_text(updated, encoding="utf-8", newline="\n")
    return rules_path


def render_default_clinerules(
    platform: str,
    project_name: str,
    project_dir: str,
    web_server: str = "",
    database: str = "",
    extra_platforms: list[str] | tuple[str, ...] | None = None,
) -> str:
    body = _TOPIC_RULES_BODY.get(platform, _TOPIC_RULES_BODY["IT Services"]).strip()
    stack_line = ""
    if platform == "WordPress & Websites" and (web_server or database):
        stack_line = f"- **Selected Stack:** Web Server={web_server or 'unspecified'}, Database={database or 'unspecified'}\n"
    clean_extras = [str(p).strip() for p in (extra_platforms or ()) if str(p).strip() and str(p).strip() != platform]
    extra_line = f"- **Additional Project Types:** {', '.join(clean_extras)}\n" if clean_extras else ""
    supp_blk = render_supplemented_rules_block(clean_extras)
    supp_part = f"\n\n{supp_blk}" if supp_blk else ""
    xosos_blk = render_cross_os_rules_block(platform, extra_platforms=clean_extras)
    return (
        f"# Project Rules: {project_name} ({platform})\n\n"
        f"## Project Scope & Fast Context Startup\n"
        f"- **Project Folder:** `{project_dir}`\n"
        f"- **Platform:** {platform}\n"
        f"{extra_line}"
        f"{stack_line}"
        f"- **Fast Startup (Do NOT bulk-read docs):** Read `Project.md` (`## Quick State`) first; open `Specifications.md`, `Testing.md`, or `task_packs.json` **only** when modifying requirements, tests, or Task Packs.\n\n"
        f"{body}{supp_part}\n\n"
        f"{xosos_blk}\n\n"
        f"## Living Project Files (Mandatory)\n"
        f"- Keep **`Project.md`** (`## Quick State`, `## Context Restoration Prompt`, `## Specifications`), **`.clinerules`**, **`.clineignore`**, **`.gitignore`**, and **`.ignore`** up to date whenever requirements or ignored artifacts change.\n"
        f"- Store task plans/notes/logs under **`Tasks\\<YYYY-MM-DD - Task Name>\\`** (`task.md` + `task.json`; do not scan unrelated historical Tasks); edit source code in its normal project folders (`bin/`, `src/`, `tests/`, etc.).\n"
        f"- Preserve all Hub-managed `<!-- HUB:...:START -->` / `<!-- HUB:...:END -->` marker blocks inside `Project.md` and `.clinerules`.\n"
        f"- Never store passwords, API keys, tokens, or private keys in `Project.md`, `.clinerules`, ignore files, or Task files.\n"
    )


def render_default_clineignore(platform: str) -> str:
    pf_part = _TOPIC_IGNORES.get(platform, _TOPIC_IGNORES["IT Services"]).strip()
    return (
        f"# .clineignore ({platform})\n"
        f"{pf_part}\n\n"
        f"{_COMMON_ARTIFACT_IGNORES.strip()}\n\n"
        f"{_COMMON_SECRET_IGNORES.strip()}\n"
    )


def _merge_auto_ignore_block(text: str, extra_ignores: list[str]) -> str:
    clean = list(dict.fromkeys(str(x).strip().replace("\\", "/") for x in extra_ignores if str(x).strip()))
    if not clean:
        return text
    block = (
        "# HUB:AUTO_IGNORE:START\n"
        "# Detected pre-existing non-code / reference / build artifacts\n"
        + "\n".join(clean)
        + "\n# HUB:AUTO_IGNORE:END"
    )
    pat = re.compile(r"# HUB:AUTO_IGNORE:START.*?# HUB:AUTO_IGNORE:END", flags=re.S)
    if pat.search(text):
        return pat.sub(lambda _m: block, text, count=1)
    return text.rstrip() + "\n\n" + block + "\n"


def sync_project_ignore_files(
    project_dir: str | Path,
    platform: str,
    *,
    extra_ignores: list[str] | None = None,
    templates_root: Path | None = None,
    overwrite: bool = False,
) -> tuple[list[str], list[str]]:
    """Create or non-destructively update .clineignore, .gitignore, and .ignore in sync."""
    root = Path(project_dir)
    tpl_dir = get_platform_template_dir(platform, templates_root=templates_root)
    base_tpl = _render_template_file(tpl_dir / CLINEIGNORE_NAME, {"PLATFORM": platform}) or render_default_clineignore(platform)
    if "Cline_History*.txt" not in base_tpl:
        base_tpl = base_tpl.rstrip() + "\n\n" + _COMMON_ARTIFACT_IGNORES.strip() + "\n"
    extras = [str(x).strip() for x in (extra_ignores or []) if str(x).strip()]
    created, preserved = [], []
    for fname, hdr in (
        (CLINEIGNORE_NAME, None),
        (GITIGNORE_NAME, f"# .gitignore ({platform} — synced by AI Primer Agent)\n"),
        (RGIGNORE_NAME, f"# .ignore ({platform} — ripgrep/search_codebase ignore for non-git workspaces)\n"),
    ):
        fp = root / fname
        if fp.is_file() and not overwrite:
            preserved.append(fname)
            if extras:
                cur = fp.read_text(encoding="utf-8", errors="ignore")
                upd = _merge_auto_ignore_block(cur, extras)
                if upd != cur:
                    fp.write_text(upd, encoding="utf-8", newline="\n")
        else:
            body = base_tpl if hdr is None else (hdr + base_tpl)
            if extras:
                body = _merge_auto_ignore_block(body, extras)
            fp.write_text(body.rstrip() + "\n", encoding="utf-8", newline="\n")
            created.append(fname)
    return created, preserved


def render_project_md(
    project_name: str,
    platform: str,
    project_dir: str,
    extra_folders: list[str] | None = None,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    context_prompt: str | None = None,
    specifications: str | None = None,
    vault_path: Path | None = None,
    description: str = "",
    llm_slots: list[dict] | None = None,
    db_targets: list[dict] | None = None,
    cline_session_id: str = "",
) -> str:
    ctx_body = (
        context_prompt if context_prompt is not None
        else _TOPIC_CONTEXT_PROMPTS.get(platform, _TOPIC_CONTEXT_PROMPTS["IT Services"])
    ).strip()
    if specifications is not None:
        spec_body = specifications.strip()
    else:
        spec_tpl = _TOPIC_SPEC_TEMPLATES.get(platform, _TOPIC_SPEC_TEMPLATES["IT Services"])
        spec_body = spec_tpl.format(web_server=web_server or "unspecified", database=database or "unspecified").strip()

    meta_blk = _render_meta_block(
        project_name, platform, project_dir, web_server=web_server, database=database,
        description=description, cline_session_id=cline_session_id,
    )
    llm_blk = _render_llm_block(llm_slots)
    fld_blk = _render_folders_block(project_dir, extra_folders)
    tgt_blk = _render_targets_block(targets, vault_path=vault_path, db_targets=db_targets)
    return (
        f"# Project: {project_name}\n\n"
        f"{meta_blk}\n\n"
        f"## Quick State\n"
        f"- **Project Root:** `{project_dir}` (keep code, tests, logs, and builds inside this folder)\n"
        f"- **Platform:** {platform}\n"
        f"- **Entry Points / Key Files:** *(fill in as modules are added)*\n"
        f"- **Verify / Test Command:** *(fill in primary syntax & test command)*\n"
        f"- **Build / Package Command:** *(optional — fill in if packaged)*\n\n"
        f"## Context Restoration Prompt\n\n"
        f"{ctx_body}\n\n"
        f"{llm_blk}\n\n"
        f"{fld_blk}\n\n"
        f"{tgt_blk}\n\n"
        f"## Specifications\n\n"
        f"{spec_body}\n"
    )


def _replace_or_append_block(text: str, marker: str, new_block: str, insert_after_heading: bool = False) -> str:
    pat = re.compile(rf"<!-- HUB:{re.escape(marker)}:START -->.*?<!-- HUB:{re.escape(marker)}:END -->", flags=re.S)
    if pat.search(text):
        return pat.sub(lambda _m: new_block, text, count=1)
    if insert_after_heading:
        m = re.match(r"^(# .+\n+)", text)
        if m:
            return text[:m.end()] + new_block + "\n\n" + text[m.end():]
        return new_block + "\n\n" + text
    return text.rstrip() + "\n\n" + new_block + "\n"


def sync_project_md(
    project_dir: str,
    platform: str,
    extra_folders: list[str] | None = None,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    project_name: str = "",
    create_if_missing: bool = False,
    description: str | None = None,
    llm_slots: list[dict] | None = None,
    db_targets: list[dict] | None = None,
    cline_session_id: str | None = None,
) -> Path | None:
    """Update only Hub-managed fenced sections in Project.md while preserving user/AI prose."""
    root = Path(project_dir)
    md_path = root / PROJECT_MD_NAME
    if not md_path.is_file():
        if not create_if_missing:
            return None
        root.mkdir(parents=True, exist_ok=True)
        name = (project_name or "").strip() or root.name or "Project"
        content = render_project_md(
            name, platform, str(root),
            extra_folders=extra_folders, targets=targets,
            web_server=web_server, database=database,
            description=description or "", llm_slots=llm_slots,
            db_targets=db_targets, cline_session_id=cline_session_id or "",
        )
        md_path.write_text(content, encoding="utf-8", newline="\n")
        return md_path

    existing = md_path.read_text(encoding="utf-8", errors="ignore")
    parsed = parse_project_md(existing, str(root))
    name = (project_name or "").strip() or parsed.get("name") or root.name or "Project"
    existing_desc = str(parsed.get("description") or "").strip()
    incoming_desc = (description or "").strip() if description is not None else ""
    eff_desc = existing_desc if (existing_desc and (not incoming_desc or incoming_desc.startswith("Auto-discovered"))) else (incoming_desc or existing_desc)
    eff_sid = cline_session_id if cline_session_id is not None else str(parsed.get("cline_session_id") or "")
    meta_blk = _render_meta_block(
        name, platform, str(root), web_server=web_server, database=database,
        description=eff_desc, cline_session_id=eff_sid,
    )
    fld_blk = _render_folders_block(str(root), extra_folders)
    tgt_blk = _render_targets_block(targets, db_targets=db_targets)

    updated = _replace_or_append_block(existing, "META", meta_blk, insert_after_heading=True)
    if llm_slots is not None:
        updated = _replace_or_append_block(updated, "LLM", _render_llm_block(llm_slots))
    updated = _replace_or_append_block(updated, "FOLDERS", fld_blk)
    updated = _replace_or_append_block(updated, "TARGETS", tgt_blk)
    if updated != existing:
        md_path.write_text(updated, encoding="utf-8", newline="\n")
    return md_path


def create_project(
    project_dir: str,
    platform: str,
    extra_folders: list[str] | None = None,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    project_name: str = "",
    overwrite: bool = False,
    vault_path: Path | None = None,
    templates_root: Path | None = None,
    description: str = "",
    llm_slots: list[dict] | None = None,
    db_targets: list[dict] | None = None,
    extra_platforms: list[str] | None = None,
    extra_ignores: list[str] | None = None,
    move_reference_docs: bool = False,
) -> dict:
    """Create or non-destructively initialize a Project folder seeded from Projects\\Templates\\<Platform>\\."""
    root = Path(project_dir)
    root.mkdir(parents=True, exist_ok=True)
    detected_spurious = scan_spurious_artifacts(root, platform)
    eff_ignores = list(extra_ignores) if extra_ignores is not None else [
        it["rel_path"] for it in detected_spurious if it.get("recommended_ignore")
    ]
    moved_refs: list[str] = []
    if move_reference_docs and eff_ignores:
        movable_set = {it["rel_path"] for it in detected_spurious if it.get("movable_ref")}
        to_move = [p for p in eff_ignores if p in movable_set]
        moved_refs = organize_reference_artifacts(root, to_move)
        if moved_refs:
            moved_low = {m.lower() for m in moved_refs}
            eff_ignores = [p for p in eff_ignores if p.lower() not in moved_low] + ["docs/reference/"]
    (root / TASKS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (root / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (root / HISTORY_DIR_NAME).mkdir(parents=True, exist_ok=True)
    name = (project_name or "").strip() or root.name or "Project"
    tpl_dir = get_platform_template_dir(platform, templates_root=templates_root)
    tpl_vars = {
        "PROJECT_NAME": name,
        "PLATFORM": platform,
        "TOPIC": platform,
        "PROJECT_DIR": str(root),
        "DATE": _dt.date.today().isoformat(),
        "WEB_SERVER": web_server or "unspecified",
        "DATABASE": database or "unspecified",
    }
    created: list[str] = []
    preserved: list[str] = []

    md_path = root / PROJECT_MD_NAME
    if md_path.is_file() and not overwrite:
        sync_project_md(
            str(root), platform, extra_folders=extra_folders, targets=targets,
            web_server=web_server, database=database, project_name=name,
            description=description or None, llm_slots=llm_slots, db_targets=db_targets,
        )
        preserved.append(PROJECT_MD_NAME)
    else:
        existing_specs = None
        legacy_spec = root / "Specifications.md"
        if legacy_spec.is_file():
            raw_spec = legacy_spec.read_text(encoding="utf-8", errors="ignore").strip()
            if raw_spec:
                existing_specs = (
                    "> Imported from existing `Specifications.md` (kept intact alongside `Project.md`).\n\n"
                    f"{raw_spec}"
                )
        seeded_md = None if existing_specs else _render_template_file(tpl_dir / PROJECT_MD_NAME, tpl_vars)
        if seeded_md:
            md_path.write_text(seeded_md, encoding="utf-8", newline="\n")
            sync_project_md(
                str(root), platform, extra_folders=extra_folders, targets=targets,
                web_server=web_server, database=database, project_name=name,
                description=description, llm_slots=llm_slots, db_targets=db_targets,
            )
        else:
            content = render_project_md(
                name, platform, str(root),
                extra_folders=extra_folders, targets=targets,
                web_server=web_server, database=database,
                specifications=existing_specs,
                vault_path=vault_path,
                description=description, llm_slots=llm_slots, db_targets=db_targets,
            )
            md_path.write_text(content, encoding="utf-8", newline="\n")
        created.append(PROJECT_MD_NAME)

    rules_path = root / CLINERULES_NAME
    if rules_path.is_file() and not overwrite:
        preserved.append(CLINERULES_NAME)
        ensure_clinerules_cross_os_and_types(root, platform, extra_platforms=extra_platforms)
    else:
        seeded_rules = _render_template_file(tpl_dir / CLINERULES_NAME, tpl_vars)
        rules_path.write_text(
            seeded_rules or render_default_clinerules(
                platform, name, str(root), web_server=web_server, database=database, extra_platforms=extra_platforms,
            ),
            encoding="utf-8", newline="\n",
        )
        if seeded_rules:
            ensure_clinerules_cross_os_and_types(root, platform, extra_platforms=extra_platforms)
        created.append(CLINERULES_NAME)

    ign_created, ign_preserved = sync_project_ignore_files(
        root, platform, extra_ignores=eff_ignores, templates_root=templates_root, overwrite=overwrite,
    )
    created.extend(ign_created)
    preserved.extend(ign_preserved)

    test_path = root / TESTING_MD_NAME
    if test_path.is_file() and not overwrite:
        preserved.append(TESTING_MD_NAME)
    else:
        seeded_test = (
            _render_template_file(tpl_dir / TESTING_MD_NAME, tpl_vars)
            or _render_template_file(get_common_template_dir(templates_root) / TESTING_MD_NAME, tpl_vars)
        )
        if not seeded_test:
            seeded_test = (
                f"# {name} — Testing Plan ({platform})\n\n"
                f"**Project:** [`Project.md`](Project.md) | **Platform:** {platform} | **Created:** {tpl_vars['DATE']}\n\n"
                f"## Verification Status\n- **Status:** Not Started\n"
            )
        test_path.write_text(seeded_test, encoding="utf-8", newline="\n")
        created.append(TESTING_MD_NAME)

    spec_path = root / SPECIFICATIONS_MD_NAME
    if spec_path.is_file() and not overwrite:
        preserved.append(SPECIFICATIONS_MD_NAME)
    else:
        seeded_spec = (
            _render_template_file(tpl_dir / SPECIFICATIONS_MD_NAME, tpl_vars)
            or _render_template_file(get_common_template_dir(templates_root) / SPECIFICATIONS_MD_NAME, tpl_vars)
        )
        if not seeded_spec:
            spec_tpl = _TOPIC_SPEC_TEMPLATES.get(platform, _TOPIC_SPEC_TEMPLATES["IT Services"])
            seeded_spec = (
                f"# {name} — Living Specifications ({platform})\n\n"
                f"**Project:** [`Project.md`](Project.md) | **Testing Plan:** [`Testing.md`](Testing.md) | **Created:** {tpl_vars['DATE']}\n\n"
                f"## Functional & Technical Specifications (ISO/IEC/IEEE 29148 / 42010)\n\n"
                f"{spec_tpl.format(web_server=web_server or 'unspecified', database=database or 'unspecified')}\n"
            )
        spec_path.write_text(seeded_spec, encoding="utf-8", newline="\n")
        created.append(SPECIFICATIONS_MD_NAME)

    tp_path = root / TASK_PACKS_JSON_NAME
    if tp_path.is_file() and not overwrite:
        preserved.append(TASK_PACKS_JSON_NAME)
    else:
        merged_tp = build_merged_task_packs(platform, tpl_vars, templates_root=templates_root)
        if merged_tp.get("packs"):
            tp_path.write_text(json.dumps(merged_tp, indent=2) + "\n", encoding="utf-8", newline="\n")
            created.append(TASK_PACKS_JSON_NAME)

    info = load_project(str(root))
    info["created_files"] = created
    info["preserved_files"] = preserved
    info["template_dir"] = str(tpl_dir) if tpl_dir.is_dir() else ""
    info["detected_spurious"] = detected_spurious
    info["auto_ignored"] = eff_ignores
    info["moved_reference_docs"] = moved_refs
    return info


def parse_project_md(text: str, project_dir: str) -> dict:
    """Parse Project.md into structured project metadata, folders, targets, and prose sections."""
    root = Path(project_dir)
    name = root.name or "Project"
    m_title = re.search(r"^#\s+Project:\s*(.+)$", text, flags=re.M)
    if m_title:
        name = m_title.group(1).strip()

    platform = ""
    web_server = ""
    database = ""
    description = ""
    cline_session_id = ""
    m_meta = re.search(r"<!-- HUB:META:START -->(.*?)<!-- HUB:META:END -->", text, flags=re.S)
    meta_src = m_meta.group(1) if m_meta else text
    for pat, key in [
        (r"\*\*Project Name:\*\*\s*(.+)", "name"),
        (r"\*\*(?:Project Type|Platform|Topic):\*\*\s*(.+)", "platform"),
        (r"\*\*Description:\*\*\s*(.+)", "description"),
        (r"\*\*Web Server:\*\*\s*(.+)", "web_server"),
        (r"\*\*Database:\*\*\s*(.+)", "database"),
        (r"\*\*Cline Session ID:\*\*\s*`?([^`\s]+)`?", "cline_session_id"),
    ]:
        mm = re.search(pat, meta_src)
        if mm:
            val = mm.group(1).strip()
            if key == "name" and val:
                name = val
            elif key == "platform":
                platform = val
            elif key == "description":
                description = val
            elif key == "web_server":
                web_server = val
            elif key == "database":
                database = val
            elif key == "cline_session_id":
                cline_session_id = val

    raw_folders: list[str] = []
    m_fld = re.search(r"<!-- HUB:FOLDERS:START -->(.*?)<!-- HUB:FOLDERS:END -->", text, flags=re.S)
    if m_fld:
        for ln in m_fld.group(1).splitlines():
            bm = re.search(r"`([^`]+)`", ln)
            if bm:
                raw_folders.append(bm.group(1).strip())
    extra = [
        f for f in raw_folders
        if str(Path(f)).lower().rstrip("\\/") != str(root).lower().rstrip("\\/")
    ]
    folders = normalize_folders(str(root), extra)

    targets: list[dict] = []
    m_tgt = re.search(r"<!-- HUB:TARGETS:START -->(.*?)<!-- HUB:TARGETS:END -->", text, flags=re.S)
    if m_tgt:
        tgt_lines = m_tgt.group(1).splitlines()
        has_legacy_user = any("| User |" in ln for ln in tgt_lines)
        for ln in tgt_lines:
            s = ln.strip()
            if not s.startswith("|") or s.startswith("| ---") or s.startswith("| :---") or "| Slot |" in s:
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 6 or not cells[0].isdigit():
                continue
            proto = cells[3]
            host = cells[4]
            port_val = int(cells[5]) if cells[5].isdigit() else 0
            if has_legacy_user and len(cells) >= 8:
                user_val = cells[6]
                rpwd_val = cells[7]
            else:
                user_val = vault.get_target_username(host, port_val, proto)
                rpwd_val = cells[6] if len(cells) > 6 else ""
            targets.append({
                "slot": int(cells[0]),
                "alias": cells[1],
                "os": cells[2],
                "protocol": proto,
                "host": host,
                "hostname": host,
                "port": port_val,
                "user": user_val,
                "remote_pwd": rpwd_val,
            })

    llm_slots: list[dict] = []
    m_llm = re.search(r"<!-- HUB:LLM:START -->(.*?)<!-- HUB:LLM:END -->", text, flags=re.S)
    if m_llm:
        for ln in m_llm.group(1).splitlines():
            s = ln.strip()
            if not s.startswith("|") or s.startswith("| ---") or s.startswith("| :---") or "| Slot |" in s:
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) >= 7 and cells[0].isdigit():
                llm_slots.append({
                    "slot": int(cells[0]),
                    "name": cells[1],
                    "tier": cells[2],
                    "provider": cells[3].lower() or "openai",
                    "model": cells[4],
                    "base_url": cells[5],
                    "enabled": cells[6].lower() in ("yes", "true", "1", "enabled"),
                })

    def _extract_section(heading: str) -> str:
        pat = re.compile(rf"^##\s+{re.escape(heading)}\s*\n(.*?)(?=^##\s+|^<!-- HUB:|\Z)", flags=re.M | re.S)
        m = pat.search(text)
        return m.group(1).strip() if m else ""

    return {
        "exists": True,
        "project_dir": str(root),
        "project_md": str(root / PROJECT_MD_NAME),
        "name": name,
        "platform": platform,
        "description": description,
        "cline_session_id": cline_session_id,
        "web_server": web_server,
        "database": database,
        "folders": folders,
        "extra_folders": folders[1:],
        "targets": targets,
        "llm_slots": llm_slots,
        "context_prompt": _extract_section("Context Restoration Prompt"),
        "specifications": _extract_section("Specifications"),
    }


def load_project(project_dir: str) -> dict:
    """Load Project.md from project_dir if present; otherwise return exists=False descriptor."""
    root = Path(project_dir)
    md_path = root / PROJECT_MD_NAME
    if not md_path.is_file():
        return {
            "exists": False,
            "project_dir": str(root),
            "project_md": str(md_path),
            "name": root.name or "Project",
            "platform": "",
            "description": "",
            "cline_session_id": "",
            "web_server": "",
            "database": "",
            "folders": normalize_folders(str(root), []),
            "extra_folders": [],
            "targets": [],
            "llm_slots": [],
            "context_prompt": "",
            "specifications": "",
        }
    text = md_path.read_text(encoding="utf-8", errors="ignore")
    return parse_project_md(text, str(root))


def sanitize_task_name(name: str) -> str:
    """Turn a user-provided Task name into a safe Windows/POSIX folder component."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:80] or "Untitled Task"


def _render_task_md(
    task_name: str,
    platform: str,
    updated_at: str,
    turns: list[tuple[str, str]],
    agent: str = "",
    llm_provider: str = "",
    llm_model: str = "",
    draft_prompt: str = "",
) -> str:
    lines = [
        f"# Task: {task_name}",
        "",
        f"- **Platform:** {platform or 'unspecified'}",
        f"- **Updated:** {updated_at}",
    ]
    if agent:
        lines.append(f"- **Agent:** {agent}")
    if llm_provider or llm_model:
        lines.append(f"- **LLM:** {llm_provider or 'unknown'} / {llm_model or 'unknown'}")
    lines.extend(["", "## Task Transcript", ""])
    if not turns:
        lines.append("*(No entries yet.)*")
    else:
        for role, body in turns:
            who = "User" if role == "user" else "Agent"
            lines.append(f"### {who}")
            lines.append("")
            lines.append(body.strip())
            lines.append("")
    if draft_prompt.strip():
        lines.extend(["", "## Saved Draft Input", "", draft_prompt.strip(), ""])
    return "\n".join(lines).rstrip() + "\n"


def create_task(
    project_dir: str,
    task_name: str,
    platform: str = "",
    agent: str = "",
    llm_provider: str = "",
    llm_model: str = "",
    llm_base_url: str = "",
) -> dict:
    """Create a new Task subfolder under <project_dir>\\Tasks\\YYYY-MM-DD - <Name>\\."""
    root = Path(project_dir)
    tasks_root = root / TASKS_DIR_NAME
    tasks_root.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_task_name(task_name)
    today = _dt.date.today().isoformat()
    base = f"{today} - {safe_name}"
    tdir = tasks_root / base
    idx = 2
    while tdir.exists():
        tdir = tasks_root / f"{base} ({idx})"
        idx += 1
    tdir.mkdir(parents=True, exist_ok=True)
    (root / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (tdir / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    return save_task(
        str(root), safe_name, [], session_id=None, platform=platform, task_dir=str(tdir),
        agent=agent, llm_provider=llm_provider, llm_model=llm_model, llm_base_url=llm_base_url,
    )


def save_task(
    project_dir: str,
    task_name: str,
    turns: list[tuple[str, str]],
    session_id: str | None = None,
    platform: str = "",
    task_dir: str | None = None,
    agent: str = "",
    llm_provider: str = "",
    llm_model: str = "",
    llm_base_url: str = "",
    draft_prompt: str = "",
) -> dict:
    """Save Task state cleanly to task.md (human/AI) and task.json (exact session, draft, Agent & LLM)."""
    root = Path(project_dir)
    tasks_root = root / TASKS_DIR_NAME
    tasks_root.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_task_name(task_name)
    if task_dir:
        tdir = Path(task_dir)
        tdir.mkdir(parents=True, exist_ok=True)
    else:
        today = _dt.date.today().isoformat()
        tdir = tasks_root / f"{today} - {safe_name}"
        tdir.mkdir(parents=True, exist_ok=True)
    (root / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    (tdir / LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)

    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    norm_turns = [
        (str(r), vault.redact_secrets(str(t)))
        for r, t in (turns or []) if str(t).strip()
    ]
    clean_draft = vault.redact_secrets(draft_prompt or "").strip()
    meta = {
        "name": safe_name,
        "platform": platform,
        "session_id": session_id or "",
        "agent": agent or "",
        "llm_provider": llm_provider or "",
        "llm_model": llm_model or "",
        "llm_base_url": llm_base_url or "",
        "draft_prompt": clean_draft,
        "updated_at": now_iso,
        "turns": [{"role": r, "text": t} for r, t in norm_turns],
    }
    (tdir / TASK_JSON_NAME).write_text(json.dumps(meta, indent=2), encoding="utf-8", newline="\n")
    (tdir / TASK_MD_NAME).write_text(
        _render_task_md(
            safe_name, platform, now_iso, norm_turns,
            agent=agent, llm_provider=llm_provider, llm_model=llm_model, draft_prompt=clean_draft,
        ),
        encoding="utf-8", newline="\n",
    )
    return {
        "name": safe_name,
        "folder_name": tdir.name,
        "task_dir": str(tdir),
        "task_md": str(tdir / TASK_MD_NAME),
        "task_json": str(tdir / TASK_JSON_NAME),
        "platform": platform,
        "session_id": session_id or "",
        "agent": agent or "",
        "llm_provider": llm_provider or "",
        "llm_model": llm_model or "",
        "llm_base_url": llm_base_url or "",
        "draft_prompt": clean_draft,
        "updated_at": now_iso,
        "turns": norm_turns,
    }


def list_tasks(project_dir: str) -> list[dict]:
    """List saved Tasks under <project_dir>\\Tasks\\ sorted newest-first."""
    tasks_root = Path(project_dir) / TASKS_DIR_NAME
    if not tasks_root.is_dir():
        return []
    out: list[dict] = []
    for child in tasks_root.iterdir():
        if not child.is_dir():
            continue
        has_std = (child / TASK_JSON_NAME).is_file() or (child / TASK_MD_NAME).is_file()
        has_legacy = any(child.glob("*.md"))
        if not (has_std or has_legacy):
            continue
        rec = load_task(str(child))
        if rec:
            out.append(rec)
    out.sort(key=lambda x: (x.get("updated_at") or "", x.get("folder_name") or ""), reverse=True)
    return out


def load_task(task_dir: str) -> dict | None:
    """Load a Task from task.json (or fall back to task.md / legacy *.md)."""
    tdir = Path(task_dir)
    if not tdir.is_dir():
        return None
    jpath = tdir / TASK_JSON_NAME
    mpath = tdir / TASK_MD_NAME
    if jpath.is_file():
        try:
            doc = json.loads(jpath.read_text(encoding="utf-8", errors="ignore"))
            turns = [
                (str(t.get("role", "user")), str(t.get("text", "")))
                for t in (doc.get("turns") or [])
                if isinstance(t, dict) and str(t.get("text", "")).strip()
            ]
            return {
                "name": str(doc.get("name") or tdir.name),
                "folder_name": tdir.name,
                "task_dir": str(tdir),
                "task_md": str(mpath),
                "task_json": str(jpath),
                "platform": str(doc.get("platform") or doc.get("topic") or ""),
                "session_id": str(doc.get("session_id") or ""),
                "agent": str(doc.get("agent") or ""),
                "llm_provider": str(doc.get("llm_provider") or ""),
                "llm_model": str(doc.get("llm_model") or ""),
                "llm_base_url": str(doc.get("llm_base_url") or ""),
                "draft_prompt": str(doc.get("draft_prompt") or ""),
                "updated_at": str(doc.get("updated_at") or ""),
                "turns": turns,
            }
        except Exception:
            pass
    md_cand = mpath if mpath.is_file() else next(iter(sorted(tdir.glob("*.md"))), None)
    if md_cand and md_cand.is_file():
        raw = md_cand.read_text(encoding="utf-8", errors="ignore")
        m_title = re.search(r"^#\s+(?:Task:\s*)?(.+)$", raw, flags=re.M)
        name = m_title.group(1).strip() if m_title else tdir.name
        turns: list[tuple[str, str]] = []
        for m in re.finditer(r"^###\s+(User|Agent)\s*\n(.*?)(?=^###\s+|\Z)", raw, flags=re.M | re.S):
            role = "user" if m.group(1) == "User" else "assistant"
            body = m.group(2).strip()
            if body:
                turns.append((role, body))
        if not turns and raw.strip():
            turns.append(("assistant", raw.strip()))
        return {
            "name": name,
            "folder_name": tdir.name,
            "task_dir": str(tdir),
            "task_md": str(mpath),
            "task_json": str(jpath),
            "platform": "",
            "session_id": "",
            "agent": "",
            "llm_provider": "",
            "llm_model": "",
            "llm_base_url": "",
            "draft_prompt": "",
            "updated_at": _dt.datetime.fromtimestamp(md_cand.stat().st_mtime).isoformat(timespec="seconds"),
            "turns": turns,
        }
    return None


def load_reusable_task_packs(
    platform: str = "",
    project_dir: str = "",
    templates_root: Path | None = None,
) -> list[dict]:
    """Load reusable Task Packs from <project_dir>\\task_packs.json or merged _Common + <Platform> templates."""
    if project_dir:
        pfile = Path(project_dir) / TASK_PACKS_JSON_NAME
        if pfile.is_file():
            try:
                doc = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
                packs = doc.get("packs")
                if isinstance(packs, list) and packs:
                    return packs
            except Exception:
                pass
    eff_platform = platform
    proj_name = Path(project_dir).name if project_dir else "Project"
    if project_dir and not eff_platform:
        info = load_project(project_dir)
        eff_platform = info.get("platform") or "Python"
        proj_name = info.get("name") or proj_name
    tpl_vars = {
        "PROJECT_NAME": proj_name,
        "PLATFORM": eff_platform or "Python",
        "PROJECT_DIR": project_dir or "",
        "DATE": _dt.date.today().isoformat(),
        "WEB_SERVER": "unspecified",
        "DATABASE": "unspecified",
    }
    return list(build_merged_task_packs(eff_platform or "Python", tpl_vars, templates_root=templates_root).get("packs") or [])


def create_task_from_pack(
    project_dir: str,
    pack_id: str,
    platform: str = "",
    db_path: Path | None = None,
    templates_root: Path | None = None,
) -> dict:
    """Instantiate a reusable Task Pack into <project_dir>\\Tasks\\ + SQLite tasks & planned task_actions."""
    import hub_db as hdb

    info = load_project(project_dir)
    eff_platform = platform or info.get("platform") or "Python"
    proj_name = info.get("name") or Path(project_dir).name or "Project"
    packs = load_reusable_task_packs(eff_platform, project_dir=project_dir, templates_root=templates_root)
    pack = next((p for p in packs if str(p.get("pack_id") or "").lower() == str(pack_id).strip().lower()), None)
    if pack is None:
        raise ValueError(f"Unknown reusable Task Pack ID: {pack_id!r}")

    title = str(pack.get("title") or pack_id).strip()
    steps = list(pack.get("steps") or [])
    steps_md = "\n".join(
        f"{s.get('seq_no', i + 1)}. **{s.get('title', 'Step')}** (`{s.get('action_type', 'command')}`): "
        f"{s.get('command_hint', '')} — *Expected:* {s.get('expected', '')}"
        for i, s in enumerate(steps)
    ) or "*(No steps defined)*"

    task_rec = create_task(project_dir, f"{pack['pack_id']} {title}", platform=eff_platform)
    tdir = Path(task_rec["task_dir"])
    tpl_vars = {
        "TASK_NAME": task_rec["name"],
        "DATE": _dt.date.today().isoformat(),
        "PROJECT_NAME": proj_name,
        "PROJECT_DIR": str(Path(project_dir)),
        "PLATFORM": eff_platform,
        "PACK_ID": str(pack["pack_id"]),
        "SAFETY_MODE": str(pack.get("safety_mode") or "readonly"),
        "LINKED_REQ": str(pack.get("linked_req") or "REQ-001"),
        "LINKED_SPEC": str(pack.get("linked_spec") or "SPEC-01"),
        "DESCRIPTION": str(pack.get("description") or title),
        "STEPS_MD": steps_md,
    }
    tpl_md = _render_template_file(get_common_template_dir(templates_root) / "task_template.md", tpl_vars)
    if tpl_md:
        (tdir / TASK_MD_NAME).write_text(tpl_md, encoding="utf-8", newline="\n")
    jpath = tdir / TASK_JSON_NAME
    if jpath.is_file():
        try:
            jdoc = json.loads(jpath.read_text(encoding="utf-8", errors="ignore"))
            jdoc["pack_id"] = pack["pack_id"]
            jdoc["linked_req"] = pack.get("linked_req", "")
            jdoc["linked_spec"] = pack.get("linked_spec", "")
            jdoc["safety_mode"] = pack.get("safety_mode", "readonly")
            jdoc["steps"] = steps
            jpath.write_text(json.dumps(jdoc, indent=2) + "\n", encoding="utf-8", newline="\n")
        except Exception:
            pass

    db_task = hdb.upsert_task(
        project_dir, str(tdir), task_rec["name"], platform=eff_platform,
        description=str(pack.get("description") or title),
        status="Scheduled", db_path=db_path,
    )
    task_rec["db_task"] = db_task
    task_rec["pack"] = pack
    task_rec["actions"] = list(steps or [])
    return task_rec



