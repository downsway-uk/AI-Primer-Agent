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


def list_catalog_assets(app_root: Path | None = None) -> dict[str, dict[str, str]]:
    """Return all Skills, Tools/MCPs, and Templates currently available inside AI Primer Agent."""
    root = Path(app_root) if app_root else _hp.get_app_root()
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
    return {"skills": skills, "tools": tools, "templates": templates}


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
        if "win" in osl:
            skills.extend(["cross-os-target-admin", "powershell-scripting", "sysadmin-it-discovery"])
            tools.extend(["PowerShell (WinRM)", "Remote Desktop UI (RDP :3389)", "remote-ops MCP"])
        else:
            skills.extend(["cross-os-target-admin", "bash-scripting", "sysadmin-it-discovery"])
            tools.extend(["SSH (OpenSSH / DPAPI)", "Bash (Linux / macOS)", "remote-ops MCP"])
        if "proxmox" in osl or any("proxmox" in str(s).lower() for s in services):
            skills.extend(["devops-engineer", "sre-engineer"])
            tools.append("Proxmox CLI (qm/pct/pvesh)")
        if any("docker" in str(s).lower() for s in services):
            skills.append("devops-engineer")
            tools.extend(["Docker", "Docker Compose"])
        if any("wordpress" in str(s).lower() or "novamira" in str(s).lower() for s in services):
            skills.extend(["wordpress-router", "novamira"])
            tools.extend(["WP-CLI", "Novamira"])
        if any("open interpreter" in str(s).lower() or "interpreter" in str(s).lower() for s in services):
            skills.append("open-interpreter-ops")
            tools.extend(["Open Interpreter", "open-interpreter MCP"])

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

    att = load_attached_capabilities(sk, scope_key, db_path=db_path)
    skills.extend(att.get("skills") or [])
    tools.extend(att.get("tools") or [])
    templates.extend(att.get("templates") or [])
    final_skills, final_tools, final_templates = _dedup(skills), _dedup(tools), _dedup(templates)
    descriptions: dict[str, str] = {}
    for k in final_skills:
        descriptions[f"skill:{k}"] = catalog["skills"].get(k, f"Agent Skill '{k}' deployed for this {sk}.")
    for k in final_tools:
        descriptions[f"tool:{k}"] = catalog["tools"].get(k, f"Tool/MCP '{k}' deployed for this {sk}.")
    for k in final_templates:
        descriptions[f"template:{k}"] = catalog["templates"].get(k, f"User-input Template '{k}' for this {sk}.")
    return {"scope_kind": sk, "scope_key": scope_key, "skills": final_skills, "tools": final_tools, "templates": final_templates, "descriptions": descriptions, "attached": att}


def _match_catalog_item(asset_kind: str, query: str, catalog: dict[str, dict[str, str]]) -> str | None:
    """Return canonical catalog name if query matches an existing Skill, Tool, or Template."""
    q = str(query or "").strip()
    if not q:
        return None
    bucket_key = {"skill": "skills", "tool": "tools", "template": "templates"}.get(asset_kind.strip().lower(), "skills")
    bucket = catalog.get(bucket_key) or {}
    ql = q.lower()
    for name in bucket:
        if name.lower() == ql:
            return name
    partial = [name for name in bucket if ql in name.lower()]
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



