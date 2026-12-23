"""Deployed Skills, Tools & Templates Catalog Resolver and On-Demand Attach / AI FOSS Request Engine."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import hub_db as db
import hub_paths as _hp
import hub_playbooks as hpb
import hub_projects as hproj
import hub_skills as hsk

ASSET_KINDS: tuple[str, ...] = ("Skill", "Tool", "Template")
ALL_SKILLS_OPTION = "All Skills"
ALL_TOOLS_OPTION = "All Tools"

SKILL_FRIENDLY_LABELS: dict[str, str] = {
    "app-owner-onboarding": "Project Setup & Living Docs",
    "verification-before-completion": "Verify & Test Before Finishing",
    "debugging-wizard": "Find & Fix Errors",
    "cross-os-target-admin": "Manage Windows, Mac & Linux Computers",
    "powershell-scripting": "Windows Automation (PowerShell)",
    "bash-scripting": "Linux & macOS Automation (Bash)",
    "sysadmin-it-discovery": "Computer & Network Health Check",
    "sysadmin-incident-diagnosis": "Troubleshoot Server & System Problems",
    "devops-engineer": "Servers, Containers & Deployment",
    "sre-engineer": "System Reliability & Recovery",
    "monitoring-expert": "Logs & Performance Monitoring",
    "security-reviewer": "Security & Privacy Review",
    "github-repo-ops": "GitHub Backup & Version Control",
    "mcp-live-debugging": "Live Code Step-Debugger",
    "open-interpreter-ops": "Open Interpreter (Remote AI Assistant)",
    "python-pro": "Python Programming",
    "php-pro": "PHP Programming",
    "cpp-pro": "C / C++ Programming",
    "sql-pro": "Databases & SQL Queries",
    "csharp-expert": "C# & .NET Programming",
    "msbuild": ".NET Project Builder",
    "excel-vba-ops": "Excel Macros & VBA",
    "xlsx": "Excel Spreadsheets & Data",
    "wp-project-triage": "WordPress Health Check",
    "wp-plugin-development": "WordPress Plugins",
    "wp-wpcli-and-ops": "WordPress Admin Commands",
    "wp-performance": "WordPress Speed & Performance",
    "wp-block-development": "WordPress Page Blocks",
    "wp-block-themes": "WordPress Themes & Styles",
    "wp-rest-api": "WordPress Web APIs",
    "wp-interactivity-api": "WordPress Interactive Pages",
    "wp-patterns": "WordPress Page Layouts",
    "wp-phpstan": "WordPress Code Quality Check",
    "wp-playground": "WordPress Sandbox Preview",
    "wp-env": "Local WordPress Environment",
    "novamira": "WordPress Site Manager (Novamira)",
    "novamira-core": "WordPress Safe Operations (Novamira)",
    "web-design-guidelines": "Website Design & Accessibility",
    "web-rendered-dom-css-debug": "Live Web Page & Style Inspector",
    "wp-xampp-xdebug-dbgp": "Local WordPress Live Debugger",
    "sysops-shell-ssh-rdp-diagnostics": "Remote Terminal & Desktop Diagnostics",
    "wordpress-router": "WordPress Project Assistant",
}

TOOL_FRIENDLY_LABELS: dict[str, str] = {
    "Python": "Python Runtime",
    "NodeJS": "Node.js Runtime",
    "Cline": "AI Coding Assistant (Cline)",
    "Git": "Git Version Control",
    "GitHubCLI": "GitHub Command Tool",
    "SSH (OpenSSH / DPAPI)": "Secure Remote Terminal (SSH)",
    "PowerShell (WinRM)": "Windows Remote PowerShell (WinRM)",
    "Bash (Linux / macOS)": "Linux & macOS Terminal (Bash)",
    "Remote Desktop UI (RDP :3389)": "Windows Remote Desktop (RDP)",
    "Thonny": "Python Editor (Thonny)",
    "XAMPP": "Local Web & Database Server (XAMPP)",
    "WP-CLI": "WordPress Admin Tool (WP-CLI)",
    "Novamira": "WordPress Site Manager (Novamira)",
    "ExcelCLI": "Excel Macro Import / Export Tool",
    "Docker": "Docker Containers",
    "Docker Compose": "Docker Multi-Container Apps",
    "Proxmox CLI (qm/pct/pvesh)": "Proxmox Virtual Machine Manager",
    "Open Interpreter": "Open Interpreter AI Agent",
    "docs-hub MCP": "Official Documentation Lookup",
    "web-search MCP": "Live Internet Search",
    "mcp-debugger MCP": "Interactive Step Debugger",
    "xdebug MCP": "PHP & WordPress Live Debugger",
    "chrome-devtools MCP": "Web Browser Page Inspector",
    "remote-ops MCP": "Remote Computer Control",
    "open-interpreter MCP": "Open Interpreter Remote Bridge",
    "Log Collectors": "System & App Log Viewer",
    "HTTP/SNMP Diagnostics": "Network & Web Health Checker",
    "Security Audit / Secret Scanner": "Security & Secrets Scanner",
    ".NET SDK": ".NET Development Kit",
    "CMake": "C / C++ Build Tool (CMake)",
    "Go (golang)": "Go Programming Tools",
    "Rust (rustc / cargo)": "Rust Programming Tools",
    "SQLite / DB CLI": "Database Query Tool",
    "MySQL/MariaDB": "MySQL / MariaDB Database Tools",
}

TEMPLATE_FRIENDLY_LABELS: dict[str, str] = {
    "SysAdmin: IT Discovery & Host Baseline": "Computer & Network Health Check",
    "SysAdmin: Incident Diagnosis & Troubleshooting": "Troubleshoot System or Server Error",
    "SysAdmin: Safe Deployment & Rollback": "Safe Software Update & Rollback Plan",
    "SysAdmin / Networking: Connectivity, DNS & Ports": "Check Network, DNS & Open Ports",
    "SysAdmin / Software & Updates (Windows: winget / Windows Update)": "Install & Update Windows Software",
    "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)": "Install & Update Linux Software",
    "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)": "Install & Update macOS Software",
    "Security & Hardening Audit": "Security & Privacy Check",
    "WordPress: Site Triage, WP-CLI & Performance": "WordPress Health & Speed Check",
    "WordPress / Website: Plugin, Theme or Frontend Build": "Build WordPress Feature or Web Page",
    "App Dev: Feature Implementation & Refactor": "Build or Improve a Feature",
    "App Dev: Bug Root-Cause & Live Debug": "Find & Fix a Software Bug",
    "Excel VBA: Workbook Macro & Module Workflow": "Update Excel Macros & Workbook",
    "ISO 29119 Testing: Test Case / Test Action Design": "Create Automated Check / Test",
    "PowerShell: Script, Module or Windows Automation": "Write Windows Automation Script",
    "App Ownership: Onboard New App / Refresh Living Docs": "Set Up Project & Refresh Docs",
    "IT Services Project": "IT Support & Infrastructure Project",
    "Website / WordPress Project": "Website / WordPress Project",
    "Application Project": "Software Application Project",
    "Excel Workbook Project": "Excel Workbook Project",
}

SKILL_TO_TOOLS: dict[str, tuple[str, ...]] = {
    "app-owner-onboarding": ("Cline", "Python", "Git", "docs-hub MCP", "web-search MCP"),
    "verification-before-completion": ("Cline", "Python", "docs-hub MCP", "mcp-debugger MCP"),
    "debugging-wizard": ("Cline", "Python", "mcp-debugger MCP", "xdebug MCP", "chrome-devtools MCP", "docs-hub MCP", "web-search MCP"),
    "cross-os-target-admin": ("PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "Open Interpreter", "open-interpreter MCP"),
    "powershell-scripting": ("PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)", "remote-ops MCP", "docs-hub MCP", "Cline"),
    "bash-scripting": ("SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "docs-hub MCP", "Cline"),
    "sysadmin-it-discovery": ("PowerShell (WinRM)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "Remote Desktop UI (RDP :3389)", "remote-ops MCP", "HTTP/SNMP Diagnostics", "Proxmox CLI (qm/pct/pvesh)"),
    "sysadmin-incident-diagnosis": ("PowerShell (WinRM)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "Log Collectors", "HTTP/SNMP Diagnostics", "web-search MCP"),
    "devops-engineer": ("Docker", "Docker Compose", "Proxmox CLI (qm/pct/pvesh)", "SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP", "Git"),
    "sre-engineer": ("Proxmox CLI (qm/pct/pvesh)", "Docker", "Docker Compose", "Log Collectors", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP"),
    "monitoring-expert": ("Log Collectors", "Proxmox CLI (qm/pct/pvesh)", "Docker", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP"),
    "security-reviewer": ("Security Audit / Secret Scanner", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP", "docs-hub MCP", "web-search MCP"),
    "github-repo-ops": ("Git", "GitHubCLI", "Cline", "Security Audit / Secret Scanner"),
    "mcp-live-debugging": ("mcp-debugger MCP", "xdebug MCP", "chrome-devtools MCP", "Python", "NodeJS"),
    "open-interpreter-ops": ("Open Interpreter", "open-interpreter MCP", "SSH (OpenSSH / DPAPI)", "PowerShell (WinRM)", "remote-ops MCP"),
    "python-pro": ("Python", "Thonny", "mcp-debugger MCP", "docs-hub MCP", "Cline"),
    "php-pro": ("XAMPP", "xdebug MCP", "mcp-debugger MCP", "docs-hub MCP"),
    "cpp-pro": ("CMake", "mcp-debugger MCP", "docs-hub MCP"),
    "sql-pro": ("SQLite / DB CLI", "MySQL/MariaDB", "XAMPP", "docs-hub MCP"),
    "csharp-expert": (".NET SDK", "mcp-debugger MCP", "docs-hub MCP"),
    "msbuild": (".NET SDK", "PowerShell (WinRM)", "docs-hub MCP"),
    "excel-vba-ops": ("ExcelCLI", "docs-hub MCP", "Cline"),
    "xlsx": ("ExcelCLI", "Python", "Cline"),
    "wp-project-triage": ("XAMPP", "WP-CLI", "Novamira", "chrome-devtools MCP", "docs-hub MCP"),
    "wp-plugin-development": ("XAMPP", "WP-CLI", "Novamira", "xdebug MCP", "chrome-devtools MCP", "docs-hub MCP"),
    "wp-wpcli-and-ops": ("WP-CLI", "Novamira", "XAMPP", "SSH (OpenSSH / DPAPI)", "remote-ops MCP"),
    "wp-performance": ("XAMPP", "WP-CLI", "Novamira", "MySQL/MariaDB", "chrome-devtools MCP"),
    "novamira": ("Novamira", "WP-CLI", "XAMPP", "SSH (OpenSSH / DPAPI)"),
    "wordpress-router": ("XAMPP", "WP-CLI", "Novamira", "xdebug MCP", "chrome-devtools MCP"),
    "web-design-guidelines": ("chrome-devtools MCP", "NodeJS", "XAMPP", "docs-hub MCP"),
}

SKILL_TO_TEMPLATES: dict[str, tuple[str, ...]] = {
    "app-owner-onboarding": ("App Ownership: Onboard New App / Refresh Living Docs", "IT Services Project", "Application Project", "Website / WordPress Project", "Excel Workbook Project"),
    "verification-before-completion": ("ISO 29119 Testing: Test Case / Test Action Design", "SysAdmin: Safe Deployment & Rollback", "App Dev: Bug Root-Cause & Live Debug", "App Ownership: Onboard New App / Refresh Living Docs"),
    "debugging-wizard": ("App Dev: Bug Root-Cause & Live Debug", "SysAdmin: Incident Diagnosis & Troubleshooting", "WordPress: Site Triage, WP-CLI & Performance"),
    "cross-os-target-admin": ("IT Services Project", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "SysAdmin / Networking: Connectivity, DNS & Ports", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)"),
    "powershell-scripting": ("PowerShell: Script, Module or Windows Automation", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "SysAdmin: IT Discovery & Host Baseline", "IT Services Project", "Application Project"),
    "bash-scripting": ("SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "sysadmin-it-discovery": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin / Networking: Connectivity, DNS & Ports", "IT Services Project"),
    "sysadmin-incident-diagnosis": ("SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin / Networking: Connectivity, DNS & Ports", "IT Services Project"),
    "devops-engineer": ("SysAdmin: Safe Deployment & Rollback", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "IT Services Project"),
    "sre-engineer": ("SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "monitoring-expert": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "IT Services Project"),
    "security-reviewer": ("Security & Hardening Audit", "SysAdmin / Networking: Connectivity, DNS & Ports"),
    "github-repo-ops": ("App Ownership: Onboard New App / Refresh Living Docs", "SysAdmin: Safe Deployment & Rollback", "App Dev: Feature Implementation & Refactor"),
    "mcp-live-debugging": ("App Dev: Bug Root-Cause & Live Debug", "Application Project"),
    "open-interpreter-ops": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "python-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "php-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "cpp-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "sql-pro": ("Application Project", "App Dev: Feature Implementation & Refactor", "WordPress: Site Triage, WP-CLI & Performance"),
    "csharp-expert": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "msbuild": ("Application Project", "App Dev: Feature Implementation & Refactor"),
    "excel-vba-ops": ("Excel Workbook Project", "Excel VBA: Workbook Macro & Module Workflow"),
    "xlsx": ("Excel Workbook Project", "Excel VBA: Workbook Macro & Module Workflow"),
    "wp-project-triage": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "wp-plugin-development": ("Website / WordPress Project", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "wp-wpcli-and-ops": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "wp-performance": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "novamira": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "wordpress-router": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "web-design-guidelines": ("Website / WordPress Project", "WordPress / Website: Plugin, Theme or Frontend Build"),
}

TOOL_TO_TEMPLATES: dict[str, tuple[str, ...]] = {
    "PowerShell (WinRM)": ("PowerShell: Script, Module or Windows Automation", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "IT Services Project"),
    "Remote Desktop UI (RDP :3389)": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin / Software & Updates (Windows: winget / Windows Update)", "IT Services Project"),
    "SSH (OpenSSH / DPAPI)": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "SysAdmin / Networking: Connectivity, DNS & Ports", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)", "IT Services Project"),
    "Bash (Linux / macOS)": ("SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "remote-ops MCP": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "SysAdmin / Networking: Connectivity, DNS & Ports", "IT Services Project"),
    "Open Interpreter": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "open-interpreter MCP": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "Docker": ("SysAdmin: Safe Deployment & Rollback", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "IT Services Project"),
    "Docker Compose": ("SysAdmin: Safe Deployment & Rollback", "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)", "IT Services Project"),
    "Proxmox CLI (qm/pct/pvesh)": ("SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: Safe Deployment & Rollback", "IT Services Project"),
    "Security Audit / Secret Scanner": ("Security & Hardening Audit",),
    "HTTP/SNMP Diagnostics": ("SysAdmin / Networking: Connectivity, DNS & Ports", "SysAdmin: IT Discovery & Host Baseline", "SysAdmin: Incident Diagnosis & Troubleshooting"),
    "Log Collectors": ("SysAdmin: Incident Diagnosis & Troubleshooting", "SysAdmin: IT Discovery & Host Baseline"),
    "XAMPP": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance", "WordPress / Website: Plugin, Theme or Frontend Build", "Application Project"),
    "WP-CLI": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "Novamira": ("Website / WordPress Project", "WordPress: Site Triage, WP-CLI & Performance"),
    "xdebug MCP": ("App Dev: Bug Root-Cause & Live Debug", "WordPress / Website: Plugin, Theme or Frontend Build"),
    "chrome-devtools MCP": ("WordPress / Website: Plugin, Theme or Frontend Build", "WordPress: Site Triage, WP-CLI & Performance", "App Dev: Bug Root-Cause & Live Debug"),
    "mcp-debugger MCP": ("App Dev: Bug Root-Cause & Live Debug", "Application Project"),
    "Python": ("Application Project", "App Dev: Feature Implementation & Refactor", "App Dev: Bug Root-Cause & Live Debug"),
    "Thonny": ("Application Project", "App Dev: Feature Implementation & Refactor"),
    "ExcelCLI": ("Excel Workbook Project", "Excel VBA: Workbook Macro & Module Workflow"),
    "Git": ("App Ownership: Onboard New App / Refresh Living Docs", "SysAdmin: Safe Deployment & Rollback", "App Dev: Feature Implementation & Refactor"),
    "GitHubCLI": ("App Ownership: Onboard New App / Refresh Living Docs", "SysAdmin: Safe Deployment & Rollback"),
}


def friendly_label(kind: str, canonical: str) -> str:
    """Return a clear, plain-English display label for any Skill, Tool, or Template."""
    raw = str(canonical or "").strip()
    if not raw:
        return ""
    ak = (kind or "").strip().lower().rstrip("s")
    if ak == "skill":
        if raw in SKILL_FRIENDLY_LABELS:
            return SKILL_FRIENDLY_LABELS[raw]
        acronyms = {"sql", "php", "wp", "vba", "api", "ssh", "rdp", "mcp", "ui", "css", "dom", "sre", "it", "ai"}
        return " ".join(w.upper() if w.lower() in acronyms else w.capitalize() for w in raw.replace("_", "-").split("-") if w)
    if ak == "tool":
        if raw in TOOL_FRIENDLY_LABELS:
            return TOOL_FRIENDLY_LABELS[raw]
        if raw.endswith(" MCP"):
            return f"{friendly_label('skill', raw[:-4].strip())} Integration"
        return raw
    if ak == "template":
        return TEMPLATE_FRIENDLY_LABELS.get(raw, raw)
    return raw


def canonical_name(kind: str, label_or_canonical: str, catalog: dict[str, dict[str, str]] | None = None) -> str:
    """Resolve either a friendly display label or canonical ID back to the canonical asset ID."""
    raw = str(label_or_canonical or "").strip()
    if not raw or raw in (ALL_SKILLS_OPTION, ALL_TOOLS_OPTION, "(none)"):
        return ""
    ak = (kind or "").strip().lower().rstrip("s")
    lmap = {"skill": SKILL_FRIENDLY_LABELS, "tool": TOOL_FRIENDLY_LABELS, "template": TEMPLATE_FRIENDLY_LABELS}.get(ak, {})
    if raw in lmap:
        return raw
    rl = raw.lower()
    for cid, flbl in lmap.items():
        if flbl.lower() == rl or cid.lower() == rl:
            return cid
    if catalog:
        bucket = catalog.get(f"{ak}s") or {}
        for cid in bucket:
            if cid.lower() == rl or friendly_label(ak, cid).lower() == rl:
                return cid
    return raw


BUILTIN_TOOLS_CATALOG: dict[str, str] = {
    "Python": "Portable Python 3 runtime for scripts, automation, and testing.",
    "NodeJS": "Portable Node.js runtime for Cline CLI, JS/TS tooling, and MCP servers.",
    "Cline": "Embedded autonomous AI coding & operations CLI agent.",
    "Git": "Portable Git version control CLI.",
    "GitHubCLI": "Portable GitHub CLI (gh) for repos, issues, PRs, and releases.",
    "SSH (OpenSSH / DPAPI)": "Native OpenSSH remote terminal with Zero-Key DPAPI credentials for Linux, macOS & Network targets.",
    "PowerShell (WinRM)": "Windows PowerShell 5.1 / 7 scripting and elevated WinRM remote administration.",
    "Bash (Linux / macOS)": "POSIX/Bash shell scripting and remote SSH automation for Linux & macOS targets.",
    "Remote Desktop UI (RDP :3389)": "Native Windows Remote Desktop GUI session (:3389) for interactive remote administration.",
    "Thonny": "Portable Python IDE bundled with AI Primer Agent.",
    "XAMPP": "Portable Apache, PHP, and MariaDB stack for local WordPress & PHP development.",
    "WP-CLI": "Official WordPress command-line management tool.",
    "Novamira": "REST-first WordPress operations CLI for safe local/remote site management.",
    "ExcelCLI": "Portable Excel VBA (vba-edit) module export/import tool.",
    "Docker": "Container runtime for building and managing isolated workloads.",
    "Docker Compose": "Multi-container declarative service orchestration via compose.yaml.",
    "Proxmox CLI (qm/pct/pvesh)": "Proxmox VE virtualization CLI for managing VMs, LXC containers, and cluster status.",
    "Open Interpreter": "Optional local or remote natural-language code execution agent bridged via MCP.",
    "docs-hub MCP": "Zero-auth authoritative documentation MCP covering 11 official language & platform docs.",
    "web-search MCP": "Live DuckDuckGo / SearXNG web search MCP for current APIs and troubleshooting.",
    "mcp-debugger MCP": "Interactive live step-debugger MCP for Python, JS/TS, C/C++, C#, Go, Rust, and Java.",
    "xdebug MCP": "Interactive PHP & WordPress Xdebug 3 (port 9003) step-debugger MCP.",
    "chrome-devtools MCP": "Headless Edge DOM, CSS, console, and network inspector MCP.",
    "remote-ops MCP": "Safe read-only-first SSH, WinRM, and RDP target management MCP.",
    "open-interpreter MCP": "Cline-to-Open-Interpreter delegation and config bridge MCP.",
}


_CATALOG_CACHE: dict[str, tuple[float, dict[str, dict[str, str]]]] = {}


def list_catalog_assets(app_root: Path | None = None, *, bypass_cache: bool = False) -> dict[str, dict[str, str]]:
    """Return all Skills, Tools/MCPs, and Templates currently available inside AI Primer Agent (short-TTL cached)."""
    import time as _t
    root = Path(app_root) if app_root else _hp.get_app_root()
    ckey = str(root).lower()
    now = _t.monotonic()
    if (not bypass_cache) and ckey in _CATALOG_CACHE:
        ts, cached = _CATALOG_CACHE[ckey]
        if (now - ts) < 10.0:
            return cached
    skills_dir = root / "Skills"
    raw_skills = hsk.list_installed_skills(skills_dir if skills_dir.is_dir() else None)
    skills = {k: str(v.get("description") or f"Agent Skill '{k}'").strip() for k, v in sorted(raw_skills.items())}
    tools = dict(sorted(BUILTIN_TOOLS_CATALOG.items(), key=lambda kv: kv[0].lower()))
    templates: dict[str, str] = {}
    for pf in list(hproj.PLATFORM_TEMPLATE_DIRS.keys()):
        for et in ("project", "task"):
            for pb in hpb.list_playbooks(platform=pf, entity_type=et, app_root=root):
                title = str(pb.get("title") or "").strip()
                if title and title not in templates:
                    templates[title] = str(pb.get("summary") or pb.get("description") or f"{et.title()} template for {pf}").strip()
    out = {"skills": skills, "tools": tools, "templates": templates}
    _CATALOG_CACHE[ckey] = (now, out)
    return out


def _scope_table_col(scope_kind: str) -> tuple[str, str, str]:
    sk = (scope_kind or "project").strip().lower()
    if sk == "workspace":
        return "workspaces", "metadata_json", "lower(name) = lower(?)"
    if sk == "task":
        return "tasks", "config_override_json", "lower(task_dir) = lower(?)"
    return "projects", "config_json", "lower(folder_path) = lower(?)"


def load_attached_capabilities(
    scope_kind: str, scope_key: str, *, db_path: Path | None = None,
) -> dict[str, list[str]]:
    """Load persisted attached {skills, tools, templates} for a Project, Workspace, or Task."""
    empty: dict[str, list[str]] = {"skills": [], "tools": [], "templates": []}
    key = str(scope_key or "").strip()
    if not key:
        return empty
    tbl, col, where_sql = _scope_table_col(scope_kind)
    try:
        db.init_db(db_path)
        con = sqlite3.connect(str(db.get_db_path(db_path)), timeout=2.0)
        try:
            row = con.execute(f"SELECT {col} FROM {tbl} WHERE {where_sql} LIMIT 1", (key,)).fetchone()
        finally:
            con.close()
        doc = json.loads(str(row[0])) if (row and row[0]) else {}
        att = doc.get("attached_capabilities") if isinstance(doc, dict) else None
        if not isinstance(att, dict):
            return empty
        return {k: [str(x).strip() for x in (att.get(k) or []) if str(x).strip()] for k in ("skills", "tools", "templates")}
    except Exception:
        return empty


def save_attached_capability(
    scope_kind: str, scope_key: str, asset_kind: str, asset_name: str, *, db_path: Path | None = None,
) -> dict[str, list[str]]:
    """Persist an attached Skill, Tool, or Template into the Project/Workspace/Task JSON column."""
    key = str(scope_key or "").strip()
    ak = {"skill": "skills", "skills": "skills", "tool": "tools", "tools": "tools", "template": "templates", "templates": "templates"}.get(
        (asset_kind or "").strip().lower(), "skills"
    )
    name = str(asset_name or "").strip()
    if not key or not name:
        return load_attached_capabilities(scope_kind, key, db_path=db_path)
    tbl, col, where_sql = _scope_table_col(scope_kind)
    try:
        db.init_db(db_path)
        con = sqlite3.connect(str(db.get_db_path(db_path)), timeout=2.0)
        try:
            row = con.execute(f"SELECT id, {col} FROM {tbl} WHERE {where_sql} LIMIT 1", (key,)).fetchone()
            if not row:
                return {ak: [name], **{k: [] for k in ("skills", "tools", "templates") if k != ak}}
            try:
                doc = json.loads(str(row[1] or "{}"))
                if not isinstance(doc, dict):
                    doc = {}
            except Exception:
                doc = {}
            att = doc.get("attached_capabilities")
            if not isinstance(att, dict):
                att = {"skills": [], "tools": [], "templates": []}
            lst = [str(x).strip() for x in (att.get(ak) or []) if str(x).strip()]
            if name not in lst:
                lst.append(name)
            att[ak] = lst
            doc["attached_capabilities"] = att
            con.execute(f"UPDATE {tbl} SET {col} = ? WHERE id = ?", (json.dumps(doc, ensure_ascii=False), int(row[0])))
            con.commit()
            return {k: [str(x) for x in (att.get(k) or [])] for k in ("skills", "tools", "templates")}
        finally:
            con.close()
    except Exception:
        return {"skills": [], "tools": [], "templates": []}


def _dedup(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        s = str(it or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _sync_single_skill_to_project(project_dir: Path, skill_name: str, app_root: Path) -> bool:
    """Copy a single master Skill into <Project>/.cline/skills/<skill_name> if missing."""
    try:
        src = app_root / "Skills" / skill_name
        if not src.is_dir():
            return False
        dst = project_dir / ".cline" / "skills" / skill_name
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst)
        return True
    except Exception:
        return False


def get_deployed_capabilities(
    scope_kind: str,
    context: dict[str, Any] | None = None,
    *,
    app_root: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Resolve currently deployed Skills, Tools/MCPs, and Templates for a Project, Workspace, or Task."""
    ctx = dict(context or {})
    root = Path(app_root) if app_root else _hp.get_app_root()
    sk = (scope_kind or "project").strip().lower()
    catalog = list_catalog_assets(root)

    ptype = str(ctx.get("project_type") or "IT Services").strip()
    subcats = list(ctx.get("subcategories") or [])
    ws_os = str(ctx.get("workspace_os") or "Windows").strip()
    services = list(ctx.get("services") or [])
    connections = list(ctx.get("connections") or [])
    scope_key = str(ctx.get("scope_key") or "").strip()
    proj_dir = str(ctx.get("project_dir") or "").strip()

    skills: list[str] = ["app-owner-onboarding", "verification-before-completion", "debugging-wizard"]
    tools: list[str] = ["Cline", "Python", "docs-hub MCP", "web-search MCP"]
    templates: list[str] = []

    bundle = hproj.resolve_subcategory_bundle(ptype, subcats)
    if sk in ("project", "task"):
        skills.extend(bundle.get("skills") or [])
        tools.extend(bundle.get("tools") or [])
        tools.extend(f"{m} MCP" if not str(m).endswith("MCP") else str(m) for m in (bundle.get("mcps") or []))
        if proj_dir and Path(proj_dir).is_dir():
            local_sk = Path(proj_dir) / ".cline" / "skills"
            if local_sk.is_dir():
                skills.extend(p.name for p in sorted(local_sk.iterdir()) if p.is_dir() and (p / "SKILL.md").is_file())

    if sk in ("workspace", "task"):
        osl = ws_os.lower()
        conn_blob = " ".join(
            (str(c.get("name") or "") + " " + str(c.get("protocol") or "")) if isinstance(c, dict) else str(c)
            for c in connections
        ).lower()
        if "win" in osl:
            skills.extend(["cross-os-target-admin", "powershell-scripting", "sysadmin-it-discovery"])
            tools.extend(["PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)", "remote-ops MCP"])
        else:
            skills.extend(["cross-os-target-admin", "bash-scripting", "sysadmin-it-discovery"])
            tools.extend(["SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP"])
        if "ssh" in conn_blob:
            tools.append("SSH (OpenSSH / DPAPI)")
        if "winrm" in conn_blob or "powershell" in conn_blob:
            skills.append("powershell-scripting")
            tools.append("PowerShell (WinRM)")
        if "rdp" in conn_blob or "remote desktop" in conn_blob:
            tools.append("Remote Desktop UI (RDP :3389)")
        if "interpreter" in conn_blob or any("interpreter" in str(s).lower() for s in services):
            skills.append("open-interpreter-ops")
            tools.extend(["Open Interpreter", "open-interpreter MCP"])
        if "proxmox" in osl or any("proxmox" in str(s).lower() for s in services):
            skills.extend(["devops-engineer", "sre-engineer"])
            tools.append("Proxmox CLI (qm/pct/pvesh)")
        if any("docker" in str(s).lower() for s in services):
            skills.append("devops-engineer")
            tools.extend(["Docker", "Docker Compose"])
        if any("wordpress" in str(s).lower() or "novamira" in str(s).lower() for s in services):
            skills.extend(["wordpress-router", "novamira"])
            tools.extend(["WP-CLI", "Novamira"])

    eff_pf = ptype
    if ptype == "Software Application" and subcats:
        for sc in subcats:
            if sc in hproj.PLATFORM_TEMPLATE_DIRS:
                eff_pf = sc
                break
        if eff_pf == "Software Application":
            eff_pf = "Python"
    et = "task" if sk == "task" else "project"
    for pb in hpb.list_playbooks(platform=eff_pf, entity_type=et, workspace_os=ws_os if sk != "project" else "", app_root=root):
        t = str(pb.get("title") or "").strip()
        if t:
            templates.append(t)
    if sk == "workspace":
        for pb in hpb.list_playbooks(platform=eff_pf, entity_type="task", workspace_os=ws_os, app_root=root):
            t = str(pb.get("title") or "").strip()
            if t:
                templates.append(t)

    att = load_attached_capabilities(sk, scope_key, db_path=db_path)
    skills.extend(att.get("skills") or [])
    tools.extend(att.get("tools") or [])
    templates.extend(att.get("templates") or [])
    final_skills, final_tools, final_templates = _dedup(skills), _dedup(tools), _dedup(templates)
    skill_labels = {k: friendly_label("skill", k) for k in final_skills}
    tool_labels = {k: friendly_label("tool", k) for k in final_tools}
    template_labels = {k: friendly_label("template", k) for k in final_templates}
    descriptions: dict[str, str] = {}
    for k in final_skills:
        d = catalog["skills"].get(k, f"Agent Skill '{skill_labels[k]}' deployed for this {sk}.")
        descriptions[f"skill:{k}"] = descriptions[f"skill:{skill_labels[k]}"] = d
    for k in final_tools:
        d = catalog["tools"].get(k, f"Tool '{tool_labels[k]}' deployed for this {sk}.")
        descriptions[f"tool:{k}"] = descriptions[f"tool:{tool_labels[k]}"] = d
    for k in final_templates:
        d = catalog["templates"].get(k, f"Template '{template_labels[k]}' for this {sk}.")
        descriptions[f"template:{k}"] = descriptions[f"template:{template_labels[k]}"] = d
    return {
        "scope_kind": sk, "scope_key": scope_key,
        "skills": final_skills, "tools": final_tools, "templates": final_templates,
        "display_skills": [skill_labels[k] for k in final_skills],
        "display_tools": [tool_labels[k] for k in final_tools],
        "display_templates": [template_labels[k] for k in final_templates],
        "skill_labels": skill_labels, "tool_labels": tool_labels, "template_labels": template_labels,
        "descriptions": descriptions, "attached": att,
    }


def _kw_overlap(a: str, b: str) -> bool:
    stop = {"and", "the", "for", "with", "app", "ops", "pro", "mcp", "tool", "tools", "project", "system"}
    ta = {w for w in a.lower().replace("-", " ").replace("_", " ").replace("/", " ").split() if len(w) >= 3 and w not in stop}
    tb = {w for w in b.lower().replace("-", " ").replace("_", " ").replace("/", " ").split() if len(w) >= 3 and w not in stop}
    return bool(ta & tb)


def filter_capabilities_for_selection(
    caps: dict[str, Any], *, selected_skill: str = "", selected_tool: str = "",
) -> dict[str, Any]:
    """Dynamically filter Tools by active Skill, and filter Templates by active Skill + active Tool."""
    all_tools = list(caps.get("tools") or [])
    all_templates = list(caps.get("templates") or [])
    sk_id = canonical_name("skill", selected_skill)
    tl_id = canonical_name("tool", selected_tool)

    if sk_id:
        linked_tools = {t.lower() for t in SKILL_TO_TOOLS.get(sk_id, ())}
        filt_tools = [t for t in all_tools if t.lower() in linked_tools]
        if not filt_tools:
            sk_lbl = friendly_label("skill", sk_id)
            filt_tools = [t for t in all_tools if _kw_overlap(f"{sk_id} {sk_lbl}", f"{t} {friendly_label('tool', t)}")]
        if not filt_tools:
            filt_tools = list(all_tools)
    else:
        filt_tools = list(all_tools)

    eff_tl = tl_id if (tl_id and any(t.lower() == tl_id.lower() for t in filt_tools)) else ""

    sk_tpls: list[str] = []
    if sk_id:
        linked_st = {t.lower() for t in SKILL_TO_TEMPLATES.get(sk_id, ())}
        sk_tpls = [t for t in all_templates if t.lower() in linked_st]
        if not sk_tpls:
            sk_lbl = friendly_label("skill", sk_id)
            sk_tpls = [t for t in all_templates if _kw_overlap(f"{sk_id} {sk_lbl}", f"{t} {friendly_label('template', t)}")]

    tl_tpls: list[str] = []
    if eff_tl:
        linked_tt = {t.lower() for t in TOOL_TO_TEMPLATES.get(eff_tl, ())}
        tl_tpls = [t for t in all_templates if t.lower() in linked_tt]
        if not tl_tpls:
            tl_lbl = friendly_label("tool", eff_tl)
            tl_tpls = [t for t in all_templates if _kw_overlap(f"{eff_tl} {tl_lbl}", f"{t} {friendly_label('template', t)}")]

    if sk_id and eff_tl:
        tl_set = {t.lower() for t in tl_tpls}
        filt_templates = [t for t in sk_tpls if t.lower() in tl_set] or tl_tpls or sk_tpls or list(all_templates)
    elif eff_tl:
        filt_templates = tl_tpls or list(all_templates)
    elif sk_id:
        filt_templates = sk_tpls or list(all_templates)
    else:
        filt_templates = list(all_templates)

    return {
        "skill_id": sk_id, "tool_id": eff_tl,
        "tools": filt_tools, "templates": filt_templates,
        "display_tools": [friendly_label("tool", t) for t in filt_tools],
        "display_templates": [friendly_label("template", t) for t in filt_templates],
        "filtered_by_skill": bool(sk_id), "filtered_by_tool": bool(eff_tl),
    }


def _match_catalog_item(asset_kind: str, query: str, catalog: dict[str, dict[str, str]]) -> str | None:
    """Return canonical catalog name if query matches an existing Skill, Tool, or Template (ID or friendly label)."""
    q = str(query or "").strip()
    if not q:
        return None
    ak = asset_kind.strip().lower().rstrip("s")
    bucket_key = {"skill": "skills", "tool": "tools", "template": "templates"}.get(ak, "skills")
    bucket = catalog.get(bucket_key) or {}
    ql = q.lower()
    for name in bucket:
        if name.lower() == ql or friendly_label(ak, name).lower() == ql:
            return name
    partial = [name for name in bucket if ql in name.lower() or ql in friendly_label(ak, name).lower()]
    if len(partial) == 1:
        return partial[0]
    return None


def _build_foss_request_prompt(
    scope_kind: str, asset_kind: str, query: str, context: dict[str, Any],
) -> str:
    """Build a structured, Free & Open Source (FOSS)-only Cline deployment prompt."""
    sk_label = scope_kind.strip().title()
    ak_label = asset_kind.strip().title()
    scope_name = str(context.get("scope_label") or context.get("scope_key") or sk_label).strip()
    proj_dir = str(context.get("project_dir") or "").strip()
    ptype = str(context.get("project_type") or "").strip()
    subcats = ", ".join(context.get("subcategories") or []) or "(none)"
    ws_os = str(context.get("workspace_os") or "").strip()
    target_hint = {
        "skill": "Create a reusable Agent Skill at `<Project>\\.cline\\skills\\<slug>\\SKILL.md` (and master `Skills\\<slug>\\SKILL.md` if reusable across projects).",
        "tool": "Source a portable Free & Open Source CLI or stdio MCP server (MIT/Apache-2.0/BSD/GPL), verify install steps & current syntax via Web Search / docs-hub MCP, and configure safely with zero plaintext secrets.",
        "template": "Create a structured, reusable User-Input Template in `Data\\custom_templates.json` (or `<Project>\\Templates\\`) so users can launch it cleanly from the UI.",
    }.get(asset_kind.strip().lower(), "")
    return (
        f"ON-DEMAND {ak_label.upper()} REQUEST ({sk_label}: {scope_name})\n"
        f"Requested {ak_label}: {query}\n"
        f"Context: Project Type={ptype or 'General'} | Sub-Categories={subcats}"
        + (f" | Workspace OS={ws_os}" if ws_os else "")
        + (f" | Folder={proj_dir}" if proj_dir else "")
        + "\n\n"
        "MANDATORY REQUIREMENTS:\n"
        "1. Free & Open Source (FOSS) ONLY: Source or author only MIT, Apache-2.0, BSD, or GPL-compatible Skills, Tools, MCPs, or Templates (no proprietary/paid lock-in).\n"
        "2. Verify first: Use active Web Search (`duckduckgo`) and `docs-hub` MCP to confirm official docs, license, and current syntax before installing or writing code.\n"
        f"3. Deploy cleanly: {target_hint}\n"
        f"4. Attach & Verify: Record the deployed {ak_label} onto this {sk_label} (via `hub_capabilities.save_attached_capability`) and run a quick read-only verification test so it appears immediately in the UI dropdown."
    )


def attach_or_request_capability(
    scope_kind: str,
    asset_kind: str,
    query: str,
    *,
    scope_key: str = "",
    context: dict[str, Any] | None = None,
    app_root: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Attach an existing app Skill/Tool/Template immediately, or build an AI FOSS sourcing prompt."""
    q = str(query or "").strip()
    ak = str(asset_kind or "Skill").strip().title()
    sk = (scope_kind or "project").strip().lower()
    if not q:
        return {"ok": False, "action": "error", "summary": f"Enter or select a {ak} name first."}
    root = Path(app_root) if app_root else _hp.get_app_root()
    ctx = dict(context or {})
    key = scope_key or str(ctx.get("scope_key") or "").strip()
    catalog = list_catalog_assets(root)
    matched = _match_catalog_item(ak, q, catalog)
    if matched:
        save_attached_capability(sk, key, ak, matched, db_path=db_path)
        synced = False
        if ak.lower() == "skill":
            pdir = str(ctx.get("project_dir") or "").strip()
            if pdir and Path(pdir).is_dir():
                synced = _sync_single_skill_to_project(Path(pdir), matched, root)
        return {
            "ok": True,
            "action": "attached",
            "asset_kind": ak,
            "asset_name": matched,
            "synced_to_project": synced,
            "summary": f"[Attached] Existing {ak} '{matched}' attached to {sk.title()}." + (" (Synced to .cline\\skills)" if synced else ""),
        }
    prompt = _build_foss_request_prompt(sk, ak, q, ctx)
    return {
        "ok": True,
        "action": "ai_request",
        "asset_kind": ak,
        "query": q,
        "prompt": prompt,
        "summary": f"[AI Request] '{q}' is not in the built-in catalog — sent FOSS sourcing & deployment request to Cline.",
    }



