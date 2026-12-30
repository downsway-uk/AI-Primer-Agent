"""Open-Standard Agent Skills Catalog, Platform + Service Resolver & Workspace Sync."""

from __future__ import annotations

import platform as _plat
import re
import shutil
from pathlib import Path
from typing import Any

import hub_paths as _hp

_HUB_MANAGED_MARKER = ".hub_managed_skill"

# Universal Cross-OS IT, App Ownership & GitHub operations baseline included by default in EVERY Project Type
BASE_DEFAULT_SKILLS: tuple[str, ...] = (
    "app-owner-onboarding",
    "cross-os-target-admin",
    "github-repo-ops",
    "sysadmin-it-discovery",
    "sysadmin-incident-diagnosis",
    "debugging-wizard",
    "self-repair-ops",
    "verification-before-completion",
)

PLATFORM_MCPS: dict[str, tuple[str, ...]] = {
    "IT Services": ("mcp-debugger", "remote-ops"),
    "Software Application": ("mcp-debugger",),
    "WordPress & Websites": ("xdebug", "mcp-debugger", "chrome-devtools"),
    "Python": ("mcp-debugger",),
    "PowerShell": ("mcp-debugger",),
    "PHP": ("xdebug", "mcp-debugger"),
    "C / C++": ("mcp-debugger",),
    "Excel VBA": ("mcp-debugger",),
    "C# / VB.NET": ("mcp-debugger",),
}

PLATFORM_SKILLS: dict[str, tuple[str, ...]] = {
    "IT Services": (
        "sysadmin-it-discovery",
        "sysadmin-incident-diagnosis",
        "devops-engineer",
        "sre-engineer",
        "monitoring-expert",
        "security-reviewer",
        "debugging-wizard",
        "verification-before-completion",
    ),
    "Software Application": (
        "app-owner-onboarding",
        "github-repo-ops",
        "debugging-wizard",
        "mcp-live-debugging",
        "security-reviewer",
        "verification-before-completion",
    ),
    "WordPress & Websites": (
        "wp-project-triage",
        "wp-plugin-development",
        "wp-wpcli-and-ops",
        "wp-performance",
        "php-pro",
        "web-design-guidelines",
        "sql-pro",
        "mcp-live-debugging",
        "verification-before-completion",
    ),
    "Python": (
        "python-pro",
        "debugging-wizard",
        "mcp-live-debugging",
        "sql-pro",
        "security-reviewer",
        "verification-before-completion",
    ),
    "PowerShell": (
        "powershell-scripting",
        "sysadmin-it-discovery",
        "debugging-wizard",
        "security-reviewer",
        "verification-before-completion",
    ),
    "PHP": (
        "php-pro",
        "sql-pro",
        "security-reviewer",
        "debugging-wizard",
        "mcp-live-debugging",
        "verification-before-completion",
    ),
    "C / C++": (
        "cpp-pro",
        "debugging-wizard",
        "mcp-live-debugging",
        "security-reviewer",
        "verification-before-completion",
    ),
    "Excel VBA": (
        "excel-vba-ops",
        "xlsx",
        "debugging-wizard",
        "verification-before-completion",
    ),
    "C# / VB.NET": (
        "csharp-expert",
        "msbuild",
        "sql-pro",
        "debugging-wizard",
        "mcp-live-debugging",
        "verification-before-completion",
    ),
}

SERVICE_SKILL_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    (("wordpress", "wp", "wp-cli"), ("wp-project-triage", "wp-plugin-development", "wp-wpcli-and-ops", "wp-performance", "php-pro"), "WordPress service"),
    (("http", "https", "apache", "nginx", "iis", "web", "rest api", "url"), ("web-design-guidelines", "security-reviewer", "sysadmin-incident-diagnosis"), "HTTP/HTTPS web service"),
    (("php", "xdebug", "9003"), ("php-pro", "mcp-live-debugging"), "PHP / Xdebug service"),
    (("mysql", "mariadb", "postgres", "postgresql", "sqlite", "sql server", "database", "3306", "5432", "1433"), ("sql-pro",), "Database service"),
    (("ssh", "ssh-dpapi", "ssh-key", "winrm", "local", "22", "5985", "5986"), ("sysadmin-it-discovery", "sysadmin-incident-diagnosis"), "Host management transport"),
    (("powershell", "pwsh", "ps1", "winrm", "rdp", "3389", "pester"), ("powershell-scripting",), "Windows / PowerShell tool"),
    (("bash", "zsh", "shell", "linux", "macos", "systemd", "cron"), ("bash-scripting",), "Non-Windows / Bash tool"),
    (("docker", "kubernetes", "k8s", "ci", "cd", "deploy", "terraform"), ("devops-engineer", "sre-engineer", "monitoring-expert"), "Deployment / container service"),
    (("proxmox", "pve", "pvesh", "qm", "pct", "virtualization", "kvm", "lxc"), ("bash-scripting", "devops-engineer", "monitoring-expert", "sysadmin-it-discovery", "sysadmin-incident-diagnosis"), "Proxmox VE / virtualization"),
    (("active directory", "entra", "azure ad", "gpo", "windows server", "domain controller"), ("powershell-scripting", "cross-os-target-admin", "security-reviewer"), "Windows AD / Entra"),
    (("router", "switch", "firewall", "snmp", "vlan", "printer", "network device", "security appliance"), ("sysadmin-it-discovery", "sysadmin-incident-diagnosis", "security-reviewer"), "Network & Device"),
    (("vulnerability", "infosec", "siem", "intrusion", "unauthorised", "unauthorized", "hardening", "cve"), ("security-reviewer", "monitoring-expert", "sysadmin-incident-diagnosis"), "Information Security"),
    (("novamira",), ("novamira", "novamira-core"), "Novamira WordPress CLI"),
    (("python", "django", "fastapi", "flask"), ("python-pro", "mcp-live-debugging"), "Python service"),
    ((".net", "asp.net", "dotnet", "csharp", "msbuild"), ("csharp-expert", "msbuild", "mcp-live-debugging"), ".NET service"),
    (("c++", "cpp", "cmake", "lldb", "gdb"), ("cpp-pro", "mcp-live-debugging"), "C / C++ service"),
    (("excel", "vba", "office", "xlsx"), ("excel-vba-ops", "xlsx"), "Excel / VBA target"),
    (("git", "github", "repo", "repository", "release", "pr"), ("github-repo-ops", "security-reviewer"), "GitHub repository workflow"),
    (("open interpreter", "open-interpreter", "interpreter", "openinterpreter"), ("open-interpreter-ops",), "Open Interpreter instance"),
)

ACTIVITY_SKILL_RULES: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    (("onboard", "ownership", "living doc", "clinerules", "clineignore", "project files", "audit docs", "refresh docs", "drift"), ("app-owner-onboarding", "verification-before-completion"), "Application onboarding & living-docs ownership"),
    (("open interpreter", "open-interpreter", "interpreter exec"), ("open-interpreter-ops",), "Open Interpreter delegation"),
    (("discover", "inventory", "audit", "baseline"), ("sysadmin-it-discovery",), "Discovery activity"),
    (("diagnos", "troubleshoot", "incident", "triage", "outage", "crash"), ("sysadmin-incident-diagnosis", "debugging-wizard", "monitoring-expert"), "Diagnosis / Troubleshooting"),
    (("deploy", "release", "rollout", "pipeline", "docker", "ci/cd"), ("devops-engineer", "sre-engineer", "verification-before-completion"), "Deployment activity"),
    (("git", "github", "commit", "push", "pull request", "branch"), ("github-repo-ops", "security-reviewer"), "GitHub repository activity"),
    (("debug", "breakpoint", "xdebug", "trace"), ("debugging-wizard", "mcp-live-debugging"), "Live debugging activity"),
    (("security", "harden", "vulnerability", "owasp", "ssl", "tls"), ("security-reviewer",), "Security activity"),
    (("perf", "slow", "profile", "optimize", "benchmark"), ("monitoring-expert", "wp-performance"), "Performance activity"),
    (("test", "verify", "regression", "qa"), ("verification-before-completion",), "Testing & verification"),
)


def get_master_skills_dir() -> Path:
    """Return the master portable Skills catalog (<APP_ROOT>\\Skills or fallback ~/.agents/skills)."""
    app_skills = _hp.get_app_root() / "Skills"
    if app_skills.is_dir():
        return app_skills
    bundle_skills = _hp.get_bundle_root() / "Skills"
    if bundle_skills.is_dir():
        return bundle_skills
    return Path.home() / ".agents" / "skills"


def _parse_skill_frontmatter(skill_md: Path) -> dict[str, str]:
    try:
        raw = skill_md.read_text(encoding="utf-8", errors="ignore").lstrip("\ufeff")
    except OSError:
        return {}
    m = re.match(r"^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)", raw)
    if not m:
        return {}
    out: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = v.strip().strip('"').strip("'")
            if k in ("name", "description", "license", "compatibility"):
                out[k] = v
    return out


def list_installed_skills(skills_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Return {skill_name: {name, description, license, path, dir}} from the master/global catalog."""
    roots = [Path(skills_dir)] if skills_dir is not None else [
        get_master_skills_dir(), Path.home() / ".agents" / "skills", Path.home() / ".cline" / "skills",
    ]
    catalog: dict[str, dict[str, Any]] = {}
    for root in roots:
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for ent in entries:
            if not ent.is_dir():
                continue
            md = ent / "SKILL.md"
            if not md.is_file():
                continue
            fm = _parse_skill_frontmatter(md)
            name = (fm.get("name") or ent.name).strip()
            if not name or name in catalog:
                continue
            catalog[name] = {
                "name": name,
                "description": fm.get("description", ""),
                "license": fm.get("license", ""),
                "path": str(md),
                "dir": str(ent),
            }
    return catalog


def _classify_target_os_families(
    services: list[dict[str, Any]] | None = None,
    *,
    host_os: str = "",
) -> tuple[bool, bool]:
    """Return (has_windows, has_non_windows) from targets/services and host OS."""
    has_win = False
    has_non_win = False
    for svc in (services or []):
        os_str = str(svc.get("os_type") or svc.get("os") or "").strip().lower()
        proto = str(svc.get("protocol") or "").strip().lower()
        if "win" in os_str or proto in ("winrm", "winrm-https", "rdp"):
            has_win = True
        elif any(k in os_str for k in ("linux", "mac", "darwin", "osx", "os x", "ubuntu", "debian", "rhel", "centos", "fedora", "alpine", "unix", "bsd", "posix")):
            has_non_win = True
    if not has_win and not has_non_win:
        eff_host = (host_os or _plat.system() or "").strip().lower()
        if "win" in eff_host:
            has_win = True
        else:
            has_non_win = True
    return has_win, has_non_win


def resolve_skills_for_context(
    platform: str = "",
    services: list[dict[str, Any]] | None = None,
    *,
    activity: str = "",
    extra_platforms: list[str] | tuple[str, ...] | None = None,
    skills_dir: Path | None = None,
    host_os: str = "",
) -> list[dict[str, Any]]:
    """Resolve ordered, deduplicated skills for Base Cross-OS Ops + OS Default Scripting + Platform(s) + Services + Activity."""
    catalog = list_installed_skills(skills_dir)
    selected: dict[str, list[str]] = {}

    def _add(skill_name: str, reason: str) -> None:
        if catalog and skill_name not in catalog:
            return
        reasons = selected.setdefault(skill_name, [])
        if reason and reason not in reasons:
            reasons.append(reason)

    # 1. Universal default Cross-OS IT target administration skills (Windows/macOS/Linux/localhost)
    for sk in BASE_DEFAULT_SKILLS:
        _add(sk, "Default Cross-OS Ops")

    # 1b. OS-aware default scripting skill/tool: PowerShell on Windows, Bash scripting on non-Windows
    has_win, has_non_win = _classify_target_os_families(services, host_os=host_os)
    if has_win:
        _add("powershell-scripting", "Default Windows Scripting Skill")
    if has_non_win:
        _add("bash-scripting", "Default Non-Windows Bash Scripting Skill")

    # 2. Primary + Additional Project Types
    all_platforms: list[str] = []
    pf = (platform or "").strip()
    if pf and pf.lower() not in ("all platforms", "all project types"):
        all_platforms.append(pf)
    for ep in (extra_platforms or ()):
        s = str(ep or "").strip()
        if s and s not in all_platforms and s.lower() not in ("all platforms", "all project types"):
            all_platforms.append(s)

    for p_item in all_platforms:
        if p_item in PLATFORM_SKILLS:
            for sk in PLATFORM_SKILLS[p_item]:
                _add(sk, f"Project Type: {p_item}")

    for svc in (services or []):
        blob = " ".join(
            str(svc.get(k) or "")
            for k in ("target_type", "protocol", "service_app", "name", "short_name", "uri_or_path", "port")
        ).lower()
        if not blob.strip():
            continue
        for kws, sks, reason in SERVICE_SKILL_RULES:
            if any(kw in blob for kw in kws):
                for sk in sks:
                    _add(sk, reason)

    act_low = (activity or "").strip().lower()
    if act_low:
        pf_blob = " ".join(all_platforms).lower()
        for kws, sks, reason in ACTIVITY_SKILL_RULES:
            if any(kw in act_low for kw in kws):
                for sk in sks:
                    if sk == "wp-performance" and "wordpress" not in pf_blob and not any(
                        "wordpress" in str(s.get("service_app") or "").lower() for s in (services or [])
                    ):
                        continue
                    _add(sk, reason)

    result: list[dict[str, Any]] = []
    for name, reasons in selected.items():
        meta = dict(catalog.get(name) or {"name": name, "description": "", "path": "", "dir": ""})
        meta["reasons"] = reasons
        result.append(meta)
    return result


def resolve_mcps_for_platforms(platforms: list[str] | tuple[str, ...]) -> list[str]:
    """Return ordered, deduplicated portable MCP server IDs needed for the given Project Types."""
    out: list[str] = ["mcp-debugger"]
    for pf in (platforms or ()):
        for mid in PLATFORM_MCPS.get(str(pf or "").strip(), ()):
            if mid not in out:
                out.append(mid)
    return out


def supplement_project_connectors(
    project_dir: str | Path,
    platforms: list[str] | tuple[str, ...],
    services: list[dict[str, Any]] | None = None,
    *,
    activity: str = "",
    portable_root: Path | None = None,
    data_dir: Path | None = None,
    enable_mcps: bool = True,
    skills_dir: Path | None = None,
) -> dict[str, Any]:
    """Automatically provision & supplement Cline Skills, portable MCP Tools, and .clinerules for Project Types."""
    import json
    import hub_projects as hproj

    clean_plats: list[str] = []
    for p in (platforms or ()):
        s = str(p or "").strip()
        if s and s not in clean_plats:
            clean_plats.append(s)
    if not clean_plats:
        clean_plats = ["IT Services"]
    primary = clean_plats[0]
    extras = clean_plats[1:]

    skills = resolve_skills_for_context(
        primary, services, activity=activity, extra_platforms=extras, skills_dir=skills_dir,
    )
    skill_names = [s["name"] for s in skills if s.get("name")]
    # Preserve any project-provisioned skills declared in <project_dir>/app_profile.json (e.g. Workflow C)
    if project_dir and Path(project_dir).is_dir():
        prof_p = Path(project_dir) / "app_profile.json"
        if prof_p.is_file():
            try:
                pdoc = json.loads(prof_p.read_text(encoding="utf-8-sig"))
                for psk in (pdoc.get("skills") or []):
                    s_nm = str(psk or "").strip()
                    if s_nm and s_nm not in skill_names:
                        skill_names.append(s_nm)
            except Exception:
                pass
    ws_sync = {"ok": False, "synced": [], "removed": [], "target_dir": ""}
    if project_dir and Path(project_dir).is_dir():
        ws_sync = sync_workspace_skills(project_dir, skill_names, master_dir=skills_dir)
        try:
            hproj.ensure_clinerules_cross_os_and_types(project_dir, primary, extra_platforms=extras)
        except Exception:
            pass

    needed_mcps = resolve_mcps_for_platforms(clean_plats)
    enabled_mcps: list[str] = []
    if enable_mcps:
        try:
            root = Path(portable_root) if portable_root else _hp.get_app_root()
            base = Path(data_dir) if data_dir is not None else _hp.get_portable_cline_data_dir(root)
            import hub_debug_tools as dbg_tools
            mcp_path = dbg_tools.register_portable_debug_mcps(root, data_dir=base)
            if mcp_path.is_file():
                doc = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
                servers = doc.get("mcpServers") or {}
                changed = False
                for mid in needed_mcps:
                    if mid in servers and isinstance(servers[mid], dict):
                        if servers[mid].get("disabled", False):
                            servers[mid]["disabled"] = False
                            changed = True
                        enabled_mcps.append(mid)
                if changed:
                    mcp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        except Exception:
            pass

    return {
        "platforms": clean_plats,
        "skills": skill_names,
        "synced_skills": ws_sync.get("synced") or [],
        "mcps": needed_mcps,
        "enabled_mcps": enabled_mcps,
    }


def sync_workspace_skills(
    workspace_dir: str | Path,
    skill_names: list[str],
    *,
    master_dir: Path | None = None,
) -> dict[str, Any]:
    """Non-destructively sync selected skills into <workspace>\\.cline\\skills\\."""
    ws = Path(workspace_dir)
    if not ws.is_dir():
        return {"ok": False, "synced": [], "removed": [], "target_dir": ""}
    src_root = master_dir or get_master_skills_dir()
    dst_root = ws / ".cline" / "skills"
    dst_root.mkdir(parents=True, exist_ok=True)
    wanted = {s.strip() for s in skill_names if s and s.strip()}

    removed: list[str] = []
    for ent in list(dst_root.iterdir()):
        if not ent.is_dir():
            continue
        if (ent / _HUB_MANAGED_MARKER).is_file() and ent.name not in wanted:
            shutil.rmtree(ent, ignore_errors=True)
            removed.append(ent.name)

    synced: list[str] = []
    for name in sorted(wanted):
        src = src_root / name
        if not (src / "SKILL.md").is_file():
            alt = Path.home() / ".agents" / "skills" / name
            if (alt / "SKILL.md").is_file():
                src = alt
            else:
                continue
        dst = dst_root / name
        if dst.exists() and not (dst / _HUB_MANAGED_MARKER).is_file():
            synced.append(name)
            continue
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)
        (dst / _HUB_MANAGED_MARKER).write_text("managed-by-ai-agent-assistant\n", encoding="utf-8")
        synced.append(name)

    return {"ok": True, "synced": synced, "removed": removed, "target_dir": str(dst_root)}


def build_skills_directive(skills: list[dict[str, Any]]) -> str:
    """Build a compact active-skills directive for Cline & Direct Chat context."""
    names = [str(s.get("name") or "") for s in (skills or []) if s.get("name")]
    if not names:
        return ""
    slash_list = ", ".join(f"/{n}" for n in names)
    return (
        f"Active Agent Skills ({len(names)} loaded for this Platform/Services): {slash_list}\n"
        "Apply the relevant active skill procedures above before taking action."
    )
