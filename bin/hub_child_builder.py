"""Profile-Driven Onboarding Discovery & Stripped Child Application Builder (stdlib only)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import hub_paths as _hp
import hub_skills as hsk

APP_PROFILE_FILENAME = "app_profile.json"
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CORE_CHILD_SKILLS: tuple[str, ...] = (
    "app-owner-onboarding", "github-repo-ops", "debugging-wizard",
    "verification-before-completion", "python-pro",
)
REMOTE_ACCESS_SKILLS: tuple[str, ...] = (
    "cross-os-target-admin", "sysadmin-it-discovery", "sysadmin-incident-diagnosis",
)

_STACK_DETECTORS: tuple[tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...], str], ...] = (
    ("Docker / Compose", ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", "Dockerfile"),
     ("devops-engineer", "monitoring-expert", "bash-scripting"), ("Docker",), "IT Services"),
    ("Proxmox VE", ("proxmox.yml", "proxmox.yaml", "pve.conf", "*.tf"),
     ("bash-scripting", "devops-engineer", "monitoring-expert", "sysadmin-it-discovery"), ("OpenSSH", "Proxmox CLI"), "IT Services"),
    ("WordPress", ("wp-config.php", "wp-config-sample.php", "wp-content"),
     ("wp-project-triage", "wp-plugin-development", "wp-wpcli-and-ops", "php-pro"), ("XAMPP", "WP-CLI", "Novamira"), "WordPress & Websites"),
    ("Python", ("pyproject.toml", "requirements.txt", "setup.py", "*.py"), ("python-pro",), ("Python", "Thonny"), "Python"),
    ("PowerShell", ("*.ps1", "*.psm1", "*.psd1"), ("powershell-scripting",), ("PowerShell",), "PowerShell"),
    ("Bash / Linux", ("*.sh",), ("bash-scripting",), ("OpenSSH",), ""),
    ("PHP", ("composer.json", "*.php"), ("php-pro", "sql-pro"), ("XAMPP",), "PHP"),
    (".NET / C#", ("*.csproj", "*.sln", "*.vbproj"), ("csharp-expert", "msbuild"), (".NET SDK",), "C# / VB.NET"),
    ("C / C++", ("CMakeLists.txt", "*.cpp", "*.hpp"), ("cpp-pro",), ("CMake",), "C / C++"),
    ("Excel VBA", ("*.xlsm", "*.xlsb", "*.xlam", "vba-config.toml"), ("excel-vba-ops", "xlsx"), ("ExcelCLI",), "Excel VBA"),
    ("Open Interpreter", ("open_interpreter.md", "deploy_open_interpreter.ps1", "oi_core.py"), ("open-interpreter-ops",), ("Open Interpreter",), ""),
)


def safe_project_slug(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "_", (name or "").strip()).strip(" .")[:64] or "New_Project"


def analyze_project_onboarding_needs(
    source_dir: str | Path, project_type: str = "IT Services", *,
    subcategories: list[str] | tuple[str, ...] | None = None,
    scope_description: str = "",
    extra_project_types: list[str] | tuple[str, ...] | None = None,
    include_remote_access: bool = True, include_open_interpreter: bool = False,
    remote_os_families: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Scan an opened user folder + high-level Type/Sub-Categories/Scope to identify baseline Skills, Tools & MCPs."""
    import hub_projects as hproj

    root = Path(source_dir) if source_dir else Path()
    hi_type, norm_subs = hproj.normalize_project_type_and_subcategories(project_type, subcategories)
    detected_stacks: list[str] = []
    rec_skills: list[str] = list(CORE_CHILD_SKILLS)
    rec_tools: list[str] = ["Python", "NodeJS", "Cline", "Git", "GitHubCLI"]
    rec_mcps: list[str] = ["docs-hub", "web-search", "mcp-debugger"]
    suggested_types: list[str] = []

    def _add(lst: list[str], items: Any) -> None:
        for it in (items or ()):
            s = str(it or "").strip()
            if s and s not in lst:
                lst.append(s)

    # 1) Sub-category taxonomy baseline (e.g., Proxmox VE, Docker, Windows AD/Entra, Python, WordPress/Novamira)
    bundle = hproj.resolve_subcategory_bundle(hi_type, norm_subs)
    _add(rec_skills, bundle.get("skills"))
    _add(rec_tools, bundle.get("tools"))
    _add(rec_mcps, bundle.get("mcps"))

    all_types = [hi_type, project_type] + [str(t) for t in (extra_project_types or ()) if str(t) not in (hi_type, project_type)]
    for pt in all_types:
        _add(rec_skills, hsk.PLATFORM_SKILLS.get(pt, ()))
        _add(rec_mcps, hsk.PLATFORM_MCPS.get(pt, ()))

    # 2) Scope / description keyword signals (matches SERVICE_SKILL_RULES including Proxmox, AD/Entra, Novamira, Infosec)
    scope_low = (scope_description or "").strip().lower()
    if scope_low:
        for kws, sks, _lbl in hsk.SERVICE_SKILL_RULES:
            if any(kw in scope_low for kw in kws):
                _add(rec_skills, sks)

    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", ".build_venv", "Software", "LocalLLM", "Data"}
    names_seen: list[str] = []
    if root.is_dir():
        try:
            for ent in root.iterdir():
                names_seen.append(ent.name)
                if ent.is_dir() and ent.name not in skip_dirs and not ent.name.startswith("."):
                    try:
                        names_seen.extend(sub.name for sub in list(ent.iterdir())[:40])
                    except OSError:
                        pass
        except OSError:
            pass

    for label, patterns, sks, tls, extra_pt in _STACK_DETECTORS:
        matched = any(
            (any(n.lower().endswith(pat[1:].lower()) for n in names_seen) if pat.startswith("*.") else any(n.lower() == pat.lower() for n in names_seen))
            for pat in patterns
        )
        if matched:
            detected_stacks.append(label)
            _add(rec_skills, sks)
            _add(rec_tools, tls)
            if extra_pt and extra_pt not in all_types and extra_pt not in suggested_types:
                suggested_types.append(extra_pt)

    if include_remote_access:
        _add(rec_skills, REMOTE_ACCESS_SKILLS)
        _add(rec_mcps, ("remote-ops",))
        _add(rec_tools, ("OpenSSH",))
        os_fams = [str(o).lower() for o in (remote_os_families or ("windows", "linux"))]
        if any("win" in o for o in os_fams):
            _add(rec_skills, ("powershell-scripting",))
        if any(any(k in o for k in ("linux", "mac", "unix", "network")) for o in os_fams):
            _add(rec_skills, ("bash-scripting",))

    if include_open_interpreter:
        _add(rec_skills, ("open-interpreter-ops",))
        _add(rec_mcps, ("open-interpreter",))
        _add(rec_tools, ("Open Interpreter",))

    catalog = hsk.list_installed_skills()
    return {
        "source_dir": str(root), "detected_stacks": detected_stacks,
        "recommended_skills": [s for s in rec_skills if not catalog or s in catalog],
        "missing_skills": [s for s in rec_skills if catalog and s not in catalog],
        "recommended_tools": rec_tools, "recommended_mcps": rec_mcps,
        "suggested_extra_types": suggested_types,
    }



def build_app_profile(
    project_name: str, project_type: str, source_dir: str | Path, *,
    subcategories: list[str] | tuple[str, ...] | None = None,
    scope_description: str = "",
    is_standalone_app: bool = False,
    preferred_ide: str = "",
    managed_project_dir: str | Path = "", extra_project_types: list[str] | tuple[str, ...] | None = None,
    include_remote_access: bool = True, remote_transports: list[str] | tuple[str, ...] | None = None,
    include_local_llm: bool = False, include_open_interpreter: bool = False,
    onboarding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a declarative app_profile.json scoping a managed Project or Standalone Child Application."""
    import hub_projects as hproj

    clean_name = (project_name or Path(source_dir).name or "Child Project").strip()
    hi_type, norm_subs = hproj.normalize_project_type_and_subcategories(project_type, subcategories)
    ob = onboarding or analyze_project_onboarding_needs(
        source_dir, hi_type, subcategories=norm_subs, scope_description=scope_description,
        extra_project_types=extra_project_types,
        include_remote_access=include_remote_access, include_open_interpreter=include_open_interpreter,
    )
    ptypes = [hi_type] + [str(t) for t in (extra_project_types or ()) if t and str(t) != hi_type]
    if "Python" not in ptypes:
        ptypes.append("Python")
    return {
        "schema_version": 2, "app_name": clean_name, "exe_name": safe_project_slug(clean_name),
        "project_name": clean_name, "project_type": hi_type, "subcategories": norm_subs,
        "scope_description": (scope_description or "").strip(),
        "is_standalone_app": bool(is_standalone_app),
        "preferred_ide": (preferred_ide or "").strip(),
        "project_types": ptypes,
        "source_dir": str(source_dir), "managed_project_dir": str(managed_project_dir or ""),
        "include_python_core": True, "include_remote_access": bool(include_remote_access),
        "remote_transports": list(remote_transports or (["ssh", "rdp", "powershell"] if include_remote_access else [])),
        "include_local_llm": bool(include_local_llm), "include_open_interpreter": bool(include_open_interpreter),
        "detected_stacks": list(ob.get("detected_stacks") or []), "skills": list(ob.get("recommended_skills") or []),
        "missing_skills": list(ob.get("missing_skills") or []), "tools": list(ob.get("recommended_tools") or []),
        "mcps": list(ob.get("recommended_mcps") or []),
        "ai_dynamic_provisioning": True,
    }


def build_ai_provisioning_brief(profile: dict[str, Any]) -> str:
    """Build a focused AI lifecycle provisioning prompt for Cline + Web Search + MCPs to fill project skill/tool/template gaps."""
    pname = str(profile.get("project_name") or "Project")
    ptype = str(profile.get("project_type") or "IT Services")
    subs = ", ".join(profile.get("subcategories") or []) or "(none selected)"
    scope = str(profile.get("scope_description") or "").strip() or "(infer from project folder & living docs)"
    ide = str(profile.get("preferred_ide") or "").strip()
    standalone = "Yes (Core AI Primer Agent Standalone App)" if profile.get("is_standalone_app") else "No (Managed Project)"
    skills = ", ".join(profile.get("skills") or []) or "(core baseline)"
    tools = ", ".join(profile.get("tools") or []) or "(core baseline)"
    mcps = ", ".join(profile.get("mcps") or []) or "(core baseline)"
    lines = [
        f"Run Scope-Driven Dynamic Provisioning (app-owner-onboarding Workflow C) for Project '{pname}'.",
        f"- High-Level Project Type: {ptype}",
        f"- Sub-Categories: {subs}",
        f"- Standalone Application: {standalone}",
    ]
    if ide:
        lines.append(f"- Preferred IDE: {ide}")
    lines.extend([
        f"- Project Scope / Description: {scope}",
        f"- Current Baseline Skills: {skills}",
        f"- Current Baseline Tools: {tools}",
        f"- Current Baseline MCPs: {mcps}",
        "- Action: Use Web Search, docs-hub MCP, and folder inspection to identify any additional domain-specific Skills (.cline/skills/), Tools/CLIs/MCPs, IDE integrations, or User-Input Templates (Templates/) required for this scope, present a concise plan, and deploy them non-destructively.",
    ])
    return "\n".join(lines)


def save_app_profile(target_dir: str | Path, profile: dict[str, Any]) -> Path:
    dst = Path(target_dir)
    dst.mkdir(parents=True, exist_ok=True)
    p = dst / APP_PROFILE_FILENAME
    p.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def load_app_profile(search_dir: str | Path) -> dict[str, Any] | None:
    p = Path(search_dir) / APP_PROFILE_FILENAME
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
        return doc if isinstance(doc, dict) else None
    except Exception:
        return None


def get_active_app_profile() -> dict[str, Any] | None:
    """Return active Child .exe profile if running with a bundled/root app_profile.json; else None."""
    for base in (_hp.get_app_root(), _hp.get_bundle_root()):
        prof = load_app_profile(base)
        if prof and prof.get("project_type"):
            return prof
    return None



def provision_managed_project_workspace(
    project_name: str,
    project_type: str,
    source_dir: str | Path,
    *,
    projects_root: Path | None = None,
    extra_project_types: list[str] | tuple[str, ...] | None = None,
    include_remote_access: bool = True,
    include_local_llm: bool = False,
    include_open_interpreter: bool = False,
    description: str = "",
) -> dict[str, Any]:
    """Create <APP_ROOT>\\Projects\\<Project Name>\\, run onboarding analysis, sync skills, and write app_profile.json."""
    import hub_projects as hproj

    proot = Path(projects_root) if projects_root is not None else (_hp.get_app_root() / "Projects")
    proot.mkdir(parents=True, exist_ok=True)
    src = Path(source_dir).resolve()
    slug = safe_project_slug(project_name or src.name)
    managed_dir = proot / slug
    if hproj.is_reparse_or_symlink(managed_dir):
        managed_dir = proot / f"{slug}_Workspace"
    managed_dir.mkdir(parents=True, exist_ok=True)
    (managed_dir / "Tasks").mkdir(exist_ok=True)

    ob = analyze_project_onboarding_needs(
        src, project_type, extra_project_types=extra_project_types,
        include_remote_access=include_remote_access, include_open_interpreter=include_open_interpreter,
    )
    profile = build_app_profile(
        project_name or src.name, project_type, src,
        managed_project_dir=managed_dir, extra_project_types=extra_project_types,
        include_remote_access=include_remote_access, include_local_llm=include_local_llm,
        include_open_interpreter=include_open_interpreter, onboarding=ob,
    )
    prof_path = save_app_profile(managed_dir, profile)

    hproj.create_project(
        str(managed_dir), project_type, project_name=project_name or src.name,
        extra_folders=[str(src)] if src != managed_dir.resolve() else [],
        description=description or f"Managed workspace for '{project_name or src.name}' (source: {src}).",
    )
    sk_names = list(profile.get("skills") or [])
    if sk_names:
        hsk.sync_workspace_skills(managed_dir, sk_names)
        if src.is_dir() and src != managed_dir.resolve():
            hsk.sync_workspace_skills(src, sk_names)

    return {
        "ok": True, "managed_dir": str(managed_dir), "source_dir": str(src),
        "profile_path": str(prof_path), "profile": profile, "onboarding": ob,
    }


def build_child_exe_from_profile(
    profile_path: str | Path, *, output_dir: str | Path = "",
    app_root: Path | None = None, skip_smoke_test: bool = False, timeout: float = 240.0,
) -> dict[str, Any]:
    """Invoke Scripts\\build_child_exe.ps1 to compile a stripped Child .exe into the project folder."""
    root = Path(app_root) if app_root else _hp.get_app_root()
    script = root / "Scripts" / "build_child_exe.ps1"
    if not script.is_file():
        return {"ok": False, "error": f"Child builder script not found: {script}"}
    args = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", str(script), "-ProfilePath", str(profile_path), "-WorkspaceRoot", str(root),
    ]
    if output_dir:
        args.extend(["-OutputDir", str(output_dir)])
    if skip_smoke_test:
        args.append("-SkipSmokeTest")
    try:
        with _hp.isolated_child_dll_dir():
            proc = subprocess.run(
                args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, creationflags=_NO_WIN,
            )
        return {"ok": proc.returncode == 0, "returncode": int(proc.returncode), "stdout": (proc.stdout or "")[-4000:], "stderr": (proc.stderr or "")[-2000:]}
    except Exception as ex:
        return {"ok": False, "returncode": -1, "error": str(ex)}
