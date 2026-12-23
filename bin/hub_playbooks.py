"""Data-Driven Playbooks, OS-Aware Templates & LLM-Optimal Prompt/Brief Compiler."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import hub_paths as _hp
import hub_skills as hsk
from hub_template_engine import (  # noqa: F401
    AI_GENERATE_OPTION,
    CONNECTION_CATALOG,
    OTHER_SERVICE_OPTION,
    SERVICE_CATALOG,
    build_fallback_ai_template,
    compile_structured_brief,
    connection_display_options,
    default_connections_for_workspace,
    format_connection_entry,
    format_service_entry,
    generate_ai_template,
    is_remote_workspace_host,
    list_connections_for_workspace,
    list_services_for_context,
    load_custom_templates,
    normalize_connection_entries,
    normalize_os_family,
    normalize_service_entries,
    sanitize_template_dict,
    save_custom_template,
    service_display_options,
    supports_open_interpreter,
)

ENTITY_TYPES = ("project", "task", "task_action", "test_case", "test_action")
ENTITY_LABELS = {
    "project": "Project",
    "task": "Task",
    "task_action": "Task Action",
    "test_case": "Test Case",
    "test_action": "Test Action",
}


def _f(
    key: str,
    caption: str,
    kind: str = "entry",
    *,
    placeholder: str = "",
    options: tuple[str, ...] = (),
    required: bool = False,
    default: str = "",
    help_text: str = "",
) -> dict[str, Any]:
    return {
        "key": key,
        "caption": caption,
        "kind": kind,
        "placeholder": placeholder,
        "options": list(options),
        "required": required,
        "default": default,
        "help": help_text or placeholder,
    }


PLAYBOOKS: dict[str, dict[str, Any]] = {
    "sysadmin_discovery": {
        "id": "sysadmin_discovery",
        "title": "SysAdmin: IT Discovery & Host Baseline",
        "platforms": ("IT Services",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "IT Discovery",
        "safety_mode": "readonly",
        "summary": "Read-only OS, hardware, network, listening port, service, and firewall baseline across targets.",
        "fields": [
            _f("objective", "Discovery Goal", "entry", required=True,
               placeholder="e.g. Baseline CPU/RAM/disk, open ports, and running services on @srv-web01"),
            _f("scope", "Discovery Scope", "combo", required=True, default="Full Host Baseline",
               options=("Full Host Baseline", "Network & Open Ports", "Services & Daemons", "Installed Software & Versions", "Firewall & Security Posture", "Web / DB Stack Discovery")),
            _f("constraints", "Guardrails & Output Limit", "entry",
               default="Read-only only; zero target modifications; truncate command output at source (<=50 lines)",
               placeholder="e.g. Read-only only; do not modify ~/.ssh/authorized_keys or firewall"),
            _f("acceptance", "Expected Output / Deliverable", "text",
               placeholder="e.g. Markdown inventory table of OS, IPs, open ports, active services, and anomalies"),
        ],
    },
    "sysadmin_diagnosis": {
        "id": "sysadmin_diagnosis",
        "title": "SysAdmin: Incident Diagnosis & Troubleshooting",
        "platforms": ("IT Services",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Incident Diagnosis & Troubleshooting",
        "safety_mode": "readonly",
        "summary": "Evidence-first triage across logs, services, ports, DNS, TLS, and resources with root cause + rollback.",
        "fields": [
            _f("symptom", "Observed Symptom / Error", "text", required=True,
               placeholder="e.g. HTTP 502 / connection refused on @srv-prod since 09:30; paste exact error code/message"),
            _f("timeframe", "Time Window & Recent Changes", "entry", default="Last 2 hours",
               placeholder="e.g. Started after service update / OS reboot 2 hours ago"),
            _f("severity", "Severity / Impact", "combo", default="High — Service Degraded",
               options=("Critical — Outage", "High — Service Degraded", "Medium — Intermittent", "Low — Investigation")),
            _f("repair_policy", "Remediation Policy", "combo", default="Diagnose & Propose Fix + Rollback (No Changes Yet)",
               options=("Diagnose Only (Strictly Read-Only)", "Diagnose & Propose Fix + Rollback (No Changes Yet)", "Diagnose, Apply Verified Fix & Confirm Recovery")),
            _f("acceptance", "Verification / Healthy State Criteria", "entry",
               placeholder="e.g. Service active, HTTP 200 on health URL, zero new ERROR entries in logs"),
        ],
    },
    "sysadmin_deployment": {
        "id": "sysadmin_deployment",
        "title": "SysAdmin: Safe Deployment & Rollback",
        "platforms": ("IT Services",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Deployment & Release",
        "safety_mode": "guarded_write",
        "summary": "Pre-flight verification, backup/snapshot, staged rollout, smoke tests, and explicit rollback command.",
        "fields": [
            _f("artifact", "Release Artifact / Source", "entry", required=True,
               placeholder="e.g. Deploy branch main / build artifact from @app-src to @srv-prod"),
            _f("environment", "Target Environment", "combo", required=True, default="Staging",
               options=("Local Dev", "Staging", "Production")),
            _f("backup_plan", "Pre-Deploy Backup / Snapshot", "entry", required=True,
               placeholder="e.g. Backup DB + config files to Backups/ before overwriting"),
            _f("rollback_plan", "Rollback Procedure", "entry", required=True,
               placeholder="e.g. Restore previous artifact/backup, restart service, re-verify health endpoint"),
            _f("acceptance", "Post-Deploy Smoke Checks", "text", required=True,
               placeholder="e.g. Health endpoint returns 200, version header matches, automated smoke tests PASS"),
        ],
    },
    "sysadmin_security": {
        "id": "sysadmin_security",
        "title": "Security & Hardening Audit",
        "platforms": ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET"),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Security Audit",
        "safety_mode": "readonly",
        "summary": "Audit exposed ports, auth/permissions, OWASP vulnerabilities, TLS, and secrets hygiene.",
        "fields": [
            _f("audit_focus", "Audit Focus", "combo", required=True, default="Full Security & Secrets Review",
               options=("Full Security & Secrets Review", "OWASP Code & Input Validation", "Host Firewall / Open Ports / SSH / WinRM", "WordPress Auth, Nonces & Capabilities", "TLS / SSL & HTTP Headers")),
            _f("objective", "Scope & Assets Under Review", "text", required=True,
               placeholder="e.g. Review @app-src and @wp-prod for SQLi, XSS, exposed .env/secrets, and weak ACLs"),
            _f("acceptance", "Report Format & Pass Gate", "entry",
               default="Prioritized Critical/High/Medium/Low findings with exact file/line/host fixes",
               placeholder="e.g. Zero Critical/High findings; redacted secrets; actionable patch plan"),
        ],
    },
    "wp_site_ops": {
        "id": "wp_site_ops",
        "title": "WordPress: Site Triage, WP-CLI & Performance",
        "platforms": ("WordPress & Websites",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "WordPress Maintenance & Performance",
        "safety_mode": "guarded_write",
        "summary": "Triage WordPress core/plugins/themes, run safe WP-CLI ops, and optimize slow queries/caching.",
        "fields": [
            _f("wp_op", "WordPress Operation", "combo", required=True, default="Project Triage & Health Check",
               options=("Project Triage & Health Check", "WP-CLI Safe Search-Replace (Dry Run First)", "Plugin / Theme Update & Compatibility Check", "Performance, Slow Queries & Caching Audit", "Database & Cron Maintenance")),
            _f("wp_env", "Environment Guardrail", "combo", required=True, default="Local Dev (XAMPP / Local WP)",
               options=("Local Dev (XAMPP / Local WP)", "Staging", "Live Production (Isolate Local Dev Tools)")),
            _f("objective", "Exact Task / Goal", "text", required=True,
               placeholder="e.g. Audit slow queries on @wp-local homepage, verify WP-CLI status, isolate bottlenecks"),
            _f("acceptance", "Verification Criteria", "entry",
               placeholder="e.g. wp core verify-checksums OK, zero PHP fatal/notices, TTFB improved"),
        ],
    },
    "wp_dev": {
        "id": "wp_dev",
        "title": "WordPress / Website: Plugin, Theme or Frontend Build",
        "platforms": ("WordPress & Websites",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "WordPress & Web Development",
        "safety_mode": "guarded_write",
        "summary": "Build or refine WordPress plugins/themes/blocks or modern responsive web UI.",
        "fields": [
            _f("component", "Component Type", "combo", required=True, default="Custom WordPress Plugin",
               options=("Custom WordPress Plugin", "Theme / Child Theme / Block", "REST API Endpoint", "Frontend HTML/CSS/JS UI", "Accessibility & Responsive Audit")),
            _f("objective", "Feature / Fix Specification", "text", required=True,
               placeholder="e.g. Add shortcode + settings page with nonce/capability checks in @wp-plugin"),
            _f("constraints", "Security & Compatibility Rules", "entry",
               default="Verify WP hooks/APIs first; escape output; validate nonces/capabilities; never commit wp-config.php",
               placeholder="e.g. PHP 8.2+, WP 6.x/7.x, zero jQuery regressions"),
            _f("acceptance", "Acceptance & Test Criteria", "text",
               placeholder="e.g. php -l passes on all files, Xdebug/browser check clean, zero console or PHP errors"),
        ],
    },
    "dev_feature": {
        "id": "dev_feature",
        "title": "App Dev: Feature Implementation & Refactor",
        "platforms": ("Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET", "Excel VBA", "WordPress & Websites"),
        "entities": ("project", "task", "task_action"),
        "activity": "Feature Development",
        "safety_mode": "guarded_write",
        "summary": "Capture clear requirements, target modules/services, constraints, and automated tests for Cline.",
        "fields": [
            _f("objective", "Feature / Change Objective", "text", required=True,
               placeholder="e.g. Implement normalized CSV importer in @app-src with validation and unit tests"),
            _f("architecture", "Target Modules / Interfaces", "entry",
               placeholder="e.g. @app-src/importer.py, existing DB schema, public API signature"),
            _f("constraints", "Coding & Runtime Constraints", "entry",
               placeholder="e.g. Clean/compact/succinct; Python 3.11 / PowerShell 5.1+7 / C++20 / PHP 8.2 / .NET 9"),
            _f("acceptance", "Acceptance Criteria & Test Command", "text", required=True,
               placeholder="e.g. pytest / Pester / Parser::ParseFile / dotnet test / phpunit passes 100%"),
        ],
    },
    "dev_debug": {
        "id": "dev_debug",
        "title": "App Dev: Bug Root-Cause & Live Debug",
        "platforms": ("Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET", "Excel VBA", "WordPress & Websites", "IT Services"),
        "entities": ("task", "task_action", "test_case", "test_action"),
        "activity": "Bug Debugging",
        "safety_mode": "guarded_write",
        "summary": "Hypothesis-driven root-cause analysis using mcp-debugger, Xdebug (:9003), or Chrome DevTools.",
        "fields": [
            _f("symptom", "Bug Symptom & Reproduction Steps", "text", required=True,
               placeholder="e.g. Running command X on @app-src raises KeyError / crash on line 142"),
            _f("debugger", "Live Debugger Strategy", "combo", default="Auto-Select (mcp-debugger / Xdebug)",
               options=("Auto-Select (mcp-debugger / Xdebug)", "mcp-debugger (Python / JS / C++ / .NET)", "Xdebug MCP (PHP / WordPress :9003)", "Chrome DevTools MCP (Frontend)", "Static + Unit Test Reproduction")),
            _f("expected", "Expected Correct Behavior", "entry", required=True,
               placeholder="e.g. Should return HTTP 200 / valid parsed dict without crashing"),
            _f("acceptance", "Regression Test Requirement", "entry",
               default="Add an automated regression test that fails before the fix and passes after",
               placeholder="e.g. Add test_null_payload() and verify full test suite passes"),
        ],
    },
    "vba_workbook": {
        "id": "vba_workbook",
        "title": "Excel VBA: Workbook Macro & Module Workflow",
        "platforms": ("Excel VBA",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "activity": "Excel VBA Development",
        "safety_mode": "guarded_write",
        "summary": "Backup workbook, export/edit src/ modules via ExcelCLI (vba-edit), enforce Option Explicit & PtrSafe.",
        "fields": [
            _f("workbook", "Target Workbook (.xlsm / .xlsb)", "entry", required=True,
               placeholder="e.g. @vba-book (FinanceModel.xlsm) — ensure Excel has closed exclusive lock"),
            _f("vba_op", "VBA Operation", "combo", required=True, default="Export -> Refactor -> Import via vba-edit",
               options=("Export -> Refactor -> Import via vba-edit", "New Macro / Worksheet Automation", "64-Bit PtrSafe Win32 API Migration", "Performance Optimization (2D Variant Arrays)", "Formula & Workbook Data Analysis (xlsx)")),
            _f("objective", "Macro / Sheet Requirements", "text", required=True,
               placeholder="e.g. Speed up RefreshSummary macro using Variant arrays and restore ScreenUpdating on error"),
            _f("acceptance", "Backup & Verification Gate", "entry", required=True,
               default="Timestamped backup in Backups/; Option Explicit verified; test copy macro run PASS",
               placeholder="e.g. Backup confirmed, Debug->Compile clean, totals match expected sheet"),
        ],
    },
    "test_verification": {
        "id": "test_verification",
        "title": "ISO 29119 Testing: Test Case / Test Action Design",
        "platforms": ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET"),
        "entities": ("test_case", "test_action"),
        "activity": "Testing & Verification",
        "safety_mode": "readonly",
        "summary": "Design repeatable read-only or mocked-stub verification steps with explicit assertions.",
        "fields": [
            _f("objective", "What Is Being Verified (Requirement / Behavior)", "entry", required=True,
               placeholder="e.g. Verify @wp-prod returns HTTP 200 and security headers without mutating state"),
            _f("test_level", "Test Level", "combo", required=True, default="Integration",
               options=("Unit", "Integration", "System", "Regression", "Smoke", "Security")),
            _f("safety_mode", "Execution Safety Mode", "combo", required=True, default="readonly",
               options=("readonly", "mocked_stub", "guarded_write")),
            _f("steps", "Input / Command / Action Steps", "text", required=True,
               placeholder="e.g. 1. Probe @srv-web01 port 443  2. GET /health  3. Assert JSON status=='ok'"),
            _f("expected", "Expected Pass Assertion(s)", "text", required=True,
               placeholder="e.g. Exit code 0, HTTP 200, latency < 500ms, zero filesystem mutations"),
        ],
    },
    "sysadmin_networking": {
        "id": "sysadmin_networking",
        "title": "SysAdmin / Networking: Connectivity, DNS & Ports",
        "platforms": ("IT Services",),
        "os_families": ("All",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Networking",
        "activity": "Networking & Connectivity",
        "safety_mode": "readonly",
        "summary": "Diagnose or configure NICs, DNS, routing, listening ports, TLS, and firewall rules.",
        "fields": [
            _f("objective", "Networking Objective / Issue", "text", required=True,
               placeholder="e.g. Trace DNS timeout or verify TCP 443/5985 reachability between hosts"),
            _f("net_scope", "Network Focus", "combo", required=True, default="DNS & Routing",
               options=("DNS & Routing", "Firewall & Listening Ports", "NIC / IP / VLAN Configuration", "VPN / Remote Access (SSH / WinRM)", "TLS / Certificate Chain")),
            _f("constraints", "Safety & Change Guardrails", "entry",
               default="Run read-only diagnostics first; never lock out active SSH/WinRM/RDP access"),
            _f("acceptance", "Verification Criteria", "entry", required=True,
               placeholder="e.g. DNS resolves <50ms, port test succeeds, zero unintended firewall exposure"),
        ],
    },
    "sysadmin_software_windows": {
        "id": "sysadmin_software_windows",
        "title": "SysAdmin / Software & Updates (Windows: winget / Windows Update)",
        "platforms": ("IT Services",),
        "os_families": ("Windows",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Software & Updates",
        "activity": "Software Installation & Updates",
        "safety_mode": "guarded_write",
        "summary": "Install, upgrade, or audit Windows software via winget, MSI, PowerShell, or Windows Update.",
        "fields": [
            _f("packages", "Target Application(s) / Updates", "entry", required=True,
               placeholder="e.g. Git, Python 3.12, OpenSSH, or pending Windows security patches"),
            _f("method", "Install / Update Method", "combo", required=True, default="winget (Silent / Verified)",
               options=("winget (Silent / Verified)", "Windows Update / PowerShell Audit", "MSI / EXE Installer", "Portable Deployment")),
            _f("constraints", "Reboot & Backup Policy", "entry",
               default="Check current versions first; do not auto-reboot; back up configs first"),
            _f("acceptance", "Post-Install Verification", "entry", required=True,
               placeholder="e.g. Expected version reported and dependent service healthy"),
        ],
    },
    "sysadmin_software_linux": {
        "id": "sysadmin_software_linux",
        "title": "SysAdmin / Software & Updates (Linux: apt / dnf / systemd)",
        "platforms": ("IT Services",),
        "os_families": ("Linux",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Software & Updates",
        "activity": "Software Installation & Updates",
        "safety_mode": "guarded_write",
        "summary": "Audit, install, or patch Linux packages via apt/dnf/zypper and verify systemd services.",
        "fields": [
            _f("packages", "Target Package(s) / Daemons", "entry", required=True,
               placeholder="e.g. nginx, certbot, security updates via apt/dnf"),
            _f("method", "Package Manager", "combo", required=True, default="apt (Debian / Ubuntu)",
               options=("apt (Debian / Ubuntu)", "dnf / yum (RHEL / Rocky / Fedora)", "Container / Docker Update", "Binary / Tarball Release")),
            _f("constraints", "Maintenance & Rollback Guardrails", "entry",
               default="Dry-run first; backup /etc configs before changes; verify systemd units"),
            _f("acceptance", "Post-Update Verification", "entry", required=True,
               placeholder="e.g. Package version matches, systemctl is-active OK, zero journalctl errors"),
        ],
    },
    "sysadmin_software_macos": {
        "id": "sysadmin_software_macos",
        "title": "SysAdmin / Software & Updates (macOS: Homebrew / launchctl)",
        "platforms": ("IT Services",),
        "os_families": ("macOS",),
        "entities": ("project", "task", "task_action"),
        "sub_category": "Software & Updates",
        "activity": "Software Installation & Updates",
        "safety_mode": "guarded_write",
        "summary": "Manage Homebrew formulae/casks, macOS softwareupdate, Firewall, and launchctl daemons.",
        "fields": [
            _f("packages", "Target App / Formula / macOS Setting", "entry", required=True,
               placeholder="e.g. brew upgrade git python, or verify Remote Login & Firewall"),
            _f("method", "Management Tool", "combo", required=True, default="Homebrew (brew)",
               options=("Homebrew (brew)", "softwareupdate (macOS Updates)", "launchctl / System Settings", "Manual PKG / DMG Audit")),
            _f("constraints", "Safety Guardrails", "entry",
               default="Check current version first; do not disable SIP or FileVault"),
            _f("acceptance", "Post-Change Verification", "entry", required=True,
               placeholder="e.g. Expected version active and service/connectivity confirmed"),
        ],
    },
    "sysadmin_project_ops": {
        "id": "sysadmin_project_ops",
        "title": "IT Services Project",
        "platforms": ("IT Services",),
        "os_families": ("All",),
        "entities": ("project",),
        "sub_category": "Infrastructure & Ops",
        "activity": "IT Services Project Setup",
        "safety_mode": "readonly",
        "summary": "",
        "fields": [
            _f("objective", "Project Description", "text", required=False,
               placeholder="e.g. Standardize monitoring, patching, and backup runbooks for office computers"),
            _f("focus_area", "Main Focus Area", "combo", required=True, default="Networking & Security",
               options=("Cloud & Hybrid Systems", "Incident Troubleshooting", "Networking & Security", "Server Administration & Monitoring", "Software Install & Updates")),
            _f("constraints", "Safety Rules", "text",
               default="Read-only checks first; always confirm a backup and rollback plan before making changes"),
        ],
    },
    "wp_project_site": {
        "id": "wp_project_site",
        "title": "Website / WordPress Project",
        "platforms": ("WordPress & Websites",),
        "os_families": ("All",),
        "entities": ("project",),
        "sub_category": "Website & CMS",
        "activity": "WordPress Project Setup",
        "safety_mode": "guarded_write",
        "summary": "",
        "fields": [
            _f("objective", "Website Description", "text", required=False,
               placeholder="e.g. Maintain and speed up our WordPress website and custom features"),
            _f("environment", "Hosting Setup", "combo", required=True, default="Local PC + Live Website",
               options=("Local PC + Live Website", "Local PC + Staging + Live Website", "Local PC Only", "Static Website")),
            _f("constraints", "Safety Rules", "text",
               default="Never push local dev tools or wp-config.php to the live site; always back up the database first"),
        ],
    },
    "dev_project_app": {
        "id": "dev_project_app",
        "title": "Application Project",
        "platforms": ("Python", "PowerShell", "PHP", "C / C++", "C# / VB.NET"),
        "os_families": ("All",),
        "entities": ("project",),
        "sub_category": "Application Development",
        "activity": "Software Project Setup",
        "safety_mode": "guarded_write",
        "summary": "",
        "fields": [
            _f("objective", "Application Description", "text", required=False,
               placeholder="e.g. High-level summary of what this application does (up to 5 lines)"),
            _f("runtime", "Software / Tools Used", "combo",
               placeholder="Choose the installed software used to run this project"),
            _f("test_gate", "How to Check / Test", "combo",
               placeholder="Choose how to check that changes work properly"),
        ],
    },
    "ps_script_module": {
        "id": "ps_script_module",
        "title": "PowerShell: Script, Module or Windows Automation",
        "platforms": ("PowerShell",),
        "os_families": ("All",),
        "entities": ("project", "task", "task_action", "test_case", "test_action"),
        "sub_category": "PowerShell Automation",
        "activity": "PowerShell Development",
        "safety_mode": "guarded_write",
        "summary": "Build clean, compact, succinct PowerShell 5.1/7 scripts or modules with AST ParseFile & Pester validation.",
        "fields": [
            _f("objective", "Script / Module Objective", "text", required=True,
               placeholder="e.g. Automate Windows service audit and CSV export with -WhatIf support"),
            _f("ps_runtime", "Target PowerShell Version", "combo", required=True, default="Windows PowerShell 5.1 & PowerShell 7",
               options=("Windows PowerShell 5.1 & PowerShell 7", "Windows PowerShell 5.1 Only", "PowerShell 7+ (pwsh Cross-Platform)")),
            _f("constraints", "Coding & Safety Guardrails", "entry",
               default="Clean, compact, succinct ASCII-safe UTF-8 (no BOM); -LiteralPath; zero hardcoded secrets"),
            _f("acceptance", "Verification & Test Gate", "entry", required=True,
               default="Parser::ParseFile 0 errors; Invoke-Pester / -WhatIf dry-run PASS"),
        ],
    },
    "app_owner_onboarding": {
        "id": "app_owner_onboarding",
        "title": "App Ownership: Onboard New App / Refresh Living Docs",
        "platforms": ("IT Services", "WordPress & Websites", "Python", "PowerShell", "PHP", "C / C++", "Excel VBA", "C# / VB.NET"),
        "os_families": ("All",),
        "entities": ("task", "task_action"),
        "sub_category": "Governance & Ownership",
        "activity": "Application Onboarding & Living Docs Ownership",
        "safety_mode": "guarded_write",
        "summary": "Onboard a new application folder or audit & refresh existing living files (.clinerules, .clineignore, Project.md, Specifications.md, Testing.md, README.md) and surface missing tools, skills, or user info.",
        "fields": [
            _f("mode", "Ownership Workflow", "combo", required=True, default="Onboard New Application Folder",
               options=(
                   "Onboard New Application Folder",
                   "Audit & Refresh Existing Project Files",
                   "Both (Full Ownership Review & Update)",
               )),
            _f("objective", "Application Scope & Recent Changes", "text", required=True,
               placeholder="e.g. Scan @app-src, learn stack/architecture, check required living docs & ignore files, and list any missing tools/skills/info"),
            _f("constraints", "Non-Destructive & Security Guardrails", "entry",
               default="Plan mode first; non-destructive updates preserving user edits & HUB blocks; zero plaintext secrets; no runtime code edits unless approved"),
            _f("acceptance", "Ownership Readiness Criteria", "text", required=True,
               default="All required files (.clinerules, .clineignore/.gitignore/.ignore, Project.md Quick State, Specifications.md, Testing.md, README.md) accurate & synced; gap audit of missing tools/skills/user info reported; baseline checks verified"),
        ],
    },
    "vba_project_workbook": {
        "id": "vba_project_workbook",
        "title": "Excel Workbook Project",
        "platforms": ("Excel VBA",),
        "os_families": ("Windows", "macOS"),
        "entities": ("project",),
        "sub_category": "Excel Automation",
        "activity": "Excel VBA Project Setup",
        "safety_mode": "guarded_write",
        "summary": "",
        "fields": [
            _f("objective", "Workbook Description", "text", required=False,
               placeholder="e.g. Automate monthly financial consolidation and reporting macros"),
            _f("workbook", "Excel Workbook File(s)", "entry", required=True,
               placeholder="e.g. MonthlyReport.xlsm (keep Backups/ copy before edits)"),
            _f("constraints", "Safety Rules", "text",
               default="Option Explicit + 64-bit PtrSafe; always keep a backup copy in Backups/ before editing"),
        ],
    },
}

SERVICE_FIELD_OVERLAYS: tuple[tuple[tuple[str, ...], str, list[dict[str, Any]]], ...] = (
    (
        ("http", "https", "apache", "nginx", "iis", "url", "rest api"),
        "HTTP / Web Service Context",
        [
            _f("svc_http_path", "Endpoint Path / Route", "entry", placeholder="e.g. /wp-json/wp/v2/posts or /api/health"),
            _f("svc_http_expect", "Expected HTTP Status / TLS", "combo", default="200 OK (Valid TLS)",
               options=("200 OK (Valid TLS)", "200 OK (Local HTTP)", "301/302 Redirect", "401/403 Auth Guard", "Custom")),
        ],
    ),
    (
        ("wordpress", "wp"),
        "WordPress Service Context",
        [
            _f("svc_wp_scope", "WordPress Scope", "combo", default="Site Health & Plugins",
               options=("Site Health & Plugins", "Custom Plugin", "Theme / Blocks", "WP-CLI / Cron / Cache", "Database / Search-Replace")),
        ],
    ),
    (
        ("php", "xdebug", "9003"),
        "PHP / Xdebug Context",
        [
            _f("svc_php_debug", "Xdebug Trigger Mode", "combo", default="Trigger on Request (Port 9003)",
               options=("Trigger on Request (Port 9003)", "CLI Script Debug (XDEBUG_TRIGGER=1)", "Static / php -l Only")),
        ],
    ),
    (
        ("mysql", "mariadb", "postgres", "postgresql", "sqlite", "sql server", "database"),
        "Database Service Context",
        [
            _f("svc_db_access", "Database Operation Mode", "combo", default="Read-Only Query / EXPLAIN",
               options=("Read-Only Query / EXPLAIN", "Schema Inspection & Index Tuning", "Backup & Controlled Migration")),
            _f("svc_db_schema", "Database / Table Scope", "entry", placeholder="e.g. wp_posts, wp_options or hub.db targets"),
        ],
    ),
    (
        ("ssh", "ssh-dpapi", "ssh-key", "winrm", "local"),
        "Host / Transport Context",
        [
            _f("svc_host_unit", "Service / Daemon / Process Name", "entry", placeholder="e.g. apache2, nginx, mysql, WinRM, w3svc"),
        ],
    ),
)


DEFAULT_SERVICES_BY_PROJECT_TYPE: dict[str, list[str]] = {
    "IT Services": ["SSH", "WinRM"],
    "WordPress & Websites": ["WordPress", "Apache", "MySQL"],
    "Python": ["Python"],
    "PowerShell": ["PowerShell", "WinRM"],
    "PHP": ["PHP / Xdebug", "Apache"],
    "Excel VBA": ["Excel / Office"],
    "C# / VB.NET": [".NET / ASP.NET"],
    "C / C++": ["C / C++ Service"],
}


def default_services_for_project_type(project_type: str, workspace_os: str = "") -> list[str]:
    """Return suggested default Workspace Services matching Project Type and OS (PowerShell on Windows, Bash on non-Windows)."""
    out = list(DEFAULT_SERVICES_BY_PROJECT_TYPE.get((project_type or "").strip(), ["Custom"]))
    os_fam = normalize_os_family(workspace_os) if workspace_os else ""
    if os_fam == "Windows" and "PowerShell" not in out:
        out.append("PowerShell")
    elif os_fam in ("Linux", "macOS") and "Bash Shell" not in out:
        out.append("Bash Shell")
    return out


def get_available_runtimes_for_platform(project_type: str, app_root: Path | None = None) -> list[str]:
    """Return a curated pick-list of runtimes & toolchains actually available for the selected Project Type."""
    root = Path(app_root) if app_root else _hp.get_app_root()
    pf = (project_type or "Python").strip()
    opts: list[str] = []

    def _add(label: str) -> None:
        if label and label not in opts:
            opts.append(label)

    thonny_py = _hp.resolve_software_path(Path("Thonny") / "python.exe", root)
    embed_py = _hp.resolve_software_path(Path("Python") / "python.exe", root)
    xampp_php = _hp.resolve_software_path(Path("XAMPP") / "php" / "php.exe", root)
    xdebug_dll = _hp.resolve_software_path(Path("XAMPP") / "php" / "ext" / "php_xdebug.dll", root)
    node_exe = _hp.resolve_software_path(Path("NodeJS") / "node.exe", root)
    wp_cli = _hp.resolve_software_path(Path("WP-CLI") / "wp-cli.phar", root)
    excel_cli = _hp.resolve_software_path(Path("ExcelCLI") / "excelcli.exe", root)
    git_exe = _hp.resolve_software_path(Path("Git") / "cmd" / "git.exe", root)

    if pf == "Python":
        if thonny_py.is_file():
            _add("Python 3 (Built-in Portable — Thonny)")
            _add("Python 3 + Windows App Builder (EXE via PyInstaller)")
        if embed_py.is_file():
            _add("Python 3 (Lightweight Embeddable)")
        if shutil.which("python") or shutil.which("py"):
            _add("Python 3 (System Installed)")
        if node_exe.is_file():
            _add("Python 3 + Node.js Helper Tools")
        if not opts:
            _add("Python 3 (Standard Library)")
    elif pf == "PowerShell":
        if shutil.which("pwsh"):
            _add("PowerShell 7 (pwsh)")
        _add("Windows PowerShell 5.1 (powershell.exe)")
        _add("PowerShell Remoting (WinRM / SSH)")
    elif pf == "PHP":
        if xampp_php.is_file():
            xd = " + Xdebug" if xdebug_dll.is_file() else ""
            _add(f"PHP (Built-in Portable XAMPP{xd})")
        if shutil.which("php"):
            _add("PHP (System Installed)")
        if shutil.which("composer"):
            _add("PHP + Composer Packages")
        if not opts:
            _add("PHP + Local Web Server (XAMPP)")
    elif pf == "WordPress & Websites":
        if xampp_php.is_file():
            xd = " + Xdebug" if xdebug_dll.is_file() else ""
            _add(f"Local Web Server (XAMPP Apache / MariaDB / PHP{xd})")
        if wp_cli.is_file():
            _add("WordPress Manager (WP-CLI + Portable PHP)")
        if node_exe.is_file():
            _add("Web Frontend Tools (Node.js)")
        _add("WordPress Local / Staging Website")
    elif pf == "C / C++":
        if shutil.which("cmake"):
            _add("C / C++ Build System (CMake)")
        if shutil.which("g++") or shutil.which("gcc"):
            _add("C / C++ Compiler (GCC / MinGW)")
        if shutil.which("clang++") or shutil.which("clang"):
            _add("C / C++ Compiler (LLVM Clang)")
        if shutil.which("msbuild") or shutil.which("cl"):
            _add("Visual Studio C++ Tools (MSVC / MSBuild)")
        if not opts:
            _add("C / C++ Compiler Tools")
    elif pf == "C# / VB.NET":
        if shutil.which("dotnet"):
            _add(".NET Application Tools (dotnet)")
        if shutil.which("msbuild"):
            _add("Visual Studio Build Tools (MSBuild)")
        if not opts:
            _add(".NET / Visual Studio")
    elif pf == "Excel VBA":
        if excel_cli.is_file():
            _add("Microsoft Excel + Portable Macro Tool (ExcelCLI)")
        _add("Microsoft Excel Macros (64-Bit VBA)")
    else:
        if shutil.which("pwsh"):
            _add("PowerShell 7 + Remote Access (SSH / WinRM / RDP)")
        _add("Windows PowerShell + Remote Access (SSH / WinRM / RDP)")
        if git_exe.is_file() or shutil.which("bash"):
            _add("Linux / macOS Shell (Git Bash & OpenSSH)")
    return sorted(opts, key=lambda s: s.lower())


def get_available_test_commands_for_platform(
    project_type: str,
    app_root: Path | None = None,
    project_dir: str | Path | None = None,
) -> list[str]:
    """Return a curated pick-list of runnable verification & test commands appropriate to the Project Type."""
    root = Path(app_root) if app_root else _hp.get_app_root()
    pdir = Path(project_dir) if project_dir else None
    pf = (project_type or "Python").strip()
    opts: list[str] = []

    def _add(cmd: str) -> None:
        if cmd and cmd not in opts:
            opts.append(cmd)

    thonny_py = _hp.resolve_software_path(Path("Thonny") / "python.exe", root)
    xampp_php = _hp.resolve_software_path(Path("XAMPP") / "php" / "php.exe", root)
    wp_bat = _hp.resolve_software_path(Path("WP-CLI") / "wp.bat", root)
    excel_cli = _hp.resolve_software_path(Path("ExcelCLI") / "excelcli.exe", root)

    if pf == "Python":
        if (pdir and (pdir / "bin" / "test_dev_hub.py").is_file()) or (root / "bin" / "test_dev_hub.py").is_file():
            _add("Run Full Application Test Suite (test_dev_hub.py)")
        if thonny_py.is_file():
            _add("Check Python Files for Syntax Errors (py_compile)")
            _add("Run Project Unit Tests (unittest)")
        if shutil.which("pytest"):
            _add("Run Automated Pytest Checks (pytest)")
        if not opts:
            _add("Check Python Files for Syntax Errors (py_compile)")
            _add("Run Project Unit Tests (unittest)")
    elif pf == "PowerShell":
        _add("Check PowerShell Scripts for Syntax Errors (Parser::ParseFile)")
        _add("Run PowerShell Pester Tests (Invoke-Pester)")
        _add("Run PowerShell Script Analyzer & -WhatIf Dry-Run")
    elif pf == "PHP":
        if xampp_php.is_file():
            _add("Check PHP Files for Syntax Errors (Portable XAMPP)")
        if shutil.which("phpunit"):
            _add("Run PHPUnit Automated Tests (phpunit)")
        _add("Check PHP Syntax & Live Debug Connection (Xdebug)")
    elif pf == "WordPress & Websites":
        if xampp_php.is_file():
            _add("Check PHP Syntax & Local Website Health (XAMPP)")
        if wp_bat.is_file():
            _add("Check WordPress Core & Plugins (WP-CLI)")
        _add("Check Pages & Console Errors in Browser (Chrome DevTools)")
    elif pf == "C / C++":
        if shutil.which("ctest"):
            _add("Run Automated CTest Suite (ctest)")
        if shutil.which("cmake"):
            _add("Build Application & Run Tests (CMake + CTest)")
        if shutil.which("g++"):
            _add("Check C++ Code for Compiler Warnings (g++)")
        _add("Build & Run Project Tests")
    elif pf == "C# / VB.NET":
        if shutil.which("dotnet"):
            _add("Build & Run .NET Tests (dotnet test)")
            _add("Run Quick Unit Tests (dotnet test --filter Unit)")
        if shutil.which("msbuild"):
            _add("Build Release Project (MSBuild)")
        if not opts:
            _add("Build & Run .NET Tests (dotnet test)")
    elif pf == "Excel VBA":
        if excel_cli.is_file():
            _add("Verify Workbook Macros Export & Import (ExcelCLI)")
        _add("Compile Macros & Check 64-Bit Compatibility (Excel VBA)")
    else:
        _add("Check PowerShell Scripts for Syntax Errors")
        _add("Check Remote Computer Connections (SSH / WinRM / RDP)")
        _add("Verify Services & Rollback Health After Changes")
    return sorted(opts, key=lambda s: s.lower())


def list_playbooks(
    platform: str = "",
    entity_type: str = "",
    services: list[dict[str, Any]] | None = None,
    *,
    workspace_os: str = "",
    include_custom: bool = True,
    app_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Return matching Templates strictly scoped to Project Type, entity type, and Workspace OS."""
    pf = (platform or "").strip()
    et = (entity_type or "").strip().lower()
    os_fam = normalize_os_family(workspace_os) if workspace_os else "Cross-Platform"

    pool: list[dict[str, Any]] = list(PLAYBOOKS.values())
    if include_custom:
        pool.extend(load_custom_templates(app_root))

    scored: list[tuple[int, int, str, dict[str, Any]]] = []
    for pb in pool:
        if et and et not in (pb.get("entities") or ()):
            continue
        plats = pb.get("platforms") or ()
        if pf and pf.lower() not in ("all platforms", "all project types") and pf not in plats:
            continue
        os_fams = pb.get("os_families") or ("All",)
        if os_fam != "Cross-Platform" and "All" not in os_fams and os_fam not in os_fams:
            continue
        os_rank = 0 if (os_fam != "Cross-Platform" and os_fam in os_fams) else 1
        rank = 0 if (pf and plats and plats[0] == pf) else 1
        if et == "project" and tuple(pb.get("entities") or ()) == ("project",):
            rank = -1
        if et in ("test_case", "test_action") and pb["id"] == "test_verification":
            rank = -1
        scored.append((rank, os_rank, str(pb["title"]).lower(), pb))

    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    return [x[3] for x in scored]


def get_playbook_by_id(playbook_id: str, app_root: Path | None = None) -> dict[str, Any] | None:
    if playbook_id in PLAYBOOKS:
        return PLAYBOOKS[playbook_id]
    for c in load_custom_templates(app_root):
        if c.get("id") == playbook_id:
            return c
    return None


def get_playbook_fields(
    playbook_id: str,
    services: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return base Playbook fields plus dynamic overlays matching selected Target Services."""
    pb = PLAYBOOKS.get(playbook_id) or next(iter(PLAYBOOKS.values()))
    fields = [dict(f) for f in pb["fields"]]
    seen_keys = {f["key"] for f in fields}

    svc_blob = " ".join(
        str(s.get(k) or "") for s in (services or []) for k in ("protocol", "service_app", "target_type", "name", "port")
    ).lower()
    if svc_blob.strip():
        for kws, group_title, overlay_fields in SERVICE_FIELD_OVERLAYS:
            if any(kw in svc_blob for kw in kws):
                for of in overlay_fields:
                    if of["key"] not in seen_keys:
                        item = dict(of)
                        item["group"] = group_title
                        fields.append(item)
                        seen_keys.add(of["key"])
    return fields


def validate_playbook_values(
    playbook_id: str,
    values: dict[str, str],
    services: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Return list of human-readable missing required field errors."""
    errs: list[str] = []
    for f in get_playbook_fields(playbook_id, services):
        if f.get("required"):
            v = str(values.get(f["key"]) or "").strip()
            if not v:
                errs.append(f"'{f['caption']}' is required.")
    return errs


def compile_llm_optimal_brief(
    *,
    entity_type: str,
    title: str,
    platform: str,
    playbook_id: str,
    values: dict[str, str],
    selected_targets: list[dict[str, Any]] | None = None,
    all_targets: list[dict[str, Any]] | None = None,
    active_skills: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compile a deterministic, token-efficient Markdown brief optimized for Cline & LLMs."""
    import hub_db_targets as hdt

    pb = PLAYBOOKS.get(playbook_id) or next(iter(PLAYBOOKS.values()))
    ent_lbl = ENTITY_LABELS.get(entity_type, entity_type.replace("_", " ").title())
    sel_list = list(selected_targets or [])
    skills = list(active_skills) if active_skills is not None else hsk.resolve_skills_for_context(
        platform, sel_list, activity=pb.get("activity", ""),
    )

    lines: list[str] = [
        f"## {ent_lbl}: {title.strip() or pb['title']}",
        f"- **Platform:** {platform or 'IT Services'}",
        f"- **Playbook:** {pb['title']} ({pb.get('activity', '')})",
        f"- **Safety Mode:** {values.get('safety_mode') or pb.get('safety_mode', 'guarded_write')}",
    ]
    if skills:
        lines.append("- **Active Skills:** " + ", ".join(f"`/{s['name']}`" for s in skills if s.get("name")))

    if sel_list:
        lines.append("\n### Bound Targets, Services & Folders")
        for t in sel_list:
            sn = str(t.get("short_name") or "").strip()
            tag = f"`@{sn}`" if sn else f"`#{t.get('id', '')}`"
            lines.append(f"- {tag} -> {hdt.format_target_short_summary(t)}")

    lines.append("\n### Structured Requirements")
    fields = get_playbook_fields(playbook_id, sel_list)
    raw_text_parts: list[str] = [title]
    for f in fields:
        val = str(values.get(f["key"]) or "").strip()
        if not val:
            continue
        raw_text_parts.append(val)
        if "\n" in val:
            lines.append(f"- **{f['caption']}:**\n  " + val.replace("\n", "\n  "))
        else:
            lines.append(f"- **{f['caption']}:** {val}")

    lookup_pool = list(all_targets) if all_targets is not None else sel_list
    expanded = hdt.expand_shorthand_references("\n".join(raw_text_parts), lookup_pool)
    if expanded["resolved"]:
        sel_sns = {str(t.get("short_name") or "").lower() for t in sel_list}
        extra_refs = [r for r in expanded["resolved"] if str(r.get("short_name") or "").lower() not in sel_sns]
        if extra_refs:
            lines.append("\n### Resolved @Shorthand References")
            for r in extra_refs:
                lines.append(f"- `@{r['short_name']}` -> {r['summary']}")

    lines.append(
        "\n### Execution Instructions for Cline\n"
        "Follow the Active Skills above, respect the Safety Mode and Guardrails, "
        "verify with concrete evidence before declaring completion, and summarize Actions Planned/Taken."
    )

    brief_md = "\n".join(lines).strip()
    return {
        "title": title.strip() or pb["title"],
        "entity_type": entity_type,
        "platform": platform,
        "playbook_id": pb["id"],
        "playbook_title": pb["title"],
        "safety_mode": values.get("safety_mode") or pb.get("safety_mode", "guarded_write"),
        "active_skills": [s["name"] for s in skills if s.get("name")],
        "target_ids": [int(t["id"]) for t in sel_list if t.get("id") is not None],
        "resolved_shorthands": expanded["resolved"],
        "values": dict(values),
        "brief_markdown": brief_md,
        "payload_json": json.dumps({
            "playbook_id": pb["id"],
            "platform": platform,
            "active_skills": [s["name"] for s in skills if s.get("name")],
            "fields": dict(values),
            "targets": [str(t.get("short_name") or t.get("name") or "") for t in sel_list],
        }, ensure_ascii=True),
    }
