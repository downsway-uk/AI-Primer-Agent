"""OS-Aware Service Catalog, Custom Templates Persistence & AI Template Generator for AI Primer Agent."""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import hub_paths as hp

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
AI_GENERATE_OPTION = "Other (AI-Generate Template)"
OTHER_SERVICE_OPTION = "Other..."


def normalize_os_family(os_str: str) -> str:
    """Map an OS label (e.g. 'Windows 11', 'Ubuntu Linux', 'macOS') to a canonical OS family."""
    low = (os_str or "").strip().lower()
    if "win" in low:
        return "Windows"
    if any(k in low for k in ("mac", "darwin", "osx", "os x")):
        return "macOS"
    if any(k in low for k in ("linux", "ubuntu", "debian", "centos", "rhel", "fedora", "alpine", "unix")):
        return "Linux"
    return "Cross-Platform"


SERVICE_CATALOG: tuple[dict[str, Any], ...] = (
    {"name": "PowerShell", "port": 0, "description": "Default Windows scripting & automation shell (PS 5.1 / pwsh)", "os_families": ("Windows", "Linux", "macOS"), "project_types": ("PowerShell", "IT Services", "C# / VB.NET", "Excel VBA", "Python")},
    {"name": "Bash Shell", "port": 0, "description": "Default non-Windows scripting & automation shell (Linux / macOS)", "os_families": ("Linux", "macOS"), "project_types": ("IT Services", "Python", "PHP", "C / C++", "WordPress & Websites")},
    {"name": "SSH", "port": 22, "description": "Secure Shell remote administration", "os_families": ("Linux", "macOS", "Windows"), "project_types": ("IT Services", "PowerShell", "WordPress & Websites", "PHP", "Python", "C / C++")},
    {"name": "WinRM", "port": 5985, "description": "Windows Remote Management / PowerShell", "os_families": ("Windows",), "project_types": ("PowerShell", "IT Services", "C# / VB.NET")},
    {"name": "WinRM HTTPS", "port": 5986, "description": "Encrypted Windows Remote Management", "os_families": ("Windows",), "project_types": ("PowerShell", "IT Services", "C# / VB.NET")},
    {"name": "RDP", "port": 3389, "description": "Remote Desktop Protocol", "os_families": ("Windows",), "project_types": ("IT Services", "PowerShell")},
    {"name": "SMB / File Share", "port": 445, "description": "Windows / Samba file sharing", "os_families": ("Windows", "Linux", "macOS"), "project_types": ("IT Services", "PowerShell", "Excel VBA")},
    {"name": "DNS", "port": 53, "description": "Domain Name System resolver/server", "os_families": ("All",), "project_types": ("IT Services", "WordPress & Websites")},
    {"name": "HTTP", "port": 80, "description": "Web server (HTTP)", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services", "C# / VB.NET")},
    {"name": "HTTPS", "port": 443, "description": "TLS-encrypted Web / API server", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services", "C# / VB.NET")},
    {"name": "WordPress", "port": 80, "description": "WordPress CMS & WP-CLI site", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP")},
    {"name": "Apache", "port": 80, "description": "Apache HTTP Server (XAMPP / httpd)", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "IT Services")},
    {"name": "Nginx", "port": 80, "description": "Nginx web server / reverse proxy", "os_families": ("Linux", "macOS", "Windows"), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services")},
    {"name": "IIS", "port": 80, "description": "Windows Internet Information Services", "os_families": ("Windows",), "project_types": ("C# / VB.NET", "PowerShell", "IT Services", "WordPress & Websites")},
    {"name": "MySQL / MariaDB", "port": 3306, "description": "MySQL / MariaDB database", "os_families": ("All",), "project_types": ("WordPress & Websites", "PHP", "Python", "IT Services")},
    {"name": "PostgreSQL", "port": 5432, "description": "PostgreSQL database", "os_families": ("All",), "project_types": ("Python", "PHP", "C# / VB.NET", "IT Services")},
    {"name": "SQL Server", "port": 1433, "description": "Microsoft SQL Server", "os_families": ("Windows", "Linux"), "project_types": ("C# / VB.NET", "PowerShell", "Excel VBA", "IT Services")},
    {"name": "PHP / Xdebug", "port": 9003, "description": "PHP runtime & Xdebug debugger", "os_families": ("All",), "project_types": ("PHP", "WordPress & Websites")},
    {"name": "Python App", "port": 8000, "description": "Python web service / API / script host", "os_families": ("All",), "project_types": ("Python",)},
    {"name": ".NET / ASP.NET", "port": 5000, "description": ".NET / ASP.NET Core service", "os_families": ("All",), "project_types": ("C# / VB.NET",)},
    {"name": "C / C++ Service", "port": 8080, "description": "Compiled native daemon or service", "os_families": ("All",), "project_types": ("C / C++",)},
    {"name": "Excel / Office", "port": 0, "description": "Microsoft Excel workbook automation", "os_families": ("Windows", "macOS"), "project_types": ("Excel VBA",)},
    {"name": "Docker", "port": 2375, "description": "Container runtime / Docker Engine", "os_families": ("Linux", "Windows", "macOS"), "project_types": ("IT Services", "PowerShell", "Python", "PHP", "C# / VB.NET")},
    {"name": "SMTP / Mail", "port": 587, "description": "Outbound mail submission / relay", "os_families": ("All",), "project_types": ("IT Services", "WordPress & Websites")},
)


def list_services_for_context(project_type: str = "", workspace_os: str = "") -> list[dict[str, Any]]:
    """Return catalog services prioritized for the given Project Type and Workspace OS."""
    pt = (project_type or "").strip()
    os_fam = normalize_os_family(workspace_os)
    scored: list[tuple[int, int, str, dict[str, Any]]] = []
    for item in SERVICE_CATALOG:
        osf = item.get("os_families") or ("All",)
        os_match = ("All" in osf) or (os_fam == "Cross-Platform") or (os_fam in osf)
        if not os_match and os_fam != "Cross-Platform":
            continue
        pt_match = (not pt) or (pt in (item.get("project_types") or ()))
        os_specific = 0 if (os_fam in osf) else 1
        scored.append((0 if pt_match else 1, os_specific, item["name"].lower(), dict(item)))
    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    return [x[3] for x in scored]


def service_display_options(project_type: str = "", workspace_os: str = "") -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Return dropdown labels (`Name (:Port)`) + map to service dict, ending with 'Other...'."""
    labels: list[str] = []
    mapping: dict[str, dict[str, Any]] = {}
    for svc in list_services_for_context(project_type, workspace_os):
        p = int(svc.get("port") or 0)
        lbl = f"{svc['name']} (:{p})" if p > 0 else svc["name"]
        labels.append(lbl)
        mapping[lbl] = svc
    labels.append(OTHER_SERVICE_OPTION)
    return labels, mapping


def normalize_service_entries(raw: Any) -> list[dict[str, Any]]:
    """Normalize legacy string services or structured service dicts into [{name, description, port}]."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    by_name = {s["name"].lower(): s for s in SERVICE_CATALOG}
    items = raw if isinstance(raw, list) else ([x.strip() for x in str(raw or "").split(",") if x.strip()] if raw else [])
    for it in items:
        if isinstance(it, dict):
            nm = str(it.get("name") or it.get("service_app") or "").strip()
            desc = str(it.get("description") or "").strip()
            try:
                port = max(0, min(65535, int(it.get("port") or 0)))
            except (TypeError, ValueError):
                port = 0
        else:
            txt = str(it or "").strip()
            if not txt:
                continue
            m = re.match(r"^(.*?)\s*\(:?(\d+)\)\s*(?:[-—]\s*(.*))?$", txt)
            if m:
                nm = m.group(1).strip()
                port = max(0, min(65535, int(m.group(2))))
                desc = (m.group(3) or "").strip()
            else:
                nm = txt
                cat = by_name.get(nm.lower())
                port = int(cat["port"]) if cat else 0
                desc = str(cat["description"]) if cat else ""
        if not nm:
            continue
        key = (nm.lower(), port)
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": nm, "description": desc, "port": port})
    return out


def format_service_entry(svc: dict[str, Any] | str) -> str:
    """Format a normalized service entry cleanly for UI chips/lists and briefs."""
    if isinstance(svc, str):
        return svc.strip()
    nm = str(svc.get("name") or "").strip()
    p = int(svc.get("port") or 0)
    desc = str(svc.get("description") or "").strip()
    base = f"{nm} (:{p})" if p > 0 else nm
    return f"{base} - {desc}" if desc and desc.lower() != nm.lower() else base


def custom_templates_path(app_root: Path | None = None) -> Path:
    root = Path(app_root) if app_root else hp.get_app_root()
    return root / "Data" / "custom_templates.json"


def load_custom_templates(app_root: Path | None = None) -> list[dict[str, Any]]:
    p = custom_templates_path(app_root)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        rows = raw.get("templates") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        return [r for r in rows if isinstance(r, dict) and r.get("id") and r.get("title") and isinstance(r.get("fields"), list)]
    except Exception:
        return []


def save_custom_template(tpl: dict[str, Any], app_root: Path | None = None) -> dict[str, Any]:
    """Persist a reusable AI-generated template in Data\\custom_templates.json (zero DB)."""
    p = custom_templates_path(app_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = sanitize_template_dict(tpl)
    rows = [r for r in load_custom_templates(app_root) if r.get("id") != clean["id"]]
    rows.append(clean)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"schema_version": "1.0", "templates": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    return clean


def _slugify(text: str, prefix: str = "custom") -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_")[:40]
    return f"{prefix}_{slug}" if slug else f"{prefix}_{int(_dt.datetime.now().timestamp())}"


def sanitize_template_dict(
    raw: dict[str, Any],
    *,
    entity_type: str = "task",
    project_type: str = "IT Services",
    workspace_os: str = "Cross-Platform",
) -> dict[str, Any]:
    """Validate & sanitize an AI-generated or custom template into the canonical Playbook schema."""
    et = (str(raw.get("entity_type") or "").strip().lower() or entity_type or "task")
    if et not in ("project", "task"):
        et = "task"
    pt = str(raw.get("project_type") or "").strip() or project_type or "IT Services"
    os_fam = normalize_os_family(str(raw.get("os_family") or workspace_os or "Cross-Platform"))
    title = str(raw.get("title") or "").strip()[:80] or f"{pt}: Custom {et.title()}"
    sub_cat = str(raw.get("sub_category") or "Custom").strip()[:48] or "Custom"
    safety = str(raw.get("safety_mode") or "guarded_write").strip().lower()
    if safety not in ("readonly", "guarded_write", "mocked_stub"):
        safety = "guarded_write"
    summary = str(raw.get("summary") or f"Structured {et} template for {pt} on {os_fam}.").strip()[:220]
    tid = str(raw.get("id") or "").strip() or _slugify(f"{pt}_{sub_cat}_{title}", prefix=f"ai_{et}")

    clean_fields: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for idx, f in enumerate((raw.get("fields") or [])[:5]):
        if not isinstance(f, dict):
            continue
        cap = str(f.get("caption") or f.get("label") or "").strip()[:64]
        if not cap:
            continue
        key = re.sub(r"[^a-z0-9_]+", "_", str(f.get("key") or cap).strip().lower()).strip("_") or f"field_{idx + 1}"
        if key in seen_keys:
            key = f"{key}_{idx + 1}"
        seen_keys.add(key)
        kind = str(f.get("kind") or "entry").strip().lower()
        if kind not in ("entry", "combo", "text"):
            kind = "entry"
        opts = [str(o).strip()[:60] for o in (f.get("options") or []) if str(o).strip()][:8]
        if kind == "combo" and not opts:
            kind = "entry"
        default = str(f.get("default") or "").strip()[:140]
        if kind == "combo" and opts and default not in opts:
            default = opts[0]
        ph = str(f.get("placeholder") or "").strip()[:160]
        clean_fields.append({
            "key": key, "caption": cap, "kind": kind, "placeholder": ph,
            "options": opts, "required": bool(f.get("required", idx == 0)),
            "default": default, "help": str(f.get("help") or ph).strip()[:160],
        })

    if not clean_fields:
        return build_fallback_ai_template(
            entity_type=et, project_type=pt, workspace_os=os_fam, user_description=title,
        )

    plats = tuple(raw.get("platforms") or (pt,))
    os_fams = tuple(raw.get("os_families") or (("All",) if os_fam == "Cross-Platform" else (os_fam,)))
    ents = tuple(raw.get("entities") or (et,))
    return {
        "id": tid, "title": title, "platforms": plats, "os_families": os_fams,
        "entities": ents, "sub_category": sub_cat, "activity": sub_cat,
        "safety_mode": safety, "summary": summary, "fields": clean_fields,
        "is_ai_generated": True,
    }



def build_fallback_ai_template(
    *,
    entity_type: str,
    project_type: str,
    workspace_os: str,
    user_description: str,
    services: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic structured template fallback when the LLM is offline or returns invalid JSON."""
    et = "project" if (entity_type or "").strip().lower() == "project" else "task"
    os_fam = normalize_os_family(workspace_os)
    desc = (user_description or "").strip()
    short_desc = (desc[:48].rstrip(" .,;:") + ("..." if len(desc) > 48 else "")) if desc else f"Custom {project_type} {et.title()}"
    svc_hint = ", ".join(s.get("name", "") for s in normalize_service_entries(services or [])[:3]) or "host services"
    if et == "project":
        fields = [
            {"key": "objective", "caption": "Project Objective", "kind": "text", "required": True, "default": desc, "options": [], "placeholder": f"Core goal for this {project_type} project on {os_fam}", "help": ""},
            {"key": "scope", "caption": "Target Scope & Components", "kind": "entry", "required": True, "default": "", "options": [], "placeholder": f"Key folders, {svc_hint}, and systems on {os_fam}", "help": ""},
            {"key": "constraints", "caption": "OS / Safety Constraints", "kind": "entry", "required": False, "default": f"Target OS: {os_fam}; verify before destructive actions", "options": [], "placeholder": "Guardrails, compatibility, or rollback rules", "help": ""},
            {"key": "acceptance", "caption": "Definition of Done", "kind": "entry", "required": False, "default": "", "options": [], "placeholder": "How success will be verified", "help": ""},
        ]
    else:
        fields = [
            {"key": "objective", "caption": "Task Goal & Scope", "kind": "text", "required": True, "default": desc, "options": [], "placeholder": f"Exact outcome needed on {os_fam} ({svc_hint})", "help": ""},
            {"key": "environment", "caption": "Affected Component / Target", "kind": "entry", "required": False, "default": "", "options": [], "placeholder": f"Service, config, module, or feature on {os_fam}", "help": ""},
            {"key": "constraints", "caption": "Safety & Rollback Guardrails", "kind": "entry", "required": False, "default": f"Verify state on {os_fam} before/after; propose rollback first", "options": [], "placeholder": "Constraints or read-only checks", "help": ""},
            {"key": "acceptance", "caption": "Acceptance / Verification Criteria", "kind": "entry", "required": True, "default": "", "options": [], "placeholder": "Concrete proof that this task succeeded", "help": ""},
        ]
    return {
        "id": _slugify(f"{project_type}_{os_fam}_{short_desc}", prefix=f"ai_{et}"),
        "title": f"{project_type} ({os_fam}): {short_desc}",
        "platforms": (project_type or "IT Services",),
        "os_families": (os_fam,) if os_fam != "Cross-Platform" else ("All",),
        "entities": (et,), "sub_category": "AI Custom", "activity": "AI Custom",
        "safety_mode": "guarded_write",
        "summary": f"Structured {et} template tailored for {project_type} on {os_fam}.",
        "fields": fields, "is_ai_generated": True,
    }


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    txt = (raw_text or "").strip()
    if not txt:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.S | re.I)
    if m:
        txt = m.group(1).strip()
    else:
        i0, i1 = txt.find("{"), txt.rfind("}")
        if i0 >= 0 and i1 > i0:
            txt = txt[i0:i1 + 1]
    try:
        doc = json.loads(txt)
        return doc if isinstance(doc, dict) else None
    except Exception:
        return None



def _llm_complete_text(llm_cfg: dict[str, Any], api_key: str, sys_msg: str, user_msg: str, timeout: float = 20.0) -> tuple[bool, str]:
    prov = (llm_cfg.get("provider") or "openai").strip().lower()
    mdl = (llm_cfg.get("model") or "").strip()
    base = (llm_cfg.get("base_url") or "").strip().rstrip("/")
    if not mdl:
        return False, "No LLM model configured."
    if prov == "gemini":
        if not api_key:
            return False, "Gemini API key missing."
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(mdl)}:generateContent?key={urllib.parse.quote(api_key)}"
        body = {
            "systemInstruction": {"parts": [{"text": sys_msg}]},
            "contents": [{"role": "user", "parts": [{"text": user_msg}]}],
            "generationConfig": {"maxOutputTokens": 900, "temperature": 0.2},
        }
        payload = json.dumps(body).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as ex:
            if sys.platform == "win32":
                cexe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
                if cexe.is_file():
                    r = subprocess.run(
                        [str(cexe), "-sSL", "--fail", "--ssl-no-revoke", "--max-time", str(int(max(5, timeout))),
                         "-H", "Content-Type: application/json", "-d", payload.decode("utf-8"), url],
                        capture_output=True, timeout=int(timeout) + 4, creationflags=_NO_WIN,
                    )
                    if r.returncode == 0:
                        doc = json.loads((r.stdout or b"{}").decode("utf-8", errors="replace"))
                    else:
                        return False, str(ex)
                else:
                    return False, str(ex)
            else:
                return False, str(ex)
        parts = (((doc.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
        txt = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
        return (True, txt) if txt else (False, "Empty Gemini response.")

    if not base:
        return False, "LLM Base URL missing."
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    body = {
        "model": mdl,
        "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
        "max_tokens": 900, "temperature": 0.2,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        msg = ((doc.get("choices") or [{}])[0].get("message") or {})
        txt = str(msg.get("content") or msg.get("reasoning_content") or "").strip()
        return (True, txt) if txt else (False, "Empty LLM response.")
    except Exception as ex:
        return False, str(ex)


def generate_ai_template(
    *,
    llm_cfg: dict[str, Any],
    api_key: str = "",
    entity_type: str = "task",
    project_type: str = "IT Services",
    workspace_os: str = "Windows",
    services: list[Any] | None = None,
    user_description: str = "",
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Ask the verified LLM to design a concise 3-5 field structured template; fall back safely on error."""
    et = "project" if (entity_type or "").strip().lower() == "project" else "task"
    os_fam = normalize_os_family(workspace_os)
    svcs = normalize_service_entries(services or [])
    svc_txt = ", ".join(format_service_entry(s) for s in svcs) or "None specified"
    desc = (user_description or "").strip()
    if not desc:
        tpl = build_fallback_ai_template(
            entity_type=et, project_type=project_type, workspace_os=os_fam, user_description="", services=svcs,
        )
        return {"ok": True, "used_ai": False, "template": tpl, "message": "Enter a brief description for AI tailoring; loaded general structured template."}

    sys_msg = (
        "You design concise, structured intake form templates so an AI coding/SysAdmin agent (Cline) "
        "receives exact context. Respond with STRICT JSON ONLY (no prose, no markdown outside JSON). "
        'Schema: {"title": "short title", "sub_category": "short category", "safety_mode": "readonly|guarded_write", '
        '"summary": "one line", "fields": [{"key": "snake_case", "caption": "Label", "kind": "entry|combo|text", '
        '"placeholder": "helpful example", "options": ["opt1","opt2"], "required": true, "default": ""}]}. '
        "Return 3 to 5 practical fields tailored to the OS, Project Type, and Services."
    )
    user_msg = (
        f"Entity: {et}\nProject Type: {project_type}\nWorkspace OS: {workspace_os} ({os_fam})\n"
        f"Workspace Services: {svc_txt}\nUser Description: {desc}\n"
        "Return ONLY the JSON object."
    )
    ok, raw = _llm_complete_text(llm_cfg, api_key, sys_msg, user_msg, timeout=timeout)
    if ok:
        parsed = _extract_json_object(raw)
        if parsed and isinstance(parsed.get("fields"), list) and parsed["fields"]:
            tpl = sanitize_template_dict(parsed, entity_type=et, project_type=project_type, workspace_os=os_fam)
            return {"ok": True, "used_ai": True, "template": tpl, "message": f"AI generated template: {tpl['title']}"}
    tpl = build_fallback_ai_template(
        entity_type=et, project_type=project_type, workspace_os=os_fam, user_description=desc, services=svcs,
    )
    reason = raw[:80] if not ok else "LLM returned non-JSON"
    return {"ok": True, "used_ai": False, "template": tpl, "message": f"Loaded structured fallback template ({reason})."}


def compile_structured_brief(
    *,
    entity_type: str,
    title: str,
    project_type: str,
    workspace: dict[str, Any],
    template: dict[str, Any] | None,
    values: dict[str, str],
    folders: list[str] | None = None,
    active_skills: list[str] | None = None,
) -> dict[str, Any]:
    """LLM-optimal Markdown + JSON brief compiler for Projects & Tasks."""
    et_lbl = "Project" if (entity_type or "").lower() == "project" else "Task"
    tpl = template or {}
    tpl_title = str(tpl.get("title") or "General")
    sub_cat = str(tpl.get("sub_category") or tpl.get("activity") or "General")
    safety = str(values.get("safety_mode") or tpl.get("safety_mode") or "guarded_write")
    ws_name = str(workspace.get("name") or "localhost")
    ws_host = str(workspace.get("host") or "127.0.0.1")
    ws_os = str(workspace.get("os_type") or "")
    svcs = normalize_service_entries(workspace.get("services") or [])
    flds = [str(f).strip() for f in (folders or []) if str(f).strip()]

    lines: list[str] = [
        f"# {et_lbl}: {title.strip() or tpl_title}",
        "",
        f"- **Project Type:** {project_type}",
        f"- **Sub-Category / Template:** {sub_cat} — {tpl_title}",
        f"- **Workspace:** {ws_name} (`{ws_host}`, OS: {ws_os or 'Unknown'})",
        f"- **Safety Mode:** `{safety}`",
    ]
    if svcs:
        lines.append("- **Services:** " + ", ".join(format_service_entry(s) for s in svcs))
    if active_skills:
        lines.append("- **Active Skills:** " + ", ".join(f"`/{s}`" for s in active_skills))
    if flds:
        lines.append("\n## Folders")
        for idx, f in enumerate(flds, 1):
            lines.append(f"{idx}. `{f}`")

    lines.append("\n## Structured Requirements")
    fields = list(tpl.get("fields") or [])
    rendered_keys: set[str] = set()
    for f in fields:
        k = str(f.get("key") or "")
        val = str(values.get(k) or "").strip()
        if not val:
            continue
        rendered_keys.add(k)
        cap = str(f.get("caption") or k.replace("_", " ").title())
        lines.append(f"- **{cap}:** {val}" if "\n" not in val else f"- **{cap}:**\n  " + val.replace("\n", "\n  "))
    for k, v in values.items():
        if k not in rendered_keys and str(v or "").strip():
            lines.append(f"- **{k.replace('_', ' ').title()}:** {str(v).strip()}")

    lines.append(
        "\n## Execution Instructions for Cline\n"
        "Respect the Workspace OS, Services, Folders, Safety Mode, and Active Skills above. "
        "Verify with concrete evidence before declaring completion."
    )
    return {
        "title": title.strip() or tpl_title,
        "entity_type": entity_type,
        "project_type": project_type,
        "sub_category": sub_cat,
        "template_id": str(tpl.get("id") or ""),
        "template_title": tpl_title,
        "workspace_os": ws_os,
        "services": svcs,
        "folders": flds,
        "values": dict(values),
        "brief_markdown": "\n".join(lines).strip() + "\n",
    }


