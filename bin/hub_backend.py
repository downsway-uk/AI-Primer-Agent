"""Multi-topic backend adapter for the root Dev & SysAdmin Hub (C:\\Development\\AI\\AI Agents\\AI Primer Agent).
Reuses SysAdmin\\bin\\sysadmin_backend.py cleanly with zero duplicated transport/DPAPI code."""

from __future__ import annotations

import concurrent.futures
import ctypes
import datetime as _dt
import getpass
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import hub_paths as _hp

IDE_ROOT = _hp.get_app_root()
SYSADMIN_BIN = _hp.get_sysadmin_bin_dir()
if str(SYSADMIN_BIN) not in sys.path:
    sys.path.insert(0, str(SYSADMIN_BIN))

import sysadmin_backend as sb  # noqa: E402
import gemini_relay as gr  # noqa: E402
import hub_projects as proj  # noqa: E402
import hub_vault as vault  # noqa: E402
import hub_db as db  # noqa: E402
import hub_db_targets as hdt  # noqa: E402
import hub_logger as hlog  # noqa: E402
import hub_playbooks as hpb  # noqa: E402
import hub_skills as hsk  # noqa: E402
import hub_web_search as hws  # noqa: E402
import hub_docs_mcp as hdocs  # noqa: E402
import hub_github as hgh  # noqa: E402
import hub_remote_ops as hrem  # noqa: E402
import hub_open_interpreter as hoi  # noqa: E402
import hub_child_builder as hcb  # noqa: E402
import hub_self_repair as hsr  # noqa: E402

detect_git_and_github_tools = hgh.detect_git_and_github_tools
get_github_repo_status = hgh.get_repo_status
scan_github_folder = hgh.scan_for_secrets_and_large_files
sync_workspace_to_github_folder = hgh.sync_workspace_to_github_folder
init_or_configure_git_repo = hgh.init_or_configure_git_repo
find_github_desktop_exe = hgh.find_github_desktop_exe
open_in_github_desktop = hgh.open_in_github_desktop
test_remote_connectivity = hrem.test_remote_connectivity
open_remote_session = hrem.open_remote_session
run_remote_command = hrem.run_remote_command
register_portable_remote_ops_mcp = hrem.register_portable_remote_ops_mcp
register_portable_self_repair_mcp = hsr.register_portable_self_repair_mcp
run_declarative_regression_cases = hsr.run_declarative_regression_cases
add_self_repair_regression_case = hsr.add_regression_case
find_local_open_interpreter = hoi.find_local_open_interpreter
read_oi_config = hoi.read_oi_config
set_oi_instance_llm = hoi.set_oi_instance_llm
probe_oi_workspace = hoi.probe_oi_workspace
deploy_oi_to_workspace = hoi.deploy_oi_to_workspace
talk_to_open_interpreter = hoi.talk_to_open_interpreter
save_target_credential = vault.save_target_credential
get_target_credential = vault.get_target_credential
has_target_credential = vault.has_target_credential
delete_target_credential = vault.delete_target_credential
register_portable_open_interpreter_mcp = hoi.register_portable_open_interpreter_mcp
analyze_project_onboarding_needs = hcb.analyze_project_onboarding_needs
build_app_profile = hcb.build_app_profile
load_app_profile = hcb.load_app_profile
get_active_app_profile = hcb.get_active_app_profile
provision_managed_project_workspace = hcb.provision_managed_project_workspace
inspect_folder_for_project_details = hcb.inspect_folder_for_project_details
build_new_project_onboarding_prompt = hcb.build_new_project_onboarding_prompt
sync_project_details_from_profile = hcb.sync_project_details_from_profile
list_project_types = proj.list_project_types
HIGH_LEVEL_PROJECT_TYPES = proj.HIGH_LEVEL_PROJECT_TYPES
list_capability_choices_for_type = proj.list_capability_choices_for_type
detect_installed_ides = proj.detect_installed_ides
build_child_exe_from_profile = hcb.build_child_exe_from_profile

detect_host_os_label = hdt.detect_host_os_label

ENHANCEMENT_TYPES = db.ENHANCEMENT_TYPES
ENHANCEMENT_PRIORITIES = db.ENHANCEMENT_PRIORITIES
ENHANCEMENT_STATUSES = db.ENHANCEMENT_STATUSES
ENHANCEMENT_AREA_ELEMENTS = db.ENHANCEMENT_AREA_ELEMENTS
list_enhancements = db.list_enhancements
get_enhancement = db.get_enhancement
upsert_enhancement = db.upsert_enhancement
close_enhancement = db.close_enhancement
reopen_enhancement = db.reopen_enhancement
delete_enhancement = db.delete_enhancement
export_enhancements_for_cline = db.export_enhancements_for_cline
export_work_item_for_cline = db.export_work_item_for_cline
soft_delete_entity = db.soft_delete_entity
restore_deleted_entity = db.restore_deleted_entity
hard_delete_entity = db.hard_delete_entity
list_deleted_entities = db.list_deleted_entities

search_web = hws.search_web
fetch_url_text = hws.fetch_url_text
format_search_results_for_llm = hws.format_search_results_for_llm
probe_web_search_backend = hws.probe_web_search_backend
register_portable_web_search_mcp = hws.register_portable_web_search_mcp
register_portable_docs_mcp = hdocs.register_portable_docs_mcp
is_query_safe_for_web_search = hws.is_query_safe_for_web_search
ensure_project_junction = proj.ensure_project_junction


def build_regression_suite(*args, **kwargs):
    import hub_regression_runner as _hreg
    return _hreg.build_regression_suite(*args, **kwargs)


def run_regression_pack(*args, **kwargs):
    import hub_regression_runner as _hreg
    return _hreg.run_regression_pack(*args, **kwargs)


AUTO_ROUTER_MODEL_ID = "auto-router"


def start_auto_router(*args, **kwargs):
    import hub_auto_router as _har
    return _har.start_auto_router(*args, **kwargs)


def get_auto_router():
    import hub_auto_router as _har
    return _har.get_auto_router()


def stop_auto_router() -> None:
    import hub_auto_router as _har
    _har.stop_auto_router()


def activate_auto_router_for_cline(
    router_base_url: str,
    data_dir: Path | None = None,
    *,
    context_window: int = 65536,
    max_tokens: int = 16384,
) -> dict:
    """Point isolated portable <APP_ROOT>\\Cline\\data at the Hub's in-process Auto-Router loopback proxy."""
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return set_active_llm(
        "openai",
        AUTO_ROUTER_MODEL_ID,
        base_url=(router_base_url or "").strip().rstrip("/"),
        api_key="auto-router-local",
        context_window=max(8192, int(context_window or 65536)),
        max_tokens=max(2048, int(max_tokens or 16384)),
        data_dir=eff_dd,
    )

log_event = hlog.log_event
log_error = hlog.log_error
mirror_error_to_workspace_logs = hlog.mirror_error_to_workspace_logs
read_recent_logs = hlog.read_recent_events
clear_logs = hlog.clear_logs
export_regression_cases = hlog.export_regression_cases
register_sensitive_usernames = hlog.register_sensitive_usernames

PROJECT_STATUSES = db.STATUSES
PROJECT_BRAGS = db.BRAGS
TEST_LEVELS = db.TEST_LEVELS
TEST_SCOPES = db.TEST_SCOPES
SAFETY_MODES = db.SAFETY_MODES
RELEASE_GATES = db.RELEASE_GATES
init_db = db.init_db
upsert_project_db = db.upsert_project
update_project_db = db.update_project_fields
upsert_task_db = db.upsert_task
update_task_db = db.update_task_fields
split_task_date_prefix = db.split_task_date_prefix
clean_task_titles_db = db.clean_task_titles_db
sync_project_db = db.sync_project_from_disk
query_projects_db = db.query_projects_and_tasks
get_project_db = db.get_project_by_id
get_task_db = db.get_task_by_id
delete_project_db = db.delete_project
set_project_parent_db = db.set_project_parent
get_project_warnings_db = db.get_project_warnings
clear_project_warnings_db = db.clear_project_warnings
get_project_config_db = db.get_project_config
set_project_config_db = db.set_project_config
get_effective_task_config_db = db.get_effective_task_config
set_task_config_db = db.set_task_config
lock_entity_for_testing_db = db.lock_entity_for_testing
get_entity_history_db = db.get_entity_history
get_closed_projects = db.get_closed_projects
mark_project_closed = db.mark_project_closed
upsert_project_test = db.upsert_project_test
get_project_test = db.get_project_test
record_project_test_run = db.record_project_test_run
load_llm_slots = db.load_llm_slots
save_llm_slot = db.save_llm_slot
delete_llm_slot = db.delete_llm_slot
list_llm_servers = db.list_llm_servers
upsert_llm_server = db.upsert_llm_server
list_cloud_llm_providers = db.list_cloud_llm_providers
upsert_cloud_llm_provider = db.upsert_cloud_llm_provider
get_project_brag = db.get_project_brag
get_task_brags_for_project = db.get_task_brags_for_project
set_app_kv = db.set_kv
get_app_kv = db.get_kv

PROJECTS_ROOT = proj.PROJECTS_ROOT
TEMPLATES_ROOT = proj.TEMPLATES_ROOT
PLATFORM_TEMPLATE_DIRS = proj.PLATFORM_TEMPLATE_DIRS
get_common_template_dir = proj.get_common_template_dir
get_platform_template_dir = proj.get_platform_template_dir
build_merged_task_packs = proj.build_merged_task_packs
load_reusable_task_packs = proj.load_reusable_task_packs
create_task_from_pack = proj.create_task_from_pack
discover_projects = proj.discover_projects
resolve_project_root = proj.resolve_project_root
validate_project_folder = proj.validate_project_folder
ensure_clinerules_cross_os_and_types = proj.ensure_clinerules_cross_os_and_types
scan_spurious_artifacts = proj.scan_spurious_artifacts
organize_reference_artifacts = proj.organize_reference_artifacts
sync_project_ignore_files = proj.sync_project_ignore_files
render_cross_os_rules_block = proj.render_cross_os_rules_block
clear_last_project = proj.clear_last_project
BASE_DEFAULT_SKILLS = hsk.BASE_DEFAULT_SKILLS
PLATFORM_MCPS = hsk.PLATFORM_MCPS
resolve_mcps_for_platforms = hsk.resolve_mcps_for_platforms
supplement_project_connectors = hsk.supplement_project_connectors
PROJECT_MD_NAME = proj.PROJECT_MD_NAME
SPECIFICATIONS_MD_NAME = proj.SPECIFICATIONS_MD_NAME
TESTING_MD_NAME = proj.TESTING_MD_NAME
TASK_PACKS_JSON_NAME = proj.TASK_PACKS_JSON_NAME
CLINERULES_NAME = proj.CLINERULES_NAME
CLINEIGNORE_NAME = proj.CLINEIGNORE_NAME
TASKS_DIR_NAME = proj.TASKS_DIR_NAME
create_project = proj.create_project
load_project = proj.load_project
sync_project_md = proj.sync_project_md
normalize_folders = proj.normalize_folders
save_last_project = proj.save_last_project
load_last_project = proj.load_last_project
create_task = proj.create_task
save_task = proj.save_task
list_tasks = proj.list_tasks
load_task = proj.load_task

AGENTS = sb.AGENTS
MAX_SLOTS = sb.MAX_SLOTS
LLM_PRESETS = sb.LLM_PRESETS
_NO_WIN = sb._NO_WIN
_LOCAL_URL_RE = sb._LOCAL_URL_RE


def local_os_name() -> str:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return "macOS"
    if sys_name == "Linux":
        return "Linux"
    return "Windows"


def _build_protocols_by_os() -> dict[str, list[tuple[str, str]]]:
    cur_os = local_os_name()
    out: dict[str, list[tuple[str, str]]] = {
        "localhost": [(f"Local ({cur_os})", "local")],
    }
    for k, v in sb.PROTOCOLS_BY_OS.items():
        out[k] = list(v)
    return out


PROTOCOLS_BY_OS = _build_protocols_by_os()

def get_active_llm(data_dir: Path | None = None) -> dict:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.get_active_llm(data_dir=eff_dd)


def get_saved_llm_profiles(data_dir: Path | None = None) -> dict:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.get_saved_llm_profiles(data_dir=eff_dd)


fetch_openai_models = sb.fetch_openai_models
sanitize_alias = sb.sanitize_alias


def set_active_llm(
    provider: str,
    model: str,
    base_url: str = "",
    api_key: str = "",
    context_window: int = 32768,
    max_tokens: int = 16384,
    data_dir: Path | None = None,
) -> dict:
    """Update Cline LLM settings and mirror non-empty API keys into the per-user DPAPI vault."""
    eff_key = (api_key or "").strip()
    if data_dir is None and not eff_key:
        eff_key = vault.get_api_key(provider)
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    info = sb.set_active_llm(provider, model, base_url, eff_key, context_window, max_tokens, data_dir=eff_dd)
    if data_dir is None and eff_key:
        vault.save_api_key(provider, eff_key)
    return info


def get_web_search_enabled(data_dir: Path | None = None) -> bool:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.get_web_search_enabled(data_dir=eff_dd)


def set_web_search_enabled(enabled: bool, data_dir: Path | None = None) -> bool:
    eff_dd = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    return sb.set_web_search_enabled(enabled, data_dir=eff_dd)


def get_show_thinking_enabled(db_path: Path | None = None) -> bool:
    """Return True when detailed LLM thinking blocks should be shown in Cline (default True = On)."""
    try:
        raw = db.get_kv("show_detailed_thinking", "1", db_path=db_path)
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    except Exception:
        return True


def set_show_thinking_enabled(enabled: bool, db_path: Path | None = None) -> bool:
    """Persist Show Detailed Thinking preference in SQLite settings."""
    val = bool(enabled)
    try:
        db.set_kv("show_detailed_thinking", "1" if val else "0", db_path=db_path)
    except Exception:
        pass
    return val


def _cline_global_settings_path(data_dir: Path | None = None) -> Path:
    base = Path(data_dir) if data_dir is not None else _hp.get_portable_cline_data_dir(IDE_ROOT)
    return base / "settings" / "global-settings.json"


def read_cline_global_mode(data_dir: Path | None = None) -> tuple[str | None, float]:
    """Read Cline CLI's authoritative Plan/Act mode ('Plan' | 'Act' | None) and file mtime from settings/global-settings.json."""
    gs_path = _cline_global_settings_path(data_dir)
    try:
        if not gs_path.is_file():
            return None, 0.0
        mtime = float(gs_path.stat().st_mtime)
        doc = json.loads(gs_path.read_text(encoding="utf-8-sig"))
        if isinstance(doc, dict):
            raw = str(doc.get("planActMode") or "").strip().lower()
            if raw == "plan":
                return "Plan", mtime
            if raw == "act":
                return "Act", mtime
        return None, mtime
    except Exception:
        return None, 0.0


def write_cline_global_mode(mode: str, data_dir: Path | None = None) -> float:
    """Persist Cline CLI's authoritative 'planActMode' ('plan' | 'act') in settings/global-settings.json cleanly."""
    norm = "plan" if str(mode or "").strip().lower() == "plan" else "act"
    gs_path = _cline_global_settings_path(data_dir)
    try:
        gs_path.parent.mkdir(parents=True, exist_ok=True)
        doc: dict = {}
        if gs_path.is_file():
            try:
                loaded = json.loads(gs_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    doc = loaded
            except Exception:
                doc = {}
        if str(doc.get("planActMode") or "").strip().lower() != norm:
            doc["planActMode"] = norm
            tmp = gs_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            tmp.replace(gs_path)
        return float(gs_path.stat().st_mtime) if gs_path.is_file() else 0.0
    except Exception:
        return 0.0


def get_cline_mode(db_path: Path | None = None, data_dir: Path | None = None) -> str:
    """Return Cline's actual Plan/Act mode ('Plan' or 'Act').

    Reads Cline CLI's authoritative `<Cline\\data>\\settings\\global-settings.json` (`planActMode`)
    first so the UI always matches Cline's real startup/live mode, falling back to SQLite `cline_mode`
    (default 'Plan') when unset or when an isolated test DB is queried without `data_dir`.
    """
    use_disk = (data_dir is not None) or (db_path is None)
    if use_disk:
        disk_mode, _mt = read_cline_global_mode(data_dir=data_dir)
        if disk_mode in ("Plan", "Act"):
            return disk_mode
    try:
        raw = str(db.get_kv("cline_mode", "Plan", db_path=db_path) or "Plan").strip().lower()
        return "Act" if raw == "act" else "Plan"
    except Exception:
        return "Plan"


def set_cline_mode(mode: str, db_path: Path | None = None, data_dir: Path | None = None) -> str:
    """Persist Cline Plan/Act mode ('Plan' or 'Act') in both Cline's global-settings.json and SQLite."""
    norm = "Plan" if str(mode or "").strip().lower() == "plan" else "Act"
    if (data_dir is not None) or (db_path is None):
        write_cline_global_mode(norm, data_dir=data_dir)
    try:
        db.set_kv("cline_mode", norm, db_path=db_path)
    except Exception:
        pass
    return norm
find_agent_cli = sb.find_agent_cli
list_recent_sessions = sb.list_recent_sessions
load_targets = sb.load_targets
save_targets = sb.save_targets
disconnect_slot = sb.disconnect_slot
disconnect_all = sb.disconnect_all

DEV_ROOT = IDE_ROOT.parent

PLATFORMS: dict[str, dict] = {
    "IT Services": {"dir": str(IDE_ROOT / "SysAdmin"), "desc": "Localhost & remote Windows (WinRM/RDP), Linux & macOS (SSH) logs, diagnosis, repair & deployment"},
    "WordPress & Websites": {"dir": str(DEV_ROOT / "WordPress"), "desc": "WordPress, PHP, HTML, CSS, JavaScript, Local WP / XAMPP"},
    "Python": {"dir": str(DEV_ROOT / "Python IDE"), "desc": "Python scripting, Thonny, virtualenvs & automation"},
    "PowerShell": {"dir": str(DEV_ROOT / "PowerShell"), "desc": "Windows PowerShell 5.1 & PowerShell 7 (pwsh) scripting, modules, remoting & Pester testing"},
    "PHP": {"dir": str(DEV_ROOT / "PHP"), "desc": "Modern PHP 8.x, Composer, XAMPP/Apache & Xdebug debugging"},
    "C / C++": {"dir": str(DEV_ROOT / "CPP"), "desc": "Modern C / C++17-23, CMake, MSVC/GCC/Clang & LLDB debugging"},
    "Excel VBA": {"dir": str(DEV_ROOT / "Excel_VBA"), "desc": "Excel VBA macros, vba-edit (excel-vba CLI) & workbooks"},
    "C# / VB.NET": {"dir": str(DEV_ROOT / "ASP.NET"), "desc": "C#, VB.NET, .NET SDK & Visual Studio Community projects"},
}


def normalize_project_type(platform: str | None) -> str:
    """Normalize legacy/case-variant project type names (e.g. 'SysAdmin' -> 'IT Services', 'powershell' -> 'PowerShell')."""
    raw = str(platform or "").strip()
    if not raw or raw.lower() in ("sysadmin", "sysops"):
        return "IT Services"
    if raw in PLATFORMS:
        return raw
    low = raw.lower()
    for name in PLATFORMS:
        if name.lower() == low:
            return name
    return "IT Services"


SERVICE_APPS = hdt.SERVICE_APPS
TARGET_PROTOCOLS = hdt.TARGET_PROTOCOLS
TARGET_TYPES = hdt.TARGET_TYPES
TARGET_OS_TYPES = hdt.TARGET_OS_TYPES
normalize_short_name = hdt.normalize_short_name
upsert_target_db = hdt.upsert_target
upsert_child_service_db = hdt.upsert_child_service
upsert_child_folder_db = hdt.upsert_child_folder
delete_target_db = hdt.delete_target
list_targets = hdt.list_targets
list_project_targets = hdt.list_project_targets
attach_target_to_project = hdt.attach_target_to_project
attach_targets_to_entity = hdt.attach_targets_to_entity
list_target_hierarchy_db = hdt.list_target_hierarchy
format_target_short_summary = hdt.format_target_short_summary
format_target_lookup_options = hdt.format_target_lookup_options
expand_shorthand_references = hdt.expand_shorthand_references
list_installed_skills = hsk.list_installed_skills
resolve_skills_for_context = hsk.resolve_skills_for_context
sync_workspace_skills = hsk.sync_workspace_skills
build_skills_directive = hsk.build_skills_directive
PLAYBOOKS = hpb.PLAYBOOKS
ENTITY_TYPES = hpb.ENTITY_TYPES
ENTITY_LABELS = hpb.ENTITY_LABELS
list_playbooks = hpb.list_playbooks
get_playbook_fields = hpb.get_playbook_fields
validate_playbook_values = hpb.validate_playbook_values
compile_llm_optimal_brief = hpb.compile_llm_optimal_brief

WEB_SERVERS = ("Local WP", "XAMPP", "Apache", "Nginx", "IIS")
DATABASES = ("MySQL", "MariaDB", "SQLite", "PostgreSQL", "SQL Server")


def local_machine_name() -> str:
    try:
        return socket.gethostname()
    except Exception:
        return "localhost"


def local_username() -> str:
    try:
        u = getpass.getuser()
        if u:
            return u
    except Exception:
        pass
    return os.environ.get("USERNAME") or os.environ.get("USER") or ""


def local_default_alias(existing: set[str] | None = None) -> str:
    return sb.generate_alias(local_machine_name(), local_os_name(), "127.0.0.1", existing or set())


def is_localhost_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if not h:
        return False
    return h in ("localhost", "127.0.0.1", "::1", ".", local_machine_name().lower())


def _is_local_admin() -> bool:
    try:
        if sb.IS_WINDOWS:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return hasattr(os, "geteuid") and os.geteuid() == 0
    except Exception:
        return False


def connect_target_with_pwd(cfg: dict, log) -> dict:
    """Connect & verify a local or remote target, capturing its working directory."""
    if cfg.get("protocol") == "local":
        host = local_machine_name()
        user = (cfg.get("user") or "").strip() or local_username()
        os_name = local_os_name()
        targets = [t for t in sb.load_targets() if t.get("slot") != cfg["slot"]]
        existing = {t["alias"] for t in targets}
        alias = sb.sanitize_alias(cfg.get("alias", "")) or local_default_alias(existing)
        if alias in existing:
            alias = sb.generate_alias(alias, os_name, "127.0.0.1", existing)
        is_admin = _is_local_admin()
        det_os = f"{os_name} ({platform.release()})"
        work_dir = cfg.get("local_dir") or str(IDE_ROOT)
        if not Path(work_dir).is_dir():
            work_dir = str(IDE_ROOT)
        entry = {
            "slot": int(cfg["slot"]),
            "alias": alias,
            "os": os_name,
            "protocol": "local",
            "host": host,
            "hostname": host,
            "port": 0,
            "user": user,
            "detected_os": det_os,
            "admin": "Yes" if is_admin else "No",
            "remote_pwd": work_dir,
            "use_current_user": True,
        }
        sb.save_targets(targets + [entry])
        vault.tighten_file_acl(sb.sessions_file())
        vault.save_target_username(host, 0, "local", user)
        log(f"[PASS] Connected local computer '{host}' as '{user}' (alias='{alias}', Admin={entry['admin']}).")
        return entry

    entry = sb.connect_target(cfg, log)
    pwd_cmd = "(Get-Location).Path" if entry["os"] == "Windows" else "pwd"
    shell = "powershell" if entry["os"] == "Windows" else "default"
    rc, out, _ = sb._run_probe(entry["alias"], pwd_cmd, shell)
    if rc == 0 and out.strip():
        entry["remote_pwd"] = out.strip().splitlines()[0].strip()
        targets = [t for t in sb.load_targets() if t.get("slot") != entry["slot"]]
        sb.save_targets(targets + [entry])
    vault.tighten_file_acl(sb.sessions_file())
    if entry.get("user") and entry.get("host"):
        vault.save_target_username(entry["host"], entry.get("port", 0), entry.get("protocol", ""), entry["user"])
    return entry


def format_context_summary(platform: str, local_dir: str, targets: list[dict] | None = None) -> str:
    """Human-readable strip showing local machine/folder + connected remote target names."""
    targets = load_targets() if targets is None else targets
    local_part = f"Local [{local_machine_name()}]: {local_dir}"
    if not targets:
        return f"{local_part}  |  Remote Targets: none"
    rem = []
    for t in sorted(targets, key=lambda x: x.get("slot", 0)):
        rpwd = t.get("remote_pwd") or ""
        detail = f"{t.get('hostname') or t.get('host', '')}" + (f" | {rpwd}" if rpwd else "")
        rem.append(f"{t['alias']} ({detail})")
    return f"{local_part}  |  Targets: " + ", ".join(rem)


def build_session_context(
    platform: str,
    local_dir: str,
    targets: list[dict] | None = None,
    web_server: str = "",
    database: str = "",
    extra_folders: list[str] | None = None,
    project_name: str = "",
    task_name: str = "",
    task_dir: str = "",
    canonical_targets: list[dict] | None = None,
    active_skills: list[dict] | None = None,
    prompt_text: str = "",
) -> str:
    """Build explicit, unambiguous project/task/folder/machine/services/skills context preamble for the AI agent."""
    targets = load_targets() if targets is None else targets
    folders = proj.normalize_folders(local_dir, extra_folders)
    primary_dir = folders[0] if folders else local_dir
    proj_md = Path(primary_dir) / proj.PROJECT_MD_NAME if primary_dir else None
    lines = []
    if project_name:
        lines.append(f"Active Project: {project_name}")
    if task_name:
        lines.append(f"Active Task: {task_name}" + (f" ({task_dir})" if task_dir else ""))
    lines.append(f"Active Platform: {platform}")
    skills = list(active_skills) if active_skills is not None else hsk.resolve_skills_for_context(
        platform, canonical_targets or [],
    )
    sk_dir = hsk.build_skills_directive(skills)
    if sk_dir:
        lines.append(sk_dir)
    lines.append(f"Local Workstation: {local_machine_name()} | Project Folder: {primary_dir}")
    if len(folders) > 1:
        lines.append("Additional Active Folders:")
        for fld in folders[1:]:
            lines.append(f"  - {fld}")
    if proj_md and proj_md.is_file():
        lines.append(
            f"Project Contract: {proj_md} (read at start of task; keep Context Restoration Prompt, "
            "Specifications, .clinerules, and .clineignore up to date whenever new information is added)."
        )
    if platform == "WordPress & Websites" and (web_server or database):
        lines.append(f"Selected Web Stack: Web Server={web_server or 'unspecified'}, Database={database or 'unspecified'}")
    if canonical_targets:
        lines.append("Registered Targets, Services & Folders (use @short_name shorthands):")
        for ct in canonical_targets[:20]:
            sn = str(ct.get("short_name") or "").strip()
            pfx = f"@{sn}" if sn else f"#{ct.get('id', '')}"
            lines.append(f"  - {pfx} => {hdt.format_target_short_summary(ct)}")
    if prompt_text and canonical_targets:
        exp = hdt.expand_shorthand_references(prompt_text, canonical_targets)
        if exp["context_block"]:
            lines.append(exp["context_block"])
    if targets:
        run_ps1 = str(SYSADMIN_BIN / "sysadmin-run.ps1")
        has_remote = any(t.get("protocol") != "local" for t in targets)
        lines.append("Connected Computers (reference explicitly by alias; zero passwords in CLI):")
        for t in sorted(targets, key=lambda x: x.get("slot", 0)):
            rpwd = t.get("remote_pwd") or "(default)"
            scope = "Local computer - run commands directly in local shell" if t.get("protocol") == "local" else f"Proto={t['protocol']}"
            lines.append(
                f"  - {t['alias']} | Hostname={t.get('hostname') or t.get('host', '')} | User={t.get('user', '')} | OS={t['os']} ({t.get('detected_os', t['os'])}) "
                f"| Folder={rpwd} | {scope} | Admin={t.get('admin', '?')}"
            )
        if has_remote:
            lines.append(f"Run remote commands via: powershell.exe -NoProfile -ExecutionPolicy Bypass -File '{run_ps1}' -Target <alias> [-Shell powershell|cmd] -Command '<cmd>'")
    return "\n".join(lines)


def portable_cline_home(portable_root: Path | None = None) -> Path:
    """Return the isolated portable Cline config directory (<APP_ROOT>\\ClineData)."""
    return _hp.ensure_portable_cline_home(portable_root)


def portable_cline_data_dir(portable_root: Path | None = None) -> Path:
    """Return the isolated portable Cline data directory (<APP_ROOT>\\ClineData\\data)."""
    return _hp.get_portable_cline_data_dir(portable_root)


def portable_cline_cli_args(portable_root: Path | None = None) -> list[str]:
    """Return mandatory CLI isolation flags (--config, --data-dir) for bundled portable Cline."""
    chome = portable_cline_home(portable_root)
    return ["--config", str(chome), "--data-dir", str(chome / "data")]


def build_portable_cline_env(portable_root: Path | None = None) -> dict[str, str]:
    """Return subprocess environment forcing bundled Cline to use <APP_ROOT>\\ClineData exclusively."""
    env = os.environ.copy()
    chome = portable_cline_home(portable_root)
    env["CLINE_DIR"] = str(chome)
    return env


def bootstrap_portable_cline_config(
    slots: list[dict] | None = None,
    *,
    preferred_slot: dict | None = None,
    vault_path: Path | None = None,
    portable_root: Path | None = None,
) -> dict:
    """Ensure <APP_ROOT>\\ClineData has portable MCPs, bundled Skills, and the Hub's active LLM configured."""
    root = Path(portable_root) if portable_root else IDE_ROOT
    chome = portable_cline_home(root)
    cdata = chome / "data"
    # Wire portable MCP servers into isolated ClineData (never touching ~/.cline)
    try:
        hws.register_portable_web_search_mcp(root, data_dir=cdata)
    except Exception:
        pass
    try:
        hdocs.register_portable_docs_mcp(root, data_dir=cdata)
    except Exception:
        pass
    try:
        import hub_portable_llm as pllm
        if pllm.ddg_mcp_exe(root).is_file() or pllm.ddg_venv_python(root).is_file():
            pllm.register_portable_ddg_mcp(root, data_dir=cdata)
    except Exception:
        pass
    try:
        import hub_debug_tools as dbg_tools
        dbg_tools.register_portable_debug_mcps(root, data_dir=cdata)
    except Exception:
        pass

    target_slot = preferred_slot
    if target_slot is None:
        all_slots = list(slots) if slots is not None else load_llm_slots()
        enabled = [s for s in sorted(all_slots, key=lambda x: int(x.get("slot", 9))) if s.get("enabled")]
        # Prefer Slot 1 (LLM 1), else first enabled slot with a model/URL
        target_slot = next((s for s in enabled if int(s.get("slot", 0)) == 1 and (s.get("model") or s.get("base_url"))), None)
        if target_slot is None:
            target_slot = next((s for s in enabled if s.get("model") or s.get("base_url") or s.get("provider") == "gemini"), None)
    if target_slot is not None:
        try:
            return activate_llm_slot(target_slot, vault_path=vault_path, data_dir=cdata)
        except Exception:
            pass
    return get_active_llm(data_dir=cdata)


def open_native_agent_tui(agent: str, cwd: str, conv_id: str | None = None, llm: dict | None = None) -> None:
    """Open bundled portable Cline TUI in an isolated window using <APP_ROOT>\\ClineData."""
    bin_path = find_agent_cli(agent)
    if not bin_path:
        raise RuntimeError(f"{agent} CLI not found. Install it on the Software tab.")
    work_dir = cwd if Path(cwd).is_dir() else str(IDE_ROOT)
    env = build_portable_cline_env()
    if agent == "Cline":
        eff_llm = llm if llm is not None else get_active_llm(data_dir=portable_cline_data_dir())
        args = resolve_cline_invocation(bin_path) + portable_cline_cli_args() + ["--tui", "-c", work_dir]
        if eff_llm:
            cli_prov = cline_cli_provider_id(eff_llm)
            mdl = (eff_llm.get("model") or "").strip()
            if cli_prov and cli_prov != "unknown":
                args.extend(["-P", cli_prov])
            if mdl and mdl != "unknown":
                args.extend(["-m", mdl])
        if conv_id:
            args.extend(["--id", conv_id])
    else:
        args = [bin_path]
    with _hp.isolated_child_dll_dir():
        if sb.IS_WINDOWS:
            wt = shutil.which("wt")
            if wt:
                subprocess.Popen([wt, "-d", work_dir, "cmd", "/k"] + args, env=env)
            else:
                subprocess.Popen(["cmd.exe", "/k"] + args, cwd=work_dir, env=env,
                                 creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        else:
            subprocess.Popen(args, cwd=work_dir, env=env)


def _ping_host(host: str) -> bool:
    flag = "-n" if sb.IS_WINDOWS else "-c"
    wflag = "-w" if sb.IS_WINDOWS else "-W"
    wval = "800" if sb.IS_WINDOWS else "1"
    try:
        res = subprocess.run(
            ["ping", flag, "1", wflag, wval, host],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2.5, creationflags=_NO_WIN,
        )
        return res.returncode == 0
    except Exception:
        return False


def _session_auth_ready(entry: dict) -> bool:
    proto = entry.get("protocol", "")
    if proto == "local":
        return True
    if proto == "winrm":
        if entry.get("use_current_user"):
            return True
        return sb._cred_file("winrm", entry["host"], int(entry["port"]), entry.get("user", "")).is_file()
    if proto == "ssh-dpapi":
        return sb._cred_file("ssh-dpapi", entry["host"], int(entry["port"]), entry.get("user", "")).is_file()
    return False


def probe_target_led(entry: dict, is_connected: bool = True) -> tuple[str, str]:
    """Return (led_color, status_text): 'green' (online+ready), 'amber' (online, not logged in), 'red' (offline)."""
    if entry.get("protocol") == "local":
        if is_connected:
            return "green", f"Local Computer Connected ({entry.get('user') or local_username()})"
        return "amber", "Local Computer - Not Connected (Click Connect)"
    host = (entry.get("host") or "").strip()
    port = int(entry.get("port") or 0)
    if not host:
        return "red", "No host configured"
    tcp_ok = (port > 0) and sb._test_tcp(host, port, timeout=1.2)
    if tcp_ok:
        if is_connected and _session_auth_ready(entry):
            return "green", "Online & Connected (Ready)"
        return "amber", "Online - Not Logged In"
    if _ping_host(host):
        return "amber", f"Online (Ping OK, port {port} closed)"
    return "red", "Offline / Unreachable"


def _server_friendly_name(host: str, port: int) -> str:
    hp = f"{host}:{port}"
    if host in ("127.0.0.1", "localhost") and port in (11438, 8088):
        return f"Portable llama-server ({hp})"
    if host in ("127.0.0.1", "localhost") and port == 1337:
        return f"Jan Local LLM Server ({hp})"
    if host in ("127.0.0.1", "localhost") and port == 3001:
        return f"AnythingLLM Desktop ({hp})"
    if host in ("127.0.0.1", "localhost") and port == 8080:
        return f"Open WebUI ({hp})"
    if host == "192.168.0.16" and port == 11434:
        return f"Dell-XEON Ollama Server ({hp})"
    return f"Local/LAN LLM server ({hp})"


def _cloud_host_port(provider: str, base_url: str = "") -> tuple[str, int]:
    """Return (host, port) to test TCP internet reachability for a Cloud LLM."""
    prov = (provider or "").strip().lower()
    url = (base_url or "").strip()
    if prov == "gemini":
        if url and not _LOCAL_URL_RE.match(url):
            parsed = urllib.parse.urlparse(url)
            if parsed.hostname:
                return parsed.hostname, (parsed.port or (443 if parsed.scheme == "https" else 80))
        return "generativelanguage.googleapis.com", 443
    if url:
        parsed = urllib.parse.urlparse(url)
        if parsed.hostname:
            return parsed.hostname, (parsed.port or (443 if parsed.scheme == "https" else 80))
    return "", 0


def check_llm_reachable(llm: dict | None = None, data_dir: Path | None = None) -> tuple[bool, str]:
    """Verify active LLM is configured and reachable over TCP (Local, LAN, and Cloud)."""
    llm = get_active_llm(data_dir) if llm is None else llm
    prov = llm.get("provider", "unknown")
    model = llm.get("model", "unknown")
    if prov == "unknown" or model == "unknown":
        return False, "No LLM configured — configure an LLM on the LLMs tab."
    if llm.get("is_local"):
        url = (llm.get("base_url") or "").strip()
        if not url:
            return False, "Local LLM Base URL is blank — configure it on the LLMs tab."
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not sb._test_tcp(host, port, timeout=1.0):
            label = _server_friendly_name(host, port)
            return False, f"{label} is offline — start it on the Software tab (or power on the server) or select another LLM."
        return True, f"Local LLM ready ({prov}/{model})"
    prof = get_saved_llm_profiles(data_dir)
    if prov == "gemini" and not prof.get("has_gemini_key"):
        return False, "Gemini API key missing — configure your key on the LLMs tab."
    chost, cport = _cloud_host_port(prov, llm.get("base_url", ""))
    if chost and cport and not sb._test_tcp(chost, cport, timeout=1.5):
        return False, f"Offline: Cloud LLM ({chost}:{cport}) unreachable — check your internet connection."
    return True, f"Cloud LLM ready ({prov}/{model})"


def _slot_vault_key(slot_num: int) -> str:
    return f"llm_slot_{int(slot_num)}"


def _server_vault_key(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return f"llm_server_{slug}" if slug else ""


def save_llm_slot_api_key(
    slot_num: int,
    provider: str,
    api_key: str,
    vault_path: Path | None = None,
    server_name: str = "",
) -> None:
    k = (api_key or "").strip()
    if not k:
        return
    vault.save_api_key(_slot_vault_key(slot_num), k, vault_path=vault_path)
    vault.save_api_key(provider, k, vault_path=vault_path)
    skey = _server_vault_key(server_name)
    if skey:
        vault.save_api_key(skey, k, vault_path=vault_path)


def get_llm_slot_api_key(
    slot_num: int,
    provider: str,
    vault_path: Path | None = None,
    server_name: str = "",
) -> str:
    def _lookup(vp: Path | None) -> str:
        skey = _server_vault_key(server_name)
        if skey:
            val = vault.get_api_key(skey, vault_path=vp)
            if val:
                return val
        return vault.get_api_key(_slot_vault_key(slot_num), vault_path=vp) or vault.get_api_key(provider, vault_path=vp)

    found = _lookup(vault_path)
    if found or vault_path is not None:
        return found
    try:
        inst_root = _hp.get_install_root().resolve()
        if inst_root != _hp.get_app_root().resolve():
            inst_vp = _hp.get_default_vault_path(inst_root)
            if inst_vp.is_file():
                return _lookup(inst_vp)
    except Exception:
        pass
    return ""


def _cline_saved_api_key(provider: str, data_dir: Path | None = None) -> str:
    """Read saved API key from Cline secrets.json/providers.json (never logged)."""
    d = sb.cline_data_dir(data_dir)
    sec = sb._read_json(d / "secrets.json")
    prov = sb._read_json(d / "settings" / "providers.json").get("providers") or {}
    if provider == "gemini":
        return str(sec.get("geminiApiKey") or ((prov.get("gemini") or {}).get("settings") or {}).get("apiKey") or "").strip()
    return str(sec.get("openAiApiKey") or ((prov.get("openai-compatible") or {}).get("settings") or {}).get("apiKey") or "").strip()


def _fetch_models_via_node(url: str, api_key: str = "", timeout: float = 8.0) -> list[str]:
    """Fetch OpenAI-compatible /models via node.exe TLS (avoids pythonw.exe AV socket resets on HTTPS)."""
    node = shutil.which("node")
    if not node:
        return []
    script = (
        "const u = process.env.HUB_M_URL, k = process.env.HUB_M_KEY || '';"
        "const h = {'Accept':'application/json','User-Agent':'DevHub'};"
        "if (k && k.toLowerCase() !== 'none') h['Authorization'] = 'Bearer ' + k;"
        "fetch(u, {headers: h}).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })"
        ".then(j => { const arr = Array.isArray(j) ? j : (j.data || j.models || []);"
        "const ids = [...new Set(arr.map(x => String((x && (x.id || x.name)) || '').replace(/^models\\//, '')).filter(Boolean))].sort();"
        "console.log(JSON.stringify(ids)); }).catch(e => { console.error(String(e)); process.exit(2); });"
    )
    env = os.environ.copy()
    env["HUB_M_URL"] = url
    env["HUB_M_KEY"] = api_key or ""
    res = subprocess.run(
        [node, "-e", script], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=env, creationflags=_NO_WIN,
    )
    if res.returncode == 0 and res.stdout.strip():
        data = json.loads(res.stdout.strip())
        if isinstance(data, list):
            return [str(x) for x in data if str(x).strip()]
    return []


_HOST_WEBUI_CACHE: dict[str, tuple[float, str]] = {}
_CLOUD_CHAT_URLS: tuple[tuple[str, str], ...] = (
    ("generativelanguage.googleapis.com", "https://gemini.google.com/"),
    ("api.openai.com", "https://chatgpt.com/"),
    ("api.anthropic.com", "https://claude.ai/"),
    ("api.deepseek.com", "https://chat.deepseek.com/"),
    ("api.x.ai", "https://grok.com/"),
    ("api.perplexity.ai", "https://www.perplexity.ai/"),
    ("openrouter.ai", "https://openrouter.ai/chat"),
    ("api.groq.com", "https://console.groq.com/playground"),
    ("api.mistral.ai", "https://chat.mistral.ai/"),
)


def _detect_host_webui_url(host: str, *, timeout: float = 0.7) -> str:
    """Detect a companion web chat UI (e.g. Open WebUI on :8080/:3000 or AnythingLLM on :3001) on host (cached 5m)."""
    h = (host or "").strip().lower()
    if not h:
        return ""
    now = time.monotonic()
    cached = _HOST_WEBUI_CACHE.get(h)
    if cached is not None and (now - cached[0]) < 300.0:
        return cached[1]
    found = ""
    for port in (8080, 3000, 3001):
        if not sb._test_tcp(h, port, timeout=min(0.5, timeout)):
            continue
        cand = f"http://{host}:{port}/"
        try:
            req = urllib.request.Request(cand, headers={"Accept": "text/html", "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ctype = str(resp.headers.get("Content-Type") or "").lower()
                if int(getattr(resp, "status", 200)) == 200 and ("html" in ctype or not ctype):
                    found = cand
                    break
        except Exception:
            continue
    _HOST_WEBUI_CACHE[h] = (now, found)
    return found


def resolve_llm_chat_url(slot: dict | None, *, probe_webui: bool = False) -> str:
    """Return the browser Chat UI URL for an LLM Server/Model if available, else ''."""
    if not isinstance(slot, dict):
        return ""
    prov = str(slot.get("provider") or "").strip().lower()
    name = str(slot.get("name") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip()
    low_url = url.lower()

    if prov == "gemini" or "generativelanguage.googleapis.com" in low_url or "gemini" in name:
        return "https://gemini.google.com/"
    if prov == "anthropic" or "api.anthropic.com" in low_url or "claude" in name:
        return "https://claude.ai/"
    for host_key, chat_u in _CLOUD_CHAT_URLS:
        if host_key in low_url:
            return chat_u

    if not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
        scheme = parsed.scheme or "http"
        host = (parsed.hostname or "").strip()
        port = parsed.port
    except Exception:
        return ""
    if not host:
        return ""
    origin = f"{scheme}://{host}:{port}/" if port else f"{scheme}://{host}/"

    # llama.cpp / LocalLLM, Open WebUI, AnythingLLM expose their browser Chat UI directly at origin '/'
    try:
        import hub_portable_llm as pllm
        if pllm.is_portable_llm_slot(slot, IDE_ROOT):
            return origin
    except Exception:
        pass
    if any(k in name for k in ("llama.cpp", "llama-server", "open webui", "openwebui", "anythingllm")):
        return origin
    if port in (8080, 11438, 3000, 3001) and _LOCAL_URL_RE.match(url):
        return origin

    # Ollama (:11434) has no web UI on :11434 itself; return companion Open WebUI / AnythingLLM on the same host if present
    if is_ollama_slot(slot) or port == 11434:
        cached = _HOST_WEBUI_CACHE.get(host.lower())
        if cached is not None and (time.monotonic() - cached[0]) < 300.0:
            return cached[1]
        if probe_webui:
            return _detect_host_webui_url(host)
        return ""
    return ""


def is_localhost_url(base_url: str) -> bool:
    """Return True if base_url points strictly to localhost (127.0.0.1 / localhost / ::1)."""
    raw = (base_url or "").strip()
    if not raw:
        return False
    try:
        host = (urllib.parse.urlparse(raw).hostname or "").strip().lower()
        return host in ("127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def is_slot_model_changeable(slot: dict | None) -> tuple[bool, str]:
    """Allow model changes ONLY on localhost or Cloud LLM servers; lock LAN servers to protect other users."""
    if not isinstance(slot, dict):
        return False, "No LLM slot configured."
    tier = str(slot.get("tier") or "").strip().lower()
    prov = str(slot.get("provider") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip()

    if url:
        if is_localhost_url(url):
            return True, ""
        # Any non-loopback private/LAN IP or .local host is strictly a shared LAN server
        try:
            host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
            if host.endswith(".local") or host.endswith(".lan"):
                return False, "Model changes are disabled for LAN LLM servers to avoid interrupting other users."
            try:
                ip_obj = ipaddress.ip_address(host)
                if ip_obj.is_private or ip_obj.is_link_local:
                    return False, "Model changes are disabled for LAN LLM servers to avoid interrupting other users."
            except ValueError:
                pass
        except Exception:
            pass

    if tier == "lan":
        return False, "Model changes are disabled for LAN LLM servers to avoid interrupting other users."
    if tier == "cloud" or prov in ("gemini", "anthropic"):
        return True, ""
    if tier == "local" and (not url or is_localhost_url(url)):
        return True, ""
    # Public internet OpenAI-compatible URL -> Cloud
    if url and not _LOCAL_URL_RE.match(url):
        return True, ""
    return False, "Model changes are only allowed on localhost or Cloud LLM servers."


def unload_localhost_llm_models(
    slot: dict | None,
    *,
    exclude_model: str = "",
    portable_root: Path | None = None,
) -> list[str]:
    """Unload any currently running model(s) on a localhost LLM server (llama-server or Ollama) before loading a new one."""
    if not isinstance(slot, dict):
        return []
    url = str(slot.get("base_url") or "").strip()
    if url and not is_localhost_url(url):
        return []
    root = Path(portable_root) if portable_root else IDE_ROOT
    unloaded: list[str] = []
    if is_ollama_slot(slot):
        try:
            parsed = urllib.parse.urlparse(url)
            origin = f"{parsed.scheme or 'http'}://{parsed.hostname or '127.0.0.1'}:{parsed.port or 11434}"
            code, raw = _http_json_request(f"{origin}/api/ps", headers={"Accept": "application/json"}, timeout=2.0)
            if 200 <= code < 300 and raw.strip():
                excl = (exclude_model or "").strip().lower()
                for m in (json.loads(raw).get("models") or []):
                    mname = str((m or {}).get("name") or (m or {}).get("model") or "").strip()
                    if mname and (not excl or mname.lower() != excl):
                        try:
                            _http_json_request(
                                f"{origin}/api/generate",
                                payload={"model": mname, "keep_alive": 0},
                                headers={"Content-Type": "application/json"},
                                timeout=6.0,
                            )
                            unloaded.append(mname)
                        except Exception:
                            pass
        except Exception:
            pass
        return unloaded

    try:
        import hub_portable_llm as pllm
        if pllm.is_portable_llm_slot(slot, root):
            _mf, m_port = pllm.resolve_slot_local_llm_target(slot, root)
            eff_port = int(m_port or pllm.load_manifest(root).get("port") or pllm.DEFAULT_PORT)
            if pllm.is_portable_llm_running(root, port=eff_port):
                return pllm.unload_loaded_llama_models(eff_port, exclude_model=exclude_model)
    except Exception:
        pass
    return unloaded


def fetch_slot_models(
    slot: dict,
    api_key: str = "",
    data_dir: Path | None = None,
    vault_path: Path | None = None,
    timeout: float = 4.0,
) -> list[str]:
    """Fetch available models for any LLM slot (Local Jan, LAN Ollama, Custom OpenAI, or Google Gemini)."""
    prov = (slot.get("provider") or "openai").strip().lower()
    slot_num = int(slot.get("slot") or 0)
    sname = str(slot.get("name") or "")
    key = (api_key or "").strip() or get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=sname) or _cline_saved_api_key(prov, data_dir=data_dir)
    if prov == "gemini":
        if not key:
            return []
        url = "https://generativelanguage.googleapis.com/v1beta/openai/models"
        models = _fetch_models_via_node(url, key, timeout=max(timeout, 8.0))
        if models:
            return models
        raw = fetch_openai_models("https://generativelanguage.googleapis.com/v1beta/openai", key, timeout=timeout)
        return sorted({re.sub(r"^models/", "", m) for m in raw if m})

    base_url = (slot.get("base_url") or "").strip().rstrip("/")
    is_local_pllm = False
    local_disk_models: list[str] = []
    try:
        import hub_portable_llm as pllm
        is_local_pllm = pllm.is_portable_llm_slot(slot, IDE_ROOT)
        if is_local_pllm:
            local_disk_models = [
                str(m.get("alias") or "").strip()
                for m in pllm.list_downloaded_models(IDE_ROOT)
                if str(m.get("alias") or "").strip()
            ]
    except Exception:
        pass

    live_models: list[str] = []
    if base_url:
        parsed = urllib.parse.urlparse(base_url)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if host:
            # Fast TCP pre-check so offline local/LAN servers return instantly (<1s)
            if (not _LOCAL_URL_RE.match(base_url)) or sb._test_tcp(host, port, timeout=1.0):
                if base_url.lower().startswith("https://"):
                    live_models = _fetch_models_via_node(base_url + "/models", key, timeout=max(timeout, 6.0))
                if not live_models:
                    live_models = fetch_openai_models(base_url, key, timeout=timeout)

    if is_local_pllm and local_disk_models:
        merged: list[str] = []
        seen_low: set[str] = set()
        for m in list(live_models) + local_disk_models:
            ms = str(m or "").strip()
            if ms and ms.lower() not in seen_low:
                seen_low.add(ms.lower())
                merged.append(ms)
        return merged
    return live_models


def _find_system_curl_bin() -> str:
    if sys.platform == "win32":
        cand = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        if cand.is_file():
            return str(cand)
        w = shutil.which("curl.exe")
        if w:
            return w
    return shutil.which("curl") or ""


def _should_curl_fallback(exc: Exception) -> bool:
    """Return True when urllib failed with a socket reset / AV TLS block (e.g. WinError 10054)."""
    msg = str(exc or "").lower()
    if isinstance(exc, ConnectionResetError):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, ConnectionResetError):
        return True
    return any(tok in msg for tok in ("10054", "connectionreseterror", "forcibly closed", "eof occurred", "ssl", "unexpected eof"))


def _curl_json_request(
    url: str,
    body_bytes: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    cancel_event=None,
) -> tuple[int, str]:
    """Execute an HTTP/HTTPS GET or POST via Windows Schannel curl.exe (AV-safe, zero secrets in CLI args)."""
    import tempfile

    curl_exe = _find_system_curl_bin()
    if not curl_exe:
        raise RuntimeError("System curl.exe not available for AV-safe HTTP fallback.")
    args = [
        curl_exe, "-sS",
        "--connect-timeout", str(min(15, max(2, int(timeout)))),
        "--max-time", str(max(3, int(timeout))),
        "-w", "\n%{http_code}",
    ]
    if sys.platform == "win32" and url.lower().startswith("https://"):
        args.append("--ssl-no-revoke")
    if body_bytes is not None:
        args.extend(["-X", "POST", "--data-binary", "@-"])

    hdr_cfg: Path | None = None
    try:
        secret_lines: list[str] = []
        for k, v in (headers or {}).items():
            if k.lower() in ("authorization", "x-api-key", "api-key"):
                esc = str(v).replace("\\", "\\\\").replace('"', '\\"')
                secret_lines.append(f'header = "{k}: {esc}"')
            else:
                args.extend(["-H", f"{k}: {v}"])
        if secret_lines:
            fd, tmp_p = tempfile.mkstemp(prefix="devhub_ch_", suffix=".cfg")
            os.close(fd)
            hdr_cfg = Path(tmp_p)
            hdr_cfg.write_text("\n".join(secret_lines) + "\n", encoding="utf-8")
            args.extend(["-K", str(hdr_cfg)])
        args.append(url)

        if cancel_event is None:
            run_kw: dict[str, Any] = {
                "capture_output": True,
                "timeout": max(5, int(timeout) + 5),
                "creationflags": _NO_WIN,
            }
            if body_bytes is not None:
                run_kw["input"] = body_bytes
            else:
                run_kw["stdin"] = subprocess.DEVNULL
            res = subprocess.run(args, **run_kw)
            rc, out_b, err_b = res.returncode, res.stdout or b"", res.stderr or b""
        else:
            proc = subprocess.Popen(
                args, stdin=subprocess.PIPE if body_bytes is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WIN,
            )
            if body_bytes is not None and proc.stdin is not None:
                try:
                    proc.stdin.write(body_bytes)
                    proc.stdin.close()
                except OSError:
                    pass
            deadline = time.monotonic() + max(5.0, float(timeout) + 5.0)
            while proc.poll() is None:
                if cancel_event.is_set():
                    try:
                        proc.terminate()
                        proc.wait(timeout=3)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    raise RuntimeError("Cancelled by user.")
                if time.monotonic() > deadline:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    raise TimeoutError(f"Request timed out after {timeout}s")
                time.sleep(0.1)
            out_b = proc.stdout.read() if proc.stdout else b""
            err_b = proc.stderr.read() if proc.stderr else b""
            rc = proc.returncode or 0

        if rc != 0:
            err_txt = err_b.decode("utf-8", errors="replace").strip()
            raise RuntimeError(err_txt or f"curl failed with exit code {rc}")
        txt = out_b.decode("utf-8", errors="replace")
        body_txt, _, code_str = txt.rpartition("\n")
        status_code = int(code_str.strip()) if code_str.strip().isdigit() else 200
        return status_code, body_txt
    finally:
        if hdr_cfg is not None:
            try:
                hdr_cfg.unlink(missing_ok=True)
            except OSError:
                pass


def _http_json_request(
    url: str,
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    cancel_event=None,
) -> tuple[int, str]:
    """Perform an HTTP/HTTPS JSON GET or POST with automatic AV-safe curl.exe fallback on WinError 10054."""
    import urllib.error
    import urllib.request

    hdrs = dict(headers or {})
    body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body_bytes, headers=hdrs, method="POST" if body_bytes is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Cancelled by user.")
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as ex:
        raw_err = ""
        try:
            raw_err = ex.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        return int(ex.code), raw_err
    except Exception as ex:
        if _should_curl_fallback(ex) and _find_system_curl_bin():
            return _curl_json_request(url, body_bytes=body_bytes, headers=hdrs, timeout=timeout, cancel_event=cancel_event)
        raise


def _probe_openai_inference(
    base_url: str, model: str, api_key: str = "", timeout: float = 12.0,
) -> tuple[bool, str]:
    """Minimal 1-token /chat/completions probe to confirm model loads & runs cleanly."""
    url = base_url.rstrip("/") + "/chat/completions"
    req_body = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply OK"}],
        "max_tokens": 1,
        "temperature": 0,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        code, raw = _http_json_request(url, payload=req_body, headers=headers, timeout=timeout)
        if 200 <= code < 300:
            try:
                j2 = json.loads(raw) if raw.strip() else {}
            except Exception:
                j2 = {}
            if isinstance(j2, dict) and j2.get("error"):
                e2 = j2["error"]
                em = (e2.get("message") if isinstance(e2, dict) else str(e2 or "")) or "Server returned error payload"
                return False, re.sub(r"\s+", " ", em).strip()[:180]
            return True, f"HTTP {code}"
        msg = raw.strip()
        if msg:
            try:
                j = json.loads(msg)
                err = j.get("error")
                msg = (err.get("message") if isinstance(err, dict) else str(err or "")) or msg
            except Exception:
                pass
        msg = re.sub(r"\s+", " ", msg).strip()
        return False, (f"HTTP {code}: {msg[:180]}" if msg else f"HTTP {code}")
    except Exception as ex:
        return False, str(ex)[:180]


_LIVE_INFERENCE_CACHE: dict[tuple[int, str, str], tuple[bool, str, float]] = {}
_MODEL_LOAD_MEM_RE = re.compile(
    r"(?i)(?:failed to load model|model will not load|unable to load model|out of memory|not enough memory|"
    r"insufficient memory|cuda.*oom|vulkan.*out of|vk::outofdevicememory|ggml_backend.*alloc|cannot allocate|"
    r"too large|model failed to load|error loading model|bad_alloc|http 500.*load)"
)


def invalidate_slot_inference_cache(slot_num: int | None = None) -> None:
    """Clear cached 1-token inference verification for a slot (or all slots) after restart/model change/error."""
    if slot_num is None:
        _LIVE_INFERENCE_CACHE.clear()
        return
    sn = int(slot_num)
    for k in [k for k in _LIVE_INFERENCE_CACHE if k[0] == sn]:
        _LIVE_INFERENCE_CACHE.pop(k, None)


_TIMEOUT_LOAD_RE = re.compile(
    r"(?i)(?:timed?\s*out|read\s+operation\s+timed\s+out|still\s+loading|warming\s+up|loading\s+model)"
)
_HARD_OOM_RE = re.compile(
    r"(?i)(?:out of memory|not enough memory|insufficient memory|cuda.*oom|vulkan.*out of|"
    r"vk::outofdevicememory|ggml_backend.*alloc|cannot allocate|bad_alloc|too large)"
)


def is_model_load_memory_error(msg: str) -> bool:
    """Return True when an error indicates a genuine model load / memory failure (never a slow-load timeout)."""
    text = str(msg or "").strip()
    if not text:
        return False
    if _TIMEOUT_LOAD_RE.search(text) and not _HARD_OOM_RE.search(text):
        return False
    return bool(_MODEL_LOAD_MEM_RE.search(text))


def _probe_gemini_live(model: str, api_key: str, timeout: float = 10.0) -> tuple[bool, str]:
    """Verify Gemini model reachability via hidden node.exe TLS (with stdin=DEVNULL & AV-safe curl.exe fallback)."""
    if not api_key:
        return False, "Missing Gemini API key"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
    node = ""
    try:
        cand_node = _hp.resolve_software_path(IDE_ROOT, r"NodeJS\node.exe")
        if cand_node.is_file():
            node = str(cand_node)
    except Exception:
        pass
    if not node:
        node = shutil.which("node") or ""
    if node:
        env = _hp.clean_subprocess_env()
        env["HUB_G_URL"] = url
        env["HUB_G_KEY"] = api_key
        script = (
            "fetch(process.env.HUB_G_URL + '?key=' + encodeURIComponent(process.env.HUB_G_KEY))"
            ".then(async r => { const t = await r.text(); if (!r.ok) { console.error('HTTP ' + r.status + ': ' + t.slice(0,180)); process.exit(2); } console.log('OK'); })"
            ".catch(e => { console.error(String(e)); process.exit(3); });"
        )
        try:
            with _hp.isolated_child_dll_dir():
                res = subprocess.run(
                    [node, "-e", script], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout, env=env, creationflags=_NO_WIN,
                )
            return (res.returncode == 0), ("Gemini online" if res.returncode == 0 else (res.stderr or res.stdout or f"exit {res.returncode}").strip()[:180])
        except OSError:
            pass
        except Exception as ex:
            return False, str(ex)[:180]
    try:
        code, raw = _curl_json_request(url, body_bytes=None, headers={"x-goog-api-key": api_key, "Accept": "application/json"}, timeout=timeout)
        if 200 <= code < 300:
            return True, "Gemini online"
        return False, f"HTTP {code}: {raw.strip()[:160]}" if raw.strip() else f"HTTP {code}"
    except Exception as ex:
        return False, str(ex)[:180]


CLINE_MIN_CONTEXT_TOKENS = 24576
CLINE_COMPACT_MIN_CONTEXT_TOKENS = 6144
_LIVE_CTX_CACHE: dict[int, int] = {}


def estimate_request_context_tokens(prompt: str, is_cline: bool = True, history_chars: int = 0) -> int:
    """Estimate realistic context tokens needed for a request so 8k Local LLM 1 handles short prompts via compact -s."""
    prompt_toks = max(1, len((prompt or "").strip()) // 3)
    hist_toks = min(max(0, int(history_chars or 0)), 6000) // 3
    if is_cline:
        # Compact -s Cline uses ~3,331-3,800 base tokens + prompt + reply headroom (~5,000 total for 'Hi' -> fits 8,192!)
        return 3800 + prompt_toks + hist_toks + 1200
    return 512 + prompt_toks + min(hist_toks, 1500) + 512
_CTX_OVERFLOW_RE = re.compile(
    r"request\s*\(\s*(\d+)\s*tokens?\s*\)\s*exceeds\s+the\s+available\s+context\s+size\s*\(\s*(\d+)\s*tokens?\s*\)",
    re.I,
)
_CTX_MAX_LEN_RE = re.compile(
    r"maximum\s+context\s+length\s+is\s+(\d+)\s*tokens?.*?(?:requested|resulted\s+in)\s+(\d+)\s*tokens?",
    re.I | re.S,
)


def set_live_slot_context(slot_num: int, ctx_tokens: int) -> None:
    """Update cached live server context window for a slot (e.g., after managed LocalLLM auto-expansion)."""
    if int(slot_num or 0) > 0 and int(ctx_tokens or 0) > 0:
        _LIVE_CTX_CACHE[int(slot_num)] = int(ctx_tokens)


def get_live_slot_context(slot_num: int) -> int:
    """Return the most recently detected live server context window for a slot (0 if unknown)."""
    return int(_LIVE_CTX_CACHE.get(int(slot_num), 0) or 0)


def resolve_cline_invocation(agent_bin: str) -> list[str]:
    """Resolve Windows npm cline.cmd shim directly to [node.exe, .../node_modules/cline/bin/cline]."""
    raw = (agent_bin or "").strip()
    if not raw:
        return []
    p = Path(raw)
    if sb.IS_WINDOWS and p.suffix.lower() in (".cmd", ".bat"):
        candidates = [
            p.parent / "node_modules" / "cline" / "bin" / "cline",
            p.parent / "node_modules" / "cline" / "bin" / "cline.js",
        ]
        if p.is_file():
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"%dp0%[\\/]+([^"\r\n]+cline[^"\r\n]*)"', txt, re.I)
                if m:
                    rel = m.group(1).replace("\\", os.sep).replace("/", os.sep).lstrip(os.sep)
                    candidates.insert(0, p.parent / rel)
            except OSError:
                pass
        entry = next((c for c in candidates if c.is_file()), None)
        if entry is not None:
            sib_node = p.parent / "node.exe"
            port_node = _hp.find_portable_node(IDE_ROOT)
            node_exe = str(sib_node) if sib_node.is_file() else (port_node or shutil.which("node") or "")
            if node_exe:
                return [node_exe, str(entry)]
    return [raw]


def estimate_session_tokens(messages_path: str) -> int:
    """Conservatively estimate prompt tokens in a Cline .messages.json file (~1 token per 3 bytes)."""
    p = Path(messages_path) if messages_path else None
    if not p or not p.is_file():
        return 0
    try:
        sz = p.stat().st_size
    except OSError:
        return 0
    return max(1, sz // 3) if sz > 0 else 0


def should_reset_oversized_session(
    messages_path: str,
    effective_ctx: int,
    ratio: float = 0.70,
) -> tuple[bool, int]:
    """Return (True, est_tokens) when an existing Cline session would overflow the active model context."""
    est = estimate_session_tokens(messages_path)
    if effective_ctx > 0 and est > int(effective_ctx * ratio):
        return True, est
    return False, est


def parse_context_overflow_error(raw: str) -> tuple[int, int] | None:
    """Extract (requested_tokens, available_tokens) from context-window overflow errors, or None."""
    text = (raw or "").strip()
    if not text:
        return None
    m = _CTX_OVERFLOW_RE.search(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m2 = _CTX_MAX_LEN_RE.search(text)
    if m2:
        return int(m2.group(2)), int(m2.group(1))
    low = text.lower()
    if any(k in low for k in (
        "exceeds the available context size",
        "context_length_exceeded",
        "maximum context length",
        "context window exceeded",
        "prompt is too long",
    )):
        return (0, 0)
    return None


def _jan_local_context_window(model: str = "") -> int:
    """Best-effort read of Jan's configured per-model llama.cpp ctx_len on localhost:1337."""
    jan_data = Path.home() / "AppData" / "Roaming" / "Jan" / "data"
    if not jan_data.is_dir():
        return 0
    # 1. Jan's primary per-model settings live in Jan/data/settings.json -> model-provider JSON
    main_cfg = jan_data / "settings.json"
    if main_cfg.is_file():
        try:
            doc = json.loads(main_cfg.read_text(encoding="utf-8", errors="ignore"))
            raw_mp = doc.get("model-provider") if isinstance(doc, dict) else None
            mp = json.loads(raw_mp) if isinstance(raw_mp, str) else (raw_mp if isinstance(raw_mp, dict) else {})
            want = (model or "").strip().lower()
            for prov in ((mp.get("state") or {}).get("providers") or []):
                if not isinstance(prov, dict) or str(prov.get("provider") or "").lower() != "llamacpp":
                    continue
                for m in (prov.get("models") or []):
                    if not isinstance(m, dict):
                        continue
                    ids = {str(m.get("id") or "").lower(), str(m.get("model") or "").lower()}
                    if want and want not in ids:
                        continue
                    st = m.get("settings") or {}
                    cl = st.get("ctx_len") or st.get("n_ctx") or {}
                    cp = cl.get("controller_props") or cl.get("controllerProps") or {}
                    val = cp.get("value") if isinstance(cp, dict) else cl.get("value")
                    if str(val).strip().isdigit() and int(val) > 0:
                        return int(val)
        except Exception:
            pass
    # 2. Fallback to model.yml ctx_size
    jan_root = jan_data / "llamacpp"
    if model and jan_root.is_dir():
        m_yml = jan_root / "models" / model / "model.yml"
        if m_yml.is_file():
            try:
                m = re.search(r"^\s*ctx_size\s*:\s*(\d+)", m_yml.read_text(encoding="utf-8", errors="ignore"), re.M)
                if m and int(m.group(1)) > 0:
                    return int(m.group(1))
            except OSError:
                pass
    return 0


def is_ollama_slot(slot: dict | None) -> bool:
    """Return True if slot targets an Ollama server (provider='ollama', port 11434, or 'ollama' in URL/name)."""
    if not isinstance(slot, dict):
        return False
    prov = str(slot.get("provider") or "").strip().lower()
    url = str(slot.get("base_url") or "").strip().lower()
    name = str(slot.get("name") or "").strip().lower()
    if prov == "ollama" or "ollama" in url or "ollama" in name:
        return True
    if url:
        try:
            parsed = urllib.parse.urlparse(url)
            if parsed.port == 11434:
                return True
        except Exception:
            pass
    return False


def get_ollama_model_ctx_meta(base_url: str, model: str = "", timeout: float = 1.5) -> tuple[int, int]:
    """Query an Ollama server for (live_context_length from /api/ps, max_context_length from /api/show)."""
    url = (base_url or "").strip()
    if not url:
        return 0, 0
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return 0, 0
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"
    want = (model or "").strip().lower()
    live_ctx, max_ctx = 0, 0
    try:
        code, raw = _http_json_request(f"{origin}/api/ps", headers={"Accept": "application/json"}, timeout=timeout)
        doc = json.loads(raw) if (200 <= code < 300 and raw.strip()) else None
        models = doc.get("models") if isinstance(doc, dict) else None
        if isinstance(models, list) and models:
            for m in models:
                if not isinstance(m, dict):
                    continue
                names = {str(m.get("name") or "").lower(), str(m.get("model") or "").lower()}
                if want and want in names and int(m.get("context_length") or 0) > 0:
                    live_ctx = int(m["context_length"])
                    break
            if live_ctx <= 0 and isinstance(models[0], dict):
                live_ctx = int(models[0].get("context_length") or 0)
    except Exception:
        pass
    if model:
        try:
            code_s, raw_s = _http_json_request(
                f"{origin}/api/show",
                payload={"name": model},
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=timeout,
            )
            sdoc = json.loads(raw_s) if (200 <= code_s < 300 and raw_s.strip()) else None
            if isinstance(sdoc, dict):
                minfo = sdoc.get("model_info")
                if isinstance(minfo, dict):
                    for k, v in minfo.items():
                        if str(k).lower().endswith(".context_length") and int(v or 0) > 0:
                            max_ctx = int(v)
                            break
        except Exception:
            pass
    return live_ctx, max_ctx


def _model_id_matches(candidate: str, want: str) -> bool:
    """Case-insensitive model ID match tolerating Ollama ':latest' or GGUF path prefix."""
    c, w = (candidate or "").strip().lower(), (want or "").strip().lower()
    if not c or not w:
        return False
    if c == w:
        return True
    cb = c[:-7] if c.endswith(":latest") else c
    wb = w[:-7] if w.endswith(":latest") else w
    return cb == wb or c.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] == w.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _probe_llama_health_loading(origin: str, hdrs: dict[str, str], timeout: float) -> bool:
    try:
        ch, rh = _http_json_request(f"{origin}/health", headers=hdrs, timeout=min(timeout, 0.8))
        return ch == 503 and "loading" in (rh or "").lower()
    except Exception:
        return False


def _probe_ollama_load_state(origin: str, want: str, hdrs: dict[str, str], timeout: float) -> dict[str, Any]:
    try:
        c_ps, r_ps = _http_json_request(f"{origin}/api/ps", headers=hdrs, timeout=timeout)
        if not (200 <= c_ps < 300 and r_ps.strip()):
            return {"online": False, "available": False, "state": "unknown", "backend": "ollama"}
        for m in (json.loads(r_ps).get("models") or []):
            if isinstance(m, dict) and (_model_id_matches(str(m.get("name") or ""), want) or _model_id_matches(str(m.get("model") or ""), want)):
                return {"online": True, "available": True, "state": "loaded", "backend": "ollama"}
        c_t, r_t = _http_json_request(f"{origin}/api/tags", headers=hdrs, timeout=timeout)
        if 200 <= c_t < 300 and r_t.strip():
            for m in (json.loads(r_t).get("models") or []):
                if isinstance(m, dict) and (_model_id_matches(str(m.get("name") or ""), want) or _model_id_matches(str(m.get("model") or ""), want)):
                    return {"online": True, "available": True, "state": "unloaded", "backend": "ollama"}
        return {"online": True, "available": False, "state": "unknown", "backend": "ollama"}
    except Exception:
        return {"online": False, "available": False, "state": "unknown", "backend": "ollama"}


def get_running_models_on_server(
    slot: dict | None, *, api_key: str = "", timeout: float = 2.0,
) -> dict[str, Any]:
    """Pure read-only query returning currently running/loaded and loading model IDs on an LLM server (never loads/changes models)."""
    out: dict[str, Any] = {"online": False, "running": [], "loading": [], "all_models": [], "backend": "openai"}
    if not isinstance(slot, dict):
        return out
    url = str(slot.get("base_url") or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(url) if url else None
    host = (parsed.hostname or "") if parsed else ""
    if not host or parsed is None:
        return out
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"
    hdrs: dict[str, str] = {"Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        hdrs["Authorization"] = f"Bearer {api_key}"

    if is_ollama_slot(slot):
        out["backend"] = "ollama"
        try:
            c_ps, r_ps = _http_json_request(f"{origin}/api/ps", headers=hdrs, timeout=timeout)
            if 200 <= c_ps < 300 and r_ps.strip():
                out["online"] = True
                for m in (json.loads(r_ps).get("models") or []):
                    nm = str((m or {}).get("name") or (m or {}).get("model") or "").strip()
                    if nm and nm not in out["running"]:
                        out["running"].append(nm)
        except Exception:
            pass
        try:
            c_t, r_t = _http_json_request(f"{origin}/api/tags", headers=hdrs, timeout=timeout)
            if 200 <= c_t < 300 and r_t.strip():
                out["online"] = True
                for m in (json.loads(r_t).get("models") or []):
                    nm = str((m or {}).get("name") or (m or {}).get("model") or "").strip()
                    if nm and nm not in out["all_models"]:
                        out["all_models"].append(nm)
        except Exception:
            pass
        return out

    if port == 1234 or "lm studio" in str(slot.get("name") or "").lower():
        try:
            c0, r0 = _http_json_request(f"{origin}/api/v0/models", headers=hdrs, timeout=min(timeout, 2.0))
            if 200 <= c0 < 300 and r0.strip():
                out["online"] = True
                out["backend"] = "lmstudio"
                for m0 in (json.loads(r0).get("data") or []):
                    if not isinstance(m0, dict):
                        continue
                    mid = str(m0.get("id") or "").strip()
                    st0 = str(m0.get("state") or "").strip().lower()
                    if mid:
                        if mid not in out["all_models"]:
                            out["all_models"].append(mid)
                        if st0 == "loaded" and mid not in out["running"]:
                            out["running"].append(mid)
                        elif st0 == "loading" and mid not in out["loading"]:
                            out["loading"].append(mid)
                return out
        except Exception:
            pass

    models_url = url if url.endswith("/models") else f"{url}/models"
    try:
        c_m, r_m = _http_json_request(models_url, headers=hdrs, timeout=timeout)
        if 200 <= c_m < 300 and r_m.strip():
            out["online"] = True
            doc_m = json.loads(r_m)
            items = doc_m.get("data") if isinstance(doc_m, dict) else (doc_m if isinstance(doc_m, list) else [])
            has_explicit_status = False
            for item in (items if isinstance(items, list) else []):
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("id") or item.get("name") or "").strip()
                if not mid:
                    continue
                if mid not in out["all_models"]:
                    out["all_models"].append(mid)
                sv = str(((item.get("status") or {}).get("value") if isinstance(item.get("status"), dict) else "") or "").strip().lower()
                st_raw = str(item.get("state") or "").strip().lower()
                if sv in ("loaded", "loading", "unloaded"):
                    has_explicit_status = True
                    out["backend"] = "llama-server"
                    if sv == "loaded" and mid not in out["running"]:
                        out["running"].append(mid)
                    elif sv == "loading" and mid not in out["loading"]:
                        out["loading"].append(mid)
                elif st_raw in ("loaded", "loading", "unloaded", "not-loaded"):
                    has_explicit_status = True
                    out["backend"] = "lmstudio"
                    if st_raw == "loaded" and mid not in out["running"]:
                        out["running"].append(mid)
                    elif st_raw == "loading" and mid not in out["loading"]:
                        out["loading"].append(mid)
            if not has_explicit_status:
                if _probe_llama_health_loading(origin, hdrs, min(timeout, 1.5)):
                    out["loading"] = list(out["all_models"])
                else:
                    out["running"] = list(out["all_models"])
            return out
        if c_m == 503 and "loading" in (r_m or "").lower():
            out["online"] = True
            out["backend"] = "llama-server"
            want_m = str(slot.get("model") or "").strip()
            out["loading"] = [want_m] if want_m else ["model"]
            return out
    except Exception:
        pass
    if _probe_llama_health_loading(origin, hdrs, min(timeout, 1.5)):
        out["online"] = True
        out["backend"] = "llama-server"
        want_m = str(slot.get("model") or "").strip()
        out["loading"] = [want_m] if want_m else ["model"]
    return out


def get_model_load_state(
    slot: dict | None, model: str = "", *, api_key: str = "", timeout: float = 1.5,
) -> dict[str, Any]:
    """Return {online, available, state ('loaded'|'loading'|'unloaded'|'unknown'), backend}."""
    if not isinstance(slot, dict):
        return {"online": False, "available": False, "state": "unknown", "backend": "unknown"}
    tier, prov = str(slot.get("tier") or "Local").strip(), str(slot.get("provider") or "openai").strip().lower()
    if tier == "Cloud" or prov in ("gemini", "anthropic"):
        return {"online": True, "available": True, "state": "loaded", "backend": "cloud"}
    url = str(slot.get("base_url") or "").strip().rstrip("/")
    want = (model or str(slot.get("model") or "")).strip()
    parsed = urllib.parse.urlparse(url) if url else None
    host = (parsed.hostname or "") if parsed else ""
    if not host or parsed is None:
        return {"online": False, "available": False, "state": "unknown", "backend": "openai"}
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"
    hdrs: dict[str, str] = {"Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        hdrs["Authorization"] = f"Bearer {api_key}"
    if is_ollama_slot(slot):
        return _probe_ollama_load_state(origin, want, hdrs, timeout)

    models_url = url if url.endswith("/models") else f"{url}/models"
    try:
        c_m, r_m = _http_json_request(models_url, headers=hdrs, timeout=timeout)
        if 200 <= c_m < 300 and r_m.strip():
            doc_m = json.loads(r_m)
            items = doc_m.get("data") if isinstance(doc_m, dict) else (doc_m if isinstance(doc_m, list) else [])
            for item in (items if isinstance(items, list) else []):
                if not isinstance(item, dict) or not _model_id_matches(str(item.get("id") or item.get("name") or ""), want):
                    continue
                sv = str(((item.get("status") or {}).get("value") if isinstance(item.get("status"), dict) else "") or "").strip().lower()
                if sv in ("loaded", "loading", "unloaded"):
                    return {"online": True, "available": True, "state": sv, "backend": "llama-server"}
                st_raw = str(item.get("state") or "").strip().lower()
                if st_raw in ("loaded", "loading", "unloaded", "not-loaded"):
                    return {"online": True, "available": True, "state": ("unloaded" if st_raw == "not-loaded" else st_raw), "backend": "lmstudio"}
                if port == 1234 or "lm studio" in str(slot.get("name") or "").lower():
                    try:
                        c0, r0 = _http_json_request(f"{origin}/api/v0/models", headers=hdrs, timeout=min(timeout, 1.0))
                        if 200 <= c0 < 300 and r0.strip():
                            for m0 in (json.loads(r0).get("data") or []):
                                if isinstance(m0, dict) and _model_id_matches(str(m0.get("id") or ""), want):
                                    s0 = str(m0.get("state") or "").strip().lower()
                                    if s0 in ("loaded", "loading", "unloaded", "not-loaded"):
                                        return {"online": True, "available": True, "state": ("unloaded" if s0 == "not-loaded" else s0), "backend": "lmstudio"}
                    except Exception:
                        pass
                if _probe_llama_health_loading(origin, hdrs, timeout):
                    return {"online": True, "available": True, "state": "loading", "backend": "llama-server"}
                return {"online": True, "available": True, "state": "unknown", "backend": "openai"}
            return {"online": True, "available": False, "state": "unknown", "backend": "openai"}
        if c_m == 503 and "loading" in (r_m or "").lower():
            return {"online": True, "available": True, "state": "loading", "backend": "llama-server"}
    except Exception:
        pass
    if _probe_llama_health_loading(origin, hdrs, timeout):
        return {"online": True, "available": True, "state": "loading", "backend": "llama-server"}
    return {"online": False, "available": False, "state": "unknown", "backend": "openai"}


def detect_server_context_window(base_url: str, model: str = "", timeout: float = 1.2) -> int:
    """Detect live context length exposed by Ollama (/api/ps), llama.cpp (/props), or local Jan."""
    url = (base_url or "").strip()
    if not url:
        return 0
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return 0
    origin = f"{parsed.scheme or 'http'}://{host}:{port}"

    if port == 11434 or "ollama" in url.lower():
        live_o, _max_o = get_ollama_model_ctx_meta(url, model, timeout=timeout)
        if live_o > 0:
            return live_o

    try:
        code, raw = _http_json_request(f"{origin}/props", headers={"Accept": "application/json"}, timeout=timeout)
        doc = json.loads(raw) if (200 <= code < 300 and raw.strip()) else None
        if isinstance(doc, dict):
            dgs = doc.get("default_generation_settings") or {}
            n_ctx = int(dgs.get("n_ctx") or doc.get("n_ctx") or 0)
            if n_ctx > 0:
                return n_ctx
    except Exception:
        pass

    if host in ("127.0.0.1", "localhost", "::1"):
        try:
            import hub_portable_llm as pllm
            live_m, _tr = pllm.get_running_model_ctx_meta(port, model_id=model, timeout=timeout)
            if live_m > 0:
                return live_m
        except Exception:
            pass

    if host in ("127.0.0.1", "localhost") and port == 1337:
        return _jan_local_context_window(model)
    return 0


def probe_llm_slot(
    slot: dict,
    web_search_on: bool,
    data_dir: Path | None = None,
    vault_path: Path | None = None,
    deep_check: bool = False,
    verify_inference: bool = True,
) -> tuple[str, str]:
    """Probe an LLM slot: (1) Server+Model online (Red if not), (2) Web Search matches toggle (Amber if wrong), (3) Green if all OK."""
    prov = (slot.get("provider") or "").strip().lower()
    model = (slot.get("model") or "").strip()
    base_url = (slot.get("base_url") or "").strip()
    tier = (slot.get("tier") or "Local").strip()
    slot_num = int(slot.get("slot") or 0)
    enabled = bool(slot.get("enabled", 1))
    is_local = (prov != "gemini") and (tier in ("Local", "LAN") or bool(_LOCAL_URL_RE.match(base_url)))
    if not enabled:
        # Check server reachability AND model availability so offline / model-missing slots show Red/Amber Offline
        if prov == "gemini":
            chost, cport = _cloud_host_port("gemini", base_url)
            if not sb._test_tcp(chost, cport, timeout=1.0):
                return "red", "Offline: Google Gemini unreachable (no internet connection)"
            prof = get_saved_llm_profiles(data_dir)
            key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or "")) or _cline_saved_api_key(prov, data_dir=data_dir)
            if not model:
                return "amber", "Model unavailable: no model configured"
            if not (key or prof.get("has_gemini_key")):
                return "amber", "Model unavailable: missing Gemini API key"
        elif is_local:
            if not base_url:
                return "red", "Offline: Base URL blank"
            parsed = urllib.parse.urlparse(base_url)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if not host or not sb._test_tcp(host, port, timeout=2.0):
                return "red", f"Offline: {_server_friendly_name(host or '127.0.0.1', port)} unreachable"
            if not model:
                return "amber", "Model unavailable: no model configured"
            key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or ""))
            load_st_dis = get_model_load_state(slot, model, api_key=key, timeout=1.5)
            if str((load_st_dis or {}).get("state") or "").strip().lower() == "loading":
                return "amber", "Loading model..."
            if not is_slot_model_changeable(slot)[0]:
                rm_dis = get_running_models_on_server(slot, api_key=key, timeout=2.0)
                if rm_dis.get("loading") and not any(_model_id_matches(m, model) for m in (rm_dis.get("running") or [])):
                    return "amber", f"Loading model ({', '.join(rm_dis['loading'][:2])})..."
                run_dis = list(rm_dis.get("running") or [])
                if not any(_model_id_matches(m, model) for m in run_dis):
                    if run_dis:
                        return "amber", f"LAN running: {', '.join(run_dis)} (configured: {model})"
                    if rm_dis.get("online"):
                        return "amber", f"No model currently running on LAN server (configured: {model})"
                    return "amber", "Loading model..."
            else:
                try:
                    models = fetch_openai_models(base_url, key, timeout=2.0)
                    if not models or not any(_model_id_matches(m, model) for m in models):
                        return "amber", f"Model unavailable: '{model}' not loaded on server"
                except Exception:
                    if sb._test_tcp(host, port, timeout=1.0):
                        return "amber", "Loading model..."
                    return "amber", f"Model unavailable: could not verify '{model}' on server"
        elif base_url:
            parsed = urllib.parse.urlparse(base_url)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if host and not sb._test_tcp(host, port, timeout=1.0):
                return "red", f"Offline: {_server_friendly_name(host, port)} unreachable"
            if not model:
                return "amber", "Model unavailable: no model configured"
        return "gray", "Disabled"
    if not prov:
        return "red", "Offline: Provider not configured"

    live_ctx = 0
    if is_local:
        if not base_url:
            return "red", "Offline: Base URL blank — configure on LLMs tab"
        parsed = urllib.parse.urlparse(base_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not sb._test_tcp(host, port, timeout=2.0):
            return "red", f"Offline: {_server_friendly_name(host, port)} unreachable"
        if not model:
            return "amber", "Model unavailable: set Model ID on LLMs tab"
        key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or ""))
        is_lan_locked = not is_slot_model_changeable(slot)[0]

        # Check live load / running state FIRST so actively loading servers NEVER report Offline/unavailable,
        # and LAN servers NEVER receive a /chat/completions probe that would swap their running model!
        load_st = get_model_load_state(slot, model, api_key=key, timeout=2.0)
        if str((load_st or {}).get("state") or "").strip().lower() == "loading":
            return "amber", "Loading model..."

        if is_lan_locked:
            rm = get_running_models_on_server(slot, api_key=key, timeout=2.5)
            if rm.get("loading") and not any(_model_id_matches(m, model) for m in (rm.get("running") or [])):
                return "amber", f"Loading model ({', '.join(rm['loading'][:2])})..."
            running_lan = list(rm.get("running") or [])
            if not any(_model_id_matches(m, model) for m in running_lan):
                if running_lan:
                    return "amber", f"LAN running: {', '.join(running_lan)} (configured: {model})"
                if rm.get("online"):
                    return "amber", f"No model currently running on LAN server (configured: {model})"
                return "amber", "Loading model..."
        else:
            try:
                models = fetch_openai_models(base_url, key, timeout=2.5)
                if not models or not any(_model_id_matches(m, model) for m in models):
                    load_st2 = get_model_load_state(slot, model, api_key=key, timeout=1.5)
                    if str((load_st2 or {}).get("state") or "").strip().lower() == "loading":
                        return "amber", "Loading model..."
                    return "amber", f"Model unavailable: '{model}' not loaded on server"
            except Exception:
                load_st2 = get_model_load_state(slot, model, api_key=key, timeout=1.5)
                if str((load_st2 or {}).get("state") or "").strip().lower() == "loading":
                    return "amber", "Loading model..."
                if sb._test_tcp(host, port, timeout=1.0):
                    return "amber", "Loading model..."
                return "amber", f"Model unavailable: could not verify '{model}' on server"

        live_ctx = detect_server_context_window(base_url, model, timeout=1.0)
        if slot_num:
            if live_ctx > 0:
                _LIVE_CTX_CACHE[slot_num] = live_ctx
            else:
                _LIVE_CTX_CACHE.pop(slot_num, None)
        cache_k = (int(slot_num or 0), base_url.rstrip("/").lower(), model.lower())
        cached = _LIVE_INFERENCE_CACHE.get(cache_k)
        now_t = time.monotonic()
        need_inf = bool(deep_check) or (
            bool(verify_inference) and (
                cached is None
                or (not cached[0] and (now_t - cached[2]) > 20.0)
            )
        )
        if need_inf:
            ok_inf, inf_msg = _probe_openai_inference(base_url, model, key, timeout=(180.0 if is_local else 15.0))
            if not ok_inf and _TIMEOUT_LOAD_RE.search(str(inf_msg or "")) and not _HARD_OOM_RE.search(str(inf_msg or "")):
                if sb._test_tcp(host, port, timeout=1.0):
                    return "amber", "Loading model (warming up)..."
            _LIVE_INFERENCE_CACHE[cache_k] = (ok_inf, inf_msg, now_t)
            if not ok_inf:
                return "red", f"Model failed to load: {inf_msg}"
        elif cached is not None and not cached[0]:
            return "red", f"Model failed to load: {cached[1]}"
    else:
        prof = get_saved_llm_profiles(data_dir)
        key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or "")) or _cline_saved_api_key(prov, data_dir=data_dir)
        if prov == "gemini":
            chost, cport = _cloud_host_port("gemini", base_url)
            if not sb._test_tcp(chost, cport, timeout=1.5):
                return "red", "Offline: Google Gemini unreachable (no internet connection)"
            if not model:
                return "amber", "Model unavailable: set Gemini Model ID on LLMs tab"
            if not (key or prof.get("has_gemini_key")):
                return "amber", "Model unavailable: missing Gemini API key — enter on LLMs tab"
            cache_k = (int(slot_num or 0), "gemini", model.lower())
            cached = _LIVE_INFERENCE_CACHE.get(cache_k)
            now_t = time.monotonic()
            need_g = bool(deep_check) or (bool(verify_inference) and bool(key) and (cached is None or (not cached[0] and (now_t - cached[2]) > 20.0)))
            if need_g and key:
                ok_g, g_msg = _probe_gemini_live(model, key, timeout=10.0)
                _LIVE_INFERENCE_CACHE[cache_k] = (ok_g, g_msg, now_t)
                if not ok_g:
                    return "red", f"Gemini check failed: {g_msg}"
            elif cached is not None and not cached[0]:
                return "red", f"Gemini check failed: {cached[1]}"
        else:
            if not base_url:
                return "red", "Offline: Cloud Base URL blank — configure on LLMs tab"
            chost, cport = _cloud_host_port(prov, base_url)
            if not chost or not sb._test_tcp(chost, cport, timeout=1.5):
                return "red", f"Offline: Cloud server ({chost or base_url}) unreachable (no internet connection)"
            if not model:
                return "amber", "Model unavailable: set Cloud Model ID on LLMs tab"
            if not (key or prof.get("has_openai_key")):
                return "amber", "Model unavailable: missing Cloud API key — enter on LLMs tab"
            cache_k = (int(slot_num or 0), base_url.rstrip("/").lower(), model.lower())
            cached = _LIVE_INFERENCE_CACHE.get(cache_k)
            now_t = time.monotonic()
            need_c = bool(deep_check) or (bool(verify_inference) and (cached is None or (not cached[0] and (now_t - cached[2]) > 20.0)))
            if need_c:
                ok_inf, inf_msg = _probe_openai_inference(base_url, model, key, timeout=12.0)
                _LIVE_INFERENCE_CACHE[cache_k] = (ok_inf, inf_msg, now_t)
                if not ok_inf:
                    return "red", f"Cloud inference failed: {inf_msg}"
            elif cached is not None and not cached[0]:
                return "red", f"Cloud inference failed: {cached[1]}"
        if slot_num and int(slot.get("context_window") or 0) > 0:
            _LIVE_CTX_CACHE[slot_num] = int(slot["context_window"])

    actual_web = get_web_search_enabled(data_dir)
    if bool(web_search_on) and not actual_web:
        return "amber", "Online, but Web Search is ON while search MCP is disabled"
    if (not bool(web_search_on)) and actual_web:
        return "amber", "Online, but Web Search is OFF while search MCP is still enabled"
    if bool(web_search_on):
        ws_ok, ws_msg = hws.probe_web_search_backend()
        if not ws_ok:
            return "amber", f"Online, but Web Search is ON while no search backend is reachable ({ws_msg})"
    if live_ctx and live_ctx < CLINE_MIN_CONTEXT_TOKENS:
        return (
            "green",
            f"Ready ({prov}/{model}; live ctx {live_ctx:,} — Direct Chat & compact Cline OK; "
            f"Web Search {'ON' if web_search_on else 'OFF'})",
        )
    return "green", f"Ready ({prov}/{model}; Web Search {'ON' if web_search_on else 'OFF'})"


def activate_llm_slot(
    slot: dict,
    data_dir: Path | None = None,
    vault_path: Path | None = None,
) -> dict:
    """Apply a configured LLM slot to Cline config using its DPAPI-stored API key."""
    slot_num = int(slot.get("slot") or 0)
    prov = (slot.get("provider") or "openai").strip().lower()
    model = (slot.get("model") or "").strip()
    base_url = (slot.get("base_url") or "").strip()
    key = get_llm_slot_api_key(slot_num, prov, vault_path=vault_path, server_name=str(slot.get("name") or ""))
    return set_active_llm(
        prov, model, base_url, key,
        int(slot.get("context_window") or 32768),
        int(slot.get("max_tokens") or 16384),
        data_dir=data_dir,
    )


_SOFTWARE_LLM_DEFAULTS: dict[str, dict] = {
    "portable_llm": {
        "name": "Portable LLM (llama-server :11438)",
        "tier": "Local",
        "provider": "openai",
        "base_url": "http://127.0.0.1:11438/v1",
        "model": "",
        "context_window": 32768,
        "max_tokens": 8192,
    },
    "jan": {
        "name": "Local Workstation (Jan)",
        "tier": "Local",
        "provider": "openai",
        "base_url": "http://127.0.0.1:1337/v1",
        "model": "",
        "context_window": 32768,
        "max_tokens": 8192,
    },
    "anythingllm": {
        "name": "AnythingLLM Desktop (:3001)",
        "tier": "Local",
        "provider": "openai",
        "base_url": "http://127.0.0.1:3001/api/v1/openai",
        "model": "",
        "context_window": 32768,
        "max_tokens": 8192,
    },
}


def is_llm_server_active(
    server: dict,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    timeout: float = 2.0,
) -> tuple[bool, str]:
    """Check whether a Local/LAN/Cloud LLM server endpoint is currently active/reachable."""
    prov = (server.get("provider") or "openai").strip().lower()
    base_url = (server.get("base_url") or "").strip()
    sname = str(server.get("name") or "")
    snum = int(server.get("slot") or 0)
    if prov == "gemini":
        key = get_llm_slot_api_key(snum, "gemini", vault_path=vault_path, server_name=sname) or _cline_saved_api_key("gemini", data_dir=data_dir)
        if not key:
            return False, "No API key"
        try:
            with socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=timeout):
                return True, "Cloud API reachable"
        except OSError as ex:
            return False, f"Unreachable ({ex})"
    if not base_url:
        return False, "No Base URL"
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname or ""
    if not host:
        return False, "Invalid Base URL"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, f"Reachable ({host}:{port})"
    except OSError:
        return False, f"Offline ({host}:{port})"


def get_registered_server_api_key(
    server: dict,
    slot_num: int = 0,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
) -> str:
    """Return DPAPI-stored API key for an already-registered LLM server (never for unconfigured Cloud catalog presets)."""
    if server.get("source") == "cloud_catalog" and not server.get("registered"):
        return ""
    sname = str(server.get("name") or "").strip()
    prov = str(server.get("provider") or "openai").strip().lower()
    skey = _server_vault_key(sname)
    if skey:
        val = vault.get_api_key(skey, vault_path=vault_path)
        if val:
            return val
    src_slot = int(server.get("slot") or slot_num or 0)
    if src_slot:
        val = vault.get_api_key(_slot_vault_key(src_slot), vault_path=vault_path)
        if val:
            return val
    if prov == "gemini":
        return vault.get_api_key("gemini", vault_path=vault_path) or _cline_saved_api_key("gemini", data_dir=data_dir)
    return ""


_LOCAL_DISCOVERY_PORTS: tuple[tuple[int, str, str], ...] = (
    (11438, "/v1", "Portable LLM (llama-server :11438)"),
    (1337, "/v1", "Local Workstation (Jan)"),
    (3001, "/api/v1/openai", "AnythingLLM Desktop (:3001)"),
    (11434, "/v1", "Local Ollama (:11434)"),
    (1234, "/v1", "LM Studio (:1234)"),
    (8080, "/v1", "Local llama.cpp (:8080)"),
    (5000, "/v1", "Local OpenAI Server (:5000)"),
)

_LAN_DISCOVERY_PORTS: tuple[tuple[int, str, str], ...] = (
    (11434, "/v1", "Ollama"),
    (11438, "/v1", "llama-server"),
    (1234, "/v1", "LM Studio"),
    (1337, "/v1", "Jan"),
    (8088, "/v1", "llama-server"),
    (3001, "/api/v1/openai", "AnythingLLM"),
    (8000, "/v1", "vLLM"),
)


def _probe_http_llm_endpoint(
    host: str,
    port: int,
    path_prefix: str = "/v1",
    timeout: float = 0.55,
) -> tuple[bool, list[str], str]:
    """Verify host:port actually serves an OpenAI-compatible or Ollama LLM API (rejecting HTML web servers)."""
    import urllib.error
    import urllib.request

    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            pass
    except OSError:
        return False, [], ""

    urls = [f"http://{host}:{int(port)}{path_prefix.rstrip('/')}/models"]
    if int(port) == 11434:
        urls.append(f"http://{host}:{int(port)}/api/tags")

    for url in urls:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "AIDevOpsAgent/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=max(timeout, 0.8)) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                raw = resp.read(65536).decode("utf-8", errors="ignore").strip()
                if raw.lstrip().lower().startswith(("<!doctype", "<html")):
                    continue
                if "json" in ctype or raw.startswith(("{", "[")):
                    doc = json.loads(raw)
                    arr = doc if isinstance(doc, list) else (doc.get("data") or doc.get("models") or [])
                    if isinstance(arr, list) or (isinstance(doc, dict) and ("object" in doc or "models" in doc or "data" in doc)):
                        models = [
                            str((m.get("id") or m.get("name")) if isinstance(m, dict) else m).strip()
                            for m in (arr if isinstance(arr, list) else [])
                            if m
                        ]
                        models = [m for m in models if m]
                        return True, models, f"Active ({len(models)} model(s))"
        except urllib.error.HTTPError as ex:
            if ex.code in (401, 403):
                ctype = (ex.headers.get("Content-Type") or "").lower() if ex.headers else ""
                if "json" in ctype or int(port) in (1337, 3001, 11438, 8088, 1234, 11434):
                    return True, [], f"Active (API key required, HTTP {ex.code})"
        except Exception:
            continue
    return False, [], ""


def _local_ipv4_addrs() -> set[str]:
    ips = {"127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if info and info[4]:
                ips.add(str(info[4][0]))
    except Exception:
        pass
    return ips


def _discover_lan_arp_hosts(extra_hosts: list[str] | None = None, max_hosts: int = 32) -> list[str]:
    """Harvest active private-LAN IPv4 neighbors from OS ARP cache + remembered LAN hosts (fast, zero-admin)."""
    own_ips = _local_ipv4_addrs()
    found: list[str] = []
    seen: set[str] = set()

    def _add_ip(raw_ip: str) -> None:
        s = (raw_ip or "").strip()
        if not s or s in seen or s in own_ips:
            return
        try:
            addr = ipaddress.IPv4Address(s)
        except ValueError:
            return
        if not addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast:
            return
        if int(s.split(".")[-1]) in (0, 255):
            return
        seen.add(s)
        found.append(s)

    for h in (extra_hosts or []):
        _add_ip(h)
    try:
        res = subprocess.run(
            ["arp", "-a"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=2.0, creationflags=_NO_WIN,
        )
        for m in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", res.stdout or ""):
            _add_ip(m)
            if len(found) >= max_hosts:
                break
    except Exception:
        pass
    return found[:max_hosts]


def _friendly_lan_host(ip: str) -> str:
    try:
        host, _, _ = socket.gethostbyaddr(ip)
        short = host.split(".")[0].strip()
        if short and short.lower() != ip.lower():
            return short
    except Exception:
        pass
    return ip


def auto_discover_local_and_lan_llm_servers(
    portable_root: Path | None = None,
    db_path: Path | None = None,
    slots: list[dict] | None = None,
    scan_lan: bool = True,
    tcp_timeout: float = 0.30,
    arp_hosts_fn=None,
    endpoint_prober=None,
) -> list[dict]:
    """Auto-discover active LLM servers running on localhost and on local network (LAN) hosts."""
    import hub_portable_llm as pllm

    root = portable_root or IDE_ROOT
    prober = endpoint_prober or (lambda h, p, pfx: _probe_http_llm_endpoint(h, p, pfx, timeout=tcp_timeout))
    out: list[dict] = []

    local_ports = list(_LOCAL_DISCOVERY_PORTS)
    try:
        man = pllm.load_manifest(root)
        p_port = int(man.get("port") or pllm.DEFAULT_PORT)
        if not any(p == p_port for p, _, _ in local_ports):
            local_ports.insert(0, (p_port, "/v1", f"Portable LLM (llama-server :{p_port})"))
    except Exception:
        pass

    def _check_local(spec: tuple[int, str, str]) -> dict | None:
        port, pfx, label = spec
        ok, models, detail = prober("127.0.0.1", port, pfx)
        if not ok:
            return None
        return {
            "name": label, "tier": "Local", "provider": "openai",
            "base_url": f"http://127.0.0.1:{port}{pfx}", "model": models[0] if models else "",
            "context_window": 32768, "max_tokens": 8192,
            "source": "discovered_local", "registered": False, "active": True,
            "status_detail": detail or f"Discovered localhost:{port}",
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(_check_local, local_ports):
            if res:
                out.append(res)

    if not scan_lan:
        return out

    extra_ips: list[str] = []
    for rec in list(slots or []):
        u = str(rec.get("base_url") or "")
        h = (urllib.parse.urlparse(u).hostname or "").strip() if u else ""
        if h:
            extra_ips.append(h)
    try:
        for rec in db.list_llm_servers(db_path=db_path, active_only=False):
            u = str(rec.get("base_url") or "")
            h = (urllib.parse.urlparse(u).hostname or "").strip() if u else ""
            if h:
                extra_ips.append(h)
    except Exception:
        pass

    lan_ips = arp_hosts_fn() if arp_hosts_fn else _discover_lan_arp_hosts(extra_hosts=extra_ips)
    if not lan_ips:
        return out

    tasks = [(ip, port, pfx, kind) for ip in lan_ips for (port, pfx, kind) in _LAN_DISCOVERY_PORTS]

    def _check_lan(spec: tuple[str, int, str, str]) -> dict | None:
        ip, port, pfx, kind = spec
        ok, models, detail = prober(ip, port, pfx)
        if not ok:
            return None
        host_lbl = _friendly_lan_host(ip)
        return {
            "name": f"{host_lbl} ({kind} :{port})", "tier": "LAN", "provider": "openai",
            "base_url": f"http://{ip}:{port}{pfx}", "model": models[0] if models else "",
            "context_window": 32768, "max_tokens": 16384,
            "source": "discovered_lan", "registered": False, "active": True,
            "status_detail": detail or f"Discovered {ip}:{port}",
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(48, max(8, len(tasks)))) as ex:
        for res in ex.map(_check_lan, tasks):
            if res:
                out.append(res)
    return out


def discover_active_llm_servers(
    portable_root: Path | None = None,
    db_path: Path | None = None,
    slots: list[dict] | None = None,
    probe_live: bool = True,
    software_checker=None,
    server_prober=None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    include_cloud_catalog: bool = True,
    scan_network: bool | None = None,
    network_discoverer=None,
) -> list[dict]:
    """Return deduplicated active/selectable LLM servers the Hub is aware of:
    1. Active Local LLM Servers listed on the Software Tab.
    2. Previously registered LAN & Cloud servers from SQLite llm_servers / llm_slots that are active.
    3. Auto-discovered Localhost & LAN LLM servers.
    4. Popular Cloud LLM Providers from SQLite cloud_llm_providers (manual API key entry).
    """
    import hub_installer as hinst
    import hub_portable_llm as pllm

    root = portable_root or IDE_ROOT
    check_fn = software_checker or hinst.check_item
    probe_fn = server_prober or (lambda srv: is_llm_server_active(srv, vault_path=vault_path, data_dir=data_dir))
    do_scan = (probe_live and software_checker is None and server_prober is None) if scan_network is None else bool(scan_network)
    results: list[dict] = []
    seen_names: set[str] = set()
    seen_endpoints: set[tuple[str, str]] = set()

    def _add(entry: dict, *, dedup_endpoint: bool = True) -> None:
        nm = (entry.get("name") or "").strip()
        if not nm:
            return
        ep = ((entry.get("provider") or "openai").strip().lower(), (entry.get("base_url") or "").strip().rstrip("/").lower())
        if nm.lower() in seen_names or (dedup_endpoint and ep[1] and ep in seen_endpoints):
            return
        seen_names.add(nm.lower())
        if ep[1]:
            seen_endpoints.add(ep)
        results.append(entry)

    try:
        saved_rows = db.list_llm_servers(db_path=db_path, active_only=False)
    except Exception:
        saved_rows = []
    saved_by_ep = {
        ((r.get("provider") or "openai").strip().lower(), (r.get("base_url") or "").strip().rstrip("/").lower()): r
        for r in saved_rows if (r.get("base_url") or "").strip()
    }

    # 1. Active Software Tab Local LLM Servers
    for item in hinst.CATALOG:
        if not item.get("port"):
            continue
        iid = item.get("id", "")
        meta = dict(_SOFTWARE_LLM_DEFAULTS.get(iid, {}))
        if not meta:
            continue
        try:
            state, label = check_fn(item, root)
        except Exception:
            state, label = "missing", ""
        if state != "ok":
            continue
        if iid == "portable_llm":
            try:
                man = pllm.load_manifest(root)
                port = int(man.get("port") or pllm.DEFAULT_PORT)
                meta["name"] = f"Portable LLM (llama-server :{port})"
                meta["base_url"] = f"http://127.0.0.1:{port}/v1"
                meta["model"] = str(man.get("active_alias") or "")
                meta["context_window"] = int(man.get("ctx_size") or 32768)
            except Exception:
                pass
        reg_row = saved_by_ep.get((meta["provider"].lower(), meta["base_url"].rstrip("/").lower()))
        if reg_row and not meta.get("model"):
            meta["model"] = str(reg_row.get("default_model") or "")
        meta["source"] = "software"
        meta["registered"] = bool(reg_row)
        meta["active"] = True
        meta["status_detail"] = label or "Active"
        _add(meta)

    # 2. Previously registered LAN & Cloud servers from SQLite (+ current slots)
    candidates: list[dict] = list(saved_rows)
    for s in (slots or []):
        nm = (s.get("name") or "").strip()
        if nm and (s.get("base_url") or s.get("provider") == "gemini"):
            candidates.append({
                "name": nm,
                "tier": s.get("tier") or "Local",
                "provider": s.get("provider") or "openai",
                "base_url": s.get("base_url") or "",
                "default_model": s.get("model") or "",
                "context_window": int(s.get("context_window") or 32768),
                "max_tokens": int(s.get("max_tokens") or 16384),
                "source": "user",
                "active": 1 if s.get("enabled", 1) else 0,
                "slot": int(s.get("slot") or 0),
            })

    for cand in candidates:
        tier = str(cand.get("tier") or "LAN")
        prov = str(cand.get("provider") or "openai").strip().lower()
        url = str(cand.get("base_url") or "").strip()
        host = (urllib.parse.urlparse(url).hostname or "").strip().lower() if url else ""
        is_loopback = host in ("127.0.0.1", "localhost", "::1")
        if tier == "Local" or is_loopback:
            continue
        if probe_live:
            try:
                ok, detail = probe_fn(cand)
            except Exception as ex:
                ok, detail = False, str(ex)
        else:
            ok, detail = bool(cand.get("active", 1)), "Saved"
        if not ok:
            continue
        _add({
            "name": str(cand.get("name") or "").strip(),
            "tier": "Cloud" if (tier == "Cloud" or prov == "gemini") else "LAN",
            "provider": prov,
            "base_url": url,
            "model": str(cand.get("default_model") or cand.get("model") or "").strip(),
            "context_window": int(cand.get("context_window") or 32768),
            "max_tokens": int(cand.get("max_tokens") or 16384),
            "source": "registered",
            "registered": True,
            "slot": int(cand.get("slot") or 0),
            "active": True,
            "status_detail": detail,
        })

    # 3. Auto-discovered Localhost & LAN LLM servers
    if do_scan:
        try:
            disc = (
                network_discoverer()
                if network_discoverer is not None
                else auto_discover_local_and_lan_llm_servers(portable_root=root, db_path=db_path, slots=slots, scan_lan=True)
            )
        except Exception:
            disc = []
        for d in disc:
            _add(dict(d))

    # 4. Popular Cloud LLM Providers from SQLite cloud_llm_providers (user enters API key manually)
    if include_cloud_catalog:
        try:
            cloud_rows = db.list_cloud_llm_providers(db_path=db_path, enabled_only=True)
        except Exception:
            cloud_rows = []
        for cp in cloud_rows:
            _add({
                "name": str(cp.get("name") or "").strip(),
                "tier": "Cloud",
                "provider": str(cp.get("provider") or "openai").strip().lower(),
                "base_url": str(cp.get("base_url") or "").strip(),
                "model": str(cp.get("default_model") or "").strip(),
                "context_window": int(cp.get("context_window") or 128000),
                "max_tokens": int(cp.get("max_tokens") or 16384),
                "api_key_url": str(cp.get("api_key_url") or "").strip(),
                "source": "cloud_catalog",
                "registered": False,
                "requires_manual_key": True,
                "active": True,
                "status_detail": "Cloud provider (enter API key)",
                "sort_order": int(cp.get("sort_order") or 100),
            }, dedup_endpoint=False)

    order = {"software": 0, "discovered_local": 1, "registered": 2, "discovered_lan": 3, "cloud_catalog": 4}
    tier_ord = {"Local": 0, "LAN": 1, "Cloud": 2}
    results.sort(key=lambda x: (
        order.get(x.get("source", "registered"), 9),
        tier_ord.get(x.get("tier", "LAN"), 9),
        int(x.get("sort_order", 100)),
        (x.get("name") or "").lower(),
    ))
    return results


_SENSITIVE_PROMPT_RE = re.compile(
    r"(?i)\b(password|passwd|secret|credential|api[_-]?key|private\s+key|dpapi|/etc/shadow|secrets\.json|vault\.dpapi|token)\b"
)
_COMPLEX_PROMPT_RE = re.compile(
    r"(?i)\b(architect|redesign|refactor\s+all|multi[- ]?file|migration|comprehensive|security\s+audit|root\s+cause\s+across|build\s+from\s+scratch)\b"
)
_MEDIUM_PROMPT_RE = re.compile(
    r"(?i)\b(debug|troubleshoot|diagnos|script|powershell|python|sql|wordpress|vba|dotnet|c#|test\s+suite|implement|fix\s+bug)\b"
)
_GREETING_ONLY_RE = re.compile(
    r"(?i)^\s*(hi|hello|hey|yo|hiya|howdy|good\s+(morning|afternoon|evening|day)|thanks|thank\s+you|cheers|ok|okay|ping|test|how\s+are\s+you\??)\s*[!.?]*\s*$"
)
_CONCEPTUAL_Q_RE = re.compile(
    r"(?i)^\s*(what\s+(is|are|does|do|was|were)|explain|define|describe|why\s+(is|are|does|do)|how\s+does|tell\s+me\s+(about|a)|summarize\s+what)\b"
)
_SHELL_CMD_RE = re.compile(
    r"(?i)(?:^|\b)(pwd|ls|dir|cd|cat|head|tail|grep|findstr|whoami|hostname|uname|ipconfig|ifconfig|ping|nslookup|netstat|df|du|tree|which|where|git\s+\w+|get-location|get-childitem|get-process|get-service|test-connection|env|stat|wc)(?:\b|$)"
)
_ACTION_VERB_RE = re.compile(
    r"(?i)\b(run|execute|exec|list\s+(files|dir|directory|folder|folders|processes|services)|show\s+(files|dir|directory|folder|current|working|my|the\s+files)|check\s+(the|my|this|current|disk|status|logs|port|ports|service|services|files)|inspect|read\s+(the|this|file)|open\s+(the|this|file)|scan|search\s+(the|this|in|for|files)|create|write|edit|update|modify|fix|debug|refactor|install|uninstall|start|stop|restart|connect|disconnect|login|log\s+in|sign\s+in|trigger\s+login|login\s+prompt|authenticate|deploy|build|compile|verify|audit|backup|copy|move|rename|delete|remove|clean|plan\s+(how|the|a|steps|to)|working\s+directory|current\s+directory|directory\s+listing|folder\s+contents)\b"
)
_FILE_OR_PATH_RE = re.compile(
    r"(?i)(?:[a-z]:\\|\./|~/|/\w+/|\b[\w.-]+\.(?:py|ps1|bat|cmd|sh|md|json|toml|yml|yaml|sql|js|cjs|ts|php|html|css|cs|vb|txt|log|csv)\b)"
)


def classify_prompt_intent(prompt: str) -> tuple[bool, str]:
    """Classify whether a Console prompt contains an actionable task (True -> Cline) or is conversational (False -> LLM reply)."""
    text = (prompt or "").strip()
    if not text:
        return False, "empty"
    if _GREETING_ONLY_RE.match(text):
        return False, "greeting/conversational"
    has_action = bool(_ACTION_VERB_RE.search(text))
    has_cmd = bool(_SHELL_CMD_RE.search(text))
    has_path = bool(_FILE_OR_PATH_RE.search(text))
    # Conceptual questions (e.g. 'What is DNS?' or 'Explain what pwd does') stay conversational unless asking to run/inspect
    if _CONCEPTUAL_Q_RE.match(text) and not has_action and not has_path:
        return False, "conceptual question (no actionable task)"
    if has_action:
        return True, "actionable task verb"
    if has_cmd:
        return True, "shell/OS command"
    if has_path:
        return True, "workspace/file path reference"
    return False, "conversational (no actionable task)"


def format_llm_response_caption(
    agent_name: str,
    slot: dict | None = None,
    llm: dict | None = None,
    *,
    is_actionable: bool = False,
    mode: str = "Act",
) -> str:
    """Format a clear Response panel caption naming the exact LLM (and Cline mode for actionable tasks)."""
    llm_info = llm or {}
    model = str((slot or {}).get("model") or llm_info.get("model") or "unknown").strip()
    prov = str((slot or {}).get("provider") or llm_info.get("provider") or "LLM").strip()
    if slot and slot.get("slot"):
        snum = int(slot["slot"])
        sname = str(slot.get("name") or f"LLM {snum}").strip()
        llm_ref = f"LLM {snum} — {sname} [{model}]"
    else:
        llm_ref = f"LLM [{prov} / {model}]"
    if not is_actionable:
        return f"Response from {llm_ref}:"
    ag = (agent_name or "Cline").strip()
    m = (mode or "Act").strip()
    return f"{ag} ({m} Mode) — {llm_ref}:"


def extract_cline_tool_action(ev: dict) -> str:
    """Extract a concise, sanitized human-readable action entry from a Cline JSON agent_event."""
    if not isinstance(ev, dict):
        return ""
    et = str(ev.get("type") or "").lower()
    if "tool" not in et:
        return ""
    if any(k in et for k in ("end", "result", "delta", "chunk", "progress")):
        return ""
    tool = str(ev.get("toolName") or ev.get("name") or ev.get("tool") or "").strip()
    if not tool:
        return ""
    inp = ev.get("input") or ev.get("args") or ev.get("arguments") or ev.get("params") or {}
    detail = ""
    if isinstance(inp, dict):
        for k in ("command", "cmd", "path", "file_path", "directory", "pattern", "query", "url"):
            val = inp.get(k)
            if val:
                detail = str(val).strip()
                break
    elif isinstance(inp, str) and inp.strip():
        detail = inp.strip()
    raw = f"{tool}: {detail[:120]}" if detail else tool
    return hlog.sanitize_text(raw)


def format_cline_action_response(
    final_text: str,
    actions_taken: list[str] | None = None,
    mode: str = "Act",
) -> str:
    """Ensure Cline actionable responses clearly present Actions Planned or Actions Taken alongside output."""
    body = (final_text or "").strip()
    acts = [a.strip() for a in (actions_taken or []) if a and a.strip()]
    has_actions_hdr = bool(re.search(r"(?i)(actions?\s+(planned|taken)|planned\s+actions?)", body))
    if acts and not has_actions_hdr:
        bullets = "\n".join(f"- {a}" for a in acts)
        hdr = "Actions Taken:"
        return f"{hdr}\n{bullets}\n\n{body}" if body else f"{hdr}\n{bullets}"
    if not has_actions_hdr:
        hdr = "Actions Planned:" if (mode or "").strip().lower() == "plan" else "Actions Planned / Taken:"
        return f"{hdr}\n{body}" if body else f"{hdr}\n- Completed."
    return body


def _local_classifier_pick(slot: dict, prompt: str, vault_path: Path | None = None) -> str:
    """Optional fast single-token semantic tie-breaker via Slot 1 Local model (1.5s timeout)."""
    import urllib.request

    base_url = (slot.get("base_url") or "").strip().rstrip("/")
    model = (slot.get("model") or "").strip()
    if not base_url or not model:
        return ""
    payload = json.dumps({
        "model": model,
        "max_tokens": 4,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Classify task complexity for LLM routing. Reply ONLY one word: "
                    "LOCAL (simple/short), LAN (medium coding/sysadmin), or CLOUD (large/complex architecture)."
                ),
            },
            {"role": "user", "content": prompt[:600]},
        ],
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    key = get_llm_slot_api_key(int(slot.get("slot") or 1), slot.get("provider", "openai"), vault_path=vault_path)
    if key and key.lower() != "none":
        headers["Authorization"] = f"Bearer {key}"
    try:
        code, raw = _http_json_request(f"{base_url}/chat/completions", payload=json.loads(payload.decode("utf-8")), headers=headers, timeout=1.5)
        if 200 <= code < 300:
            doc = json.loads(raw)
            txt = str((((doc.get("choices") or [{}])[0].get("message") or {}).get("content") or "")).strip().upper()
            for tok in ("LOCAL", "LAN", "CLOUD"):
                if tok in txt:
                    return tok
    except Exception:
        pass
    return ""


def _effective_slot_context(slot: dict, live_ctx_map: dict[int, int] | None = None) -> int:
    snum = int(slot.get("slot") or 0)
    if live_ctx_map is not None and snum in live_ctx_map and int(live_ctx_map[snum] or 0) > 0:
        return int(live_ctx_map[snum])
    if live_ctx_map is None and snum in _LIVE_CTX_CACHE and int(_LIVE_CTX_CACHE[snum] or 0) > 0:
        return int(_LIVE_CTX_CACHE[snum])
    return int(slot.get("context_window") or 0)


def select_auto_llm(
    prompt: str,
    slots: list[dict],
    slot_states: dict[int, tuple[str, str]],
    allow_local_classifier: bool = True,
    vault_path: Path | None = None,
    min_context_tokens: int = 0,
    live_ctx_map: dict[int, int] | None = None,
) -> tuple[dict | None, str]:
    """Built-in Hybrid Router: privacy guard -> online health -> context fit -> complexity rules -> optional Slot 1 tie-breaker."""
    text = (prompt or "").strip()
    ready = [
        s for s in sorted(slots, key=lambda x: int(x.get("slot") or 0))
        if s.get("enabled", 1) and (s.get("model") or "").strip()
        and (slot_states.get(int(s["slot"]), ("red", ""))[0] == "green")
    ]
    if not ready:
        amber = [s for s in slots if slot_states.get(int(s.get("slot") or 0), ("red", ""))[0] == "amber"]
        if amber:
            return None, "Auto Select blocked: online LLM has Web Search mismatch (Amber) — check Web Search toggle or LLMs tab."
        return None, "Auto Select blocked: no configured LLM slot is Green/online — check the LLMs tab."

    # Context-window filter: only skip slots whose effective context genuinely cannot fit this request
    ctx_note = ""
    if min_context_tokens > 0:
        is_sens = bool(_SENSITIVE_PROMPT_RE.search(text))
        eligible = [s for s in ready if not (is_sens and s.get("tier") == "Cloud")]
        fitting = [s for s in eligible if _effective_slot_context(s, live_ctx_map) >= min_context_tokens]
        if fitting and len(fitting) < len(eligible):
            ready = fitting
            ctx_note = f" (escalated: request ~{min_context_tokens:,} tok)"

    by_tier: dict[str, list[dict]] = {"Local": [], "LAN": [], "Cloud": []}
    for s in ready:
        t = s.get("tier") if s.get("tier") in by_tier else "Local"
        by_tier[t].append(s)

    if _SENSITIVE_PROMPT_RE.search(text):
        for t in ("Local", "LAN"):
            if by_tier[t]:
                pick = by_tier[t][0]
                return pick, f"Auto Select -> {pick['name']} ({t}): sensitive prompt kept local/private{ctx_note}"
        return None, "Auto Select blocked: sensitive prompt cannot auto-route to Cloud while Local/LAN LLMs are offline."

    n = len(text)
    if n >= 24000 or _COMPLEX_PROMPT_RE.search(text):
        pref = ("Cloud", "LAN", "Local")
        why = "complex/long task"
    elif n >= 240 or _MEDIUM_PROMPT_RE.search(text):
        pref = ("LAN", "Local", "Cloud")
        why = "coding/diagnostics task"
    else:
        pref = ("Local", "LAN", "Cloud")
        why = "fast local task"

    if allow_local_classifier and 180 <= n < 1400 and by_tier["Local"] and len(ready) > 1:
        verdict = _local_classifier_pick(by_tier["Local"][0], text, vault_path=vault_path)
        if verdict == "LOCAL" and by_tier["Local"]:
            pref, why = ("Local", "LAN", "Cloud"), "local classifier -> Local"
        elif verdict == "LAN" and by_tier["LAN"]:
            pref, why = ("LAN", "Local", "Cloud"), "local classifier -> LAN"
        elif verdict == "CLOUD" and by_tier["Cloud"]:
            pref, why = ("Cloud", "LAN", "Local"), "local classifier -> Cloud"

    for t in pref:
        if by_tier[t]:
            pick = by_tier[t][0]
            return pick, f"Auto Select -> {pick['name']} ({t} / {pick['model']}): {why}{ctx_note}"
    pick = ready[0]
    return pick, f"Auto Select -> {pick['name']} ({pick.get('tier', 'Local')}){ctx_note}"


def _call_llm_diagnostician(
    slot: dict, prompt: str, api_key: str = "", timeout: float = 20.0,
) -> tuple[bool, str]:
    """Send a short sanitized diagnostic prompt directly to an online LLM slot (never spawns cline.cmd)."""
    import urllib.request

    prov = (slot.get("provider") or "openai").strip().lower()
    model = (slot.get("model") or "").strip()
    base_url = (slot.get("base_url") or "").strip().rstrip("/")
    sys_msg = (
        "You are an AI DevOps diagnostics assistant. Given a sanitized error from a desktop LLM Hub, "
        "respond in 3 concise bullet points: (1) Likely root cause, (2) Why it happened, (3) Immediate fix."
    )
    if prov == "gemini":
        node = shutil.which("node")
        if not node or not api_key:
            return False, "Node.js or Gemini API key unavailable"
        env = os.environ.copy()
        env["HUB_D_URL"] = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        env["HUB_D_KEY"] = api_key
        env["HUB_D_BODY"] = json.dumps({
            "contents": [{"role": "user", "parts": [{"text": f"{sys_msg}\n\n{prompt}"}]}],
            "generationConfig": {"maxOutputTokens": 2048, "temperature": 0.2},
        })
        script = (
            "fetch(process.env.HUB_D_URL + '?key=' + encodeURIComponent(process.env.HUB_D_KEY), "
            "{method:'POST',headers:{'Content-Type':'application/json'},body:process.env.HUB_D_BODY})"
            ".then(async r => { const j = await r.json(); if (!r.ok) { console.error(JSON.stringify(j).slice(0,220)); process.exit(2); } "
            "const c = (j.candidates||[])[0]||{}; const parts = (c.content&&c.content.parts)||[]; "
            "const txt = parts.filter(p => !p.thought).map(p => p.text||'').join('').trim(); "
            "if (!txt) { console.error('Empty Gemini reply (finishReason=' + (c.finishReason||'unknown') + ')'); process.exit(4); } "
            "console.log(txt); }).catch(e => { console.error(String(e)); process.exit(3); });"
        )
        try:
            res = subprocess.run(
                [node, "-e", script], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, env=env, creationflags=_NO_WIN,
            )
            if res.returncode == 0 and res.stdout.strip():
                return True, res.stdout.strip()[:1400]
            err_txt = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
            return False, (err_txt[:220] if err_txt else f"Gemini exit {res.returncode}")
        except Exception as ex:
            return False, str(ex)[:220]

    if not base_url or not model:
        return False, "Missing base URL or model"
    eff_timeout = min(timeout, 12.0) if slot.get("tier") in ("Local", "LAN") else timeout
    payload = json.dumps({
        "model": model,
        "max_tokens": 1024,
        "temperature": 0.2,
        "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}],
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key and api_key.lower() != "none":
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        code, raw = _http_json_request(f"{base_url}/chat/completions", payload=json.loads(payload.decode("utf-8")), headers=headers, timeout=eff_timeout)
        if not (200 <= code < 300):
            return False, f"HTTP {code}: {raw.strip()[:180]}"
        doc = json.loads(raw)
        msg_obj = ((doc.get("choices") or [{}])[0].get("message") or {})
        txt = (msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
        return (bool(txt), txt[:1400] if txt else "Empty model reply")
    except Exception as ex:
        return False, str(ex)[:220]


def diagnose_error_with_available_llms(
    error_text: str,
    failed_slot_num: int | None,
    slots: list[dict],
    slot_states: dict[int, tuple[str, str]],
    context_info: dict | None = None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    llm_caller=None,
) -> dict:
    """Sanitize an error, pick a healthy available LLM (respecting privacy guardrail), and return a diagnosis."""
    raw_err = str(error_text or "").strip()
    is_sensitive = bool(_SENSITIVE_PROMPT_RE.search(raw_err))
    clean_err = hlog.sanitize_text(raw_err)
    clean_ctx = hlog.sanitize_value(context_info or {})

    # Non-sensitive errors prefer fast Cloud first (avoids 15-25s cold LAN loads); sensitive errors stay Local/LAN only
    tier_rank = {"Local": 0, "LAN": 1, "Cloud": 2} if is_sensitive else {"Cloud": 0, "Local": 1, "LAN": 2}
    candidates: list[dict] = []
    for s in sorted(
        slots,
        key=lambda x: (int(x["slot"]) == (failed_slot_num or -1), tier_rank.get(x.get("tier", "Local"), 9), int(x["slot"])),
    ):
        if not s.get("enabled", 1) or not (s.get("model") or "").strip():
            continue
        snum = int(s["slot"])
        st_col = (slot_states.get(snum) or ("red", ""))[0]
        if st_col not in ("green", "amber"):
            continue
        if is_sensitive and s.get("tier") == "Cloud":
            continue
        candidates.append(s)

    if not candidates:
        why = (
            "Privacy guardrail blocked Cloud diagnosis for a credential-bearing error (no Local/LAN LLM online)."
            if is_sensitive else "No healthy online LLM is currently available for auto-diagnosis."
        )
        return {"ok": False, "slot": None, "name": "", "model": "", "tier": "", "diagnosis": "", "reason": why}

    prompt = (
        f"Error encountered in Dev & SysAdmin Hub:\n{clean_err[:900]}\n\n"
        f"Context (sanitized): {json.dumps(clean_ctx, ensure_ascii=True)[:500]}"
    )
    caller = llm_caller or _call_llm_diagnostician
    errs: list[str] = []
    for cand in candidates:
        snum = int(cand["slot"])
        prov = (cand.get("provider") or "openai").strip().lower()
        key = get_llm_slot_api_key(snum, prov, vault_path=vault_path) or _cline_saved_api_key(prov, data_dir=data_dir)
        ok, reply = caller(cand, prompt, key)
        if ok and reply:
            return {
                "ok": True,
                "slot": snum,
                "name": cand.get("name") or f"LLM {snum}",
                "model": cand.get("model") or "",
                "tier": cand.get("tier") or "Local",
                "diagnosis": hlog.sanitize_text(reply),
                "reason": "ok",
            }
        errs.append(f"LLM {snum}: {(reply or 'empty response').strip()[:90]}")
    detail = "; ".join(errs) if errs else "no response from candidate LLMs"
    return {"ok": False, "slot": None, "name": "", "model": "", "tier": "", "diagnosis": "", "reason": f"Diagnosis attempt failed ({detail})"}


def cleanup_stale_gemini_relay(data_dir: Path | None = None) -> bool:
    return gr.cleanup_stale_relay_urls(data_dir=data_dir)


def sync_gemini_relay(llm: dict | None = None, data_dir: Path | None = None) -> str:
    """Ensure loopback HTTPS relay is active when Gemini is selected; clear otherwise."""
    active = get_active_llm(data_dir) if llm is None else llm
    if active.get("provider") == "gemini":
        return gr.ensure_gemini_relay(data_dir=data_dir)
    gr.apply_gemini_base_url(None, data_dir=data_dir)
    return ""


def stop_gemini_relay(data_dir: Path | None = None) -> None:
    gr.stop_gemini_relay(data_dir=data_dir)


def cline_cli_provider_id(llm: dict | None = None) -> str:
    """Map globalState provider name to Cline CLI `-P/--provider` identifier."""
    active = get_active_llm() if llm is None else llm
    prov = (active.get("provider") or "").strip().lower()
    if prov == "openai":
        return "openai-compatible"
    return prov


def build_llm_handoff_preamble(
    turns: list[tuple[str, str]],
    prev_llm: str,
    new_llm: str,
    max_turns: int = 12,
    max_chars: int = 8000,
) -> str:
    """Compact conversation handoff so a newly selected LLM continues where the previous LLM finished."""
    recent = turns[-max_turns:] if turns else []
    if not recent:
        return ""
    lines = [
        f"[LLM Switch Handoff: Continuing previous conversation from {prev_llm or 'previous LLM'} on {new_llm}.]",
        "Recent conversation history (pick up directly from where the previous assistant finished):",
    ]
    used = sum(len(x) for x in lines)
    for role, text in recent:
        who = "User" if role == "user" else "Assistant"
        snippet = text.strip()
        if len(snippet) > 1200:
            snippet = snippet[:1180] + " ...[truncated]"
        entry = f"  {who}: {snippet}"
        if used + len(entry) > max_chars:
            break
        lines.append(entry)
        used += len(entry)
    lines.append("[End of handoff history]")
    return "\n".join(lines)


def format_cli_error(raw: str, llm: dict | None = None) -> str:
    """Turn raw CLI/Bun/network errors into concise, user-friendly guidance."""
    active = llm or get_active_llm()
    prov = active.get("provider", "LLM")
    model = active.get("model", "")
    url = active.get("base_url", "")
    text = (raw or "").strip()
    low = text.lower()

    ov = parse_context_overflow_error(text)
    if ov is not None:
        req_tok, avail_tok = ov
        if req_tok and avail_tok:
            return (
                f"Context limit exceeded on {prov}/{model}: request needed {req_tok:,} tokens, "
                f"but the server only allows {avail_tok:,} tokens. "
                "Fix: (1) Increase the server's context length to >=32,768 (Jan: Settings -> Engines -> llama.cpp -> Context Per Slot; "
                "Ollama: OLLAMA_CONTEXT_LENGTH=32768), (2) switch Agent to 'Direct Chat' for fast 8k-friendly chat, "
                "or (3) select a larger-context LLM slot (e.g., Cloud Gemini or Portable 32k LLM)."
            )
        return (
            f"Context limit exceeded on {prov}/{model}. "
            "Click 'Clear Cline', increase the server's context window to >=32,768, or switch to 'Chat UI'."
        )

    if "requires a prompt argument or piped stdin" in low:
        return (
            "Cline CLI did not receive the prompt text (in Cline CLI v3.0.76, combining --id with --json or splitting arguments via cmd.exe triggers this error). "
            "Retry Send, or switch Agent to 'Direct Chat'."
        )

    if "unknown command or unquoted prompt" in low:
        return (
            "Cline CLI rejected a single-word prompt argument. Retry Send (the Hub wraps short prompts automatically) or switch Agent to 'Direct Chat'."
        )

    if any(k in low for k in ("econnrefused", "failed to connect", "unable to connect", "is offline", "not running")):
        if url:
            parsed = urllib.parse.urlparse(url)
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            label = _server_friendly_name(host, port)
        else:
            label = f"{prov}/{model}"
        return f"Cannot connect to {label}. Verify the server is online and listening, or click 'Switch LLM' on the Console tab."

    if any(k in low for k in ("econnreset", "socket connection was closed")):
        return (
            f"Connection to {prov}/{model} was reset by the network or security software. "
            "Check internet connectivity, click 'Send' to retry, or use 'Switch LLM' on the Console tab to choose another server."
        )

    if any(k in low for k in ("401", "403", "api_key_invalid", "invalid api key", "unauthorized")):
        return f"Authentication failed for {prov}/{model}. Click 'Switch LLM' on the Console tab to check your API key."

    if any(k in low for k in ("429", "resource_exhausted", "rate limit", "quota")):
        return f"Rate limit or quota reached on {prov}/{model}. Wait a moment or click 'Switch LLM' on the Console tab to pick another model."

    if any(k in low for k in ("etimedout", "timed out", "timeout")):
        return f"Request to {prov}/{model} timed out. Verify the server is responsive or click 'Switch LLM' on the Console tab."

    # Strip noisy internal Bun/Node stack frames while preserving the primary message
    clean_lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("at ")]
    summary = clean_lines[0] if clean_lines else f"{prov}/{model} request failed."
    return summary[:320]


def get_installed_agents(portable_root: Path | None = None) -> list[str]:
    """Return strictly bundled portable Cline (if present) + Direct Chat; ignores external system/IDE agents."""
    avail: list[str] = []
    if portable_root is not None:
        root = Path(portable_root)
        cline_home = _hp.get_portable_cline_home(root)
        has_cline = any(
            (cline_home / rel).is_file()
            for rel in ("cline.cmd", r"node_modules\.bin\cline.cmd", "node_modules/.bin/cline")
        )
    else:
        has_cline = bool(find_agent_cli("Cline"))
    if has_cline:
        avail.append("Cline")
    avail.append("Direct Chat")
    return avail


def build_direct_chat_system_prompt(
    platform: str,
    local_dir: str,
    project_name: str = "",
    task_name: str = "",
) -> str:
    """Build a compact (~100-token) system prompt for Direct Chat so 8k-context local models run fast."""
    parts = [
        "You are a concise, accurate AI DevOps & coding assistant running inside the AI Primer Agent Hub.",
        f"Platform: {platform or 'General'}",
    ]
    if project_name:
        parts.append(f"Project: {project_name}")
    if task_name:
        parts.append(f"Task: {task_name}")
    if local_dir:
        parts.append(f"Workspace Folder: {local_dir}")
    parts.append("Answer clearly and directly. Do not claim to have edited files or executed commands unless the user ran them.")
    return "\n".join(parts)


def build_cline_compact_system_prompt(
    platform: str,
    local_dir: str,
    project_name: str = "",
    task_name: str = "",
    mode: str = "Act",
) -> str:
    """Compact system prompt override (-s) so Cline CLI fits inside 8,192-token local/LAN servers (~3.3k vs ~15k tokens)."""
    is_plan = (mode or "Act").strip().lower() == "plan"
    action_rule = (
        "You are in Plan Mode: respond concisely with an 'Actions Planned:' bullet list describing exact steps/commands to run."
        if is_plan
        else "Respond concisely with 'Actions Taken:' (or 'Actions Planned:' if user approval/login is required) followed by the result."
    )
    parts = [
        f"You are a concise AI DevOps coding agent. {action_rule}",
        f"Platform: {platform or 'General'}",
    ]
    if project_name:
        parts.append(f"Project: {project_name}")
    if task_name:
        parts.append(f"Task: {task_name}")
    if local_dir:
        parts.append(f"Working Directory: {local_dir}")
    return " | ".join(parts)


def _trim_direct_chat_messages(
    system_prompt: str,
    history: list[tuple[str, str]],
    user_prompt: str,
    context_window: int = 8192,
    reserve_output_tokens: int = 1024,
) -> list[dict]:
    """Build OpenAI-style messages list trimmed to fit safely inside the active model's context window."""
    ctx = max(2048, int(context_window or 8192))
    budget_chars = max(1500, int((ctx - min(reserve_output_tokens, ctx // 3)) * 3))
    sys_txt = (system_prompt or "").strip()
    usr_txt = (user_prompt or "").strip()
    used = len(sys_txt) + len(usr_txt) + 200

    kept: list[dict] = []
    for role, content in reversed(history or []):
        r = "assistant" if role == "assistant" else "user"
        txt = (content or "").strip()
        if not txt:
            continue
        if len(txt) > 3000:
            txt = txt[:2980] + " ...[truncated]"
        if used + len(txt) + 32 > budget_chars:
            break
        kept.append({"role": r, "content": txt})
        used += len(txt) + 32
    kept.reverse()

    msgs: list[dict] = []
    if sys_txt:
        msgs.append({"role": "system", "content": sys_txt})
    msgs.extend(kept)
    msgs.append({"role": "user", "content": usr_txt})
    return msgs


def _strip_empty_think_tags(text: str) -> str:
    """Remove leading reasoning <think>...</think> blocks only when visible answer text follows."""
    s = (text or "").strip()
    if "<think>" in s and "</think>" in s:
        after = re.sub(r"<think>.*?</think>", "", s, flags=re.S).strip()
        if after:
            return after
    return s


def _direct_chat_gemini(
    model: str,
    msgs: list[dict],
    system_prompt: str,
    api_key: str,
    max_tokens: int,
    timeout: float,
    cancel_event=None,
) -> tuple[bool, str, dict]:
    """Direct Gemini chat via hidden node.exe fetch() (bypasses Kaspersky Python TLS issues)."""
    node = shutil.which("node")
    if not node:
        return False, "Node.js is required for Gemini Direct Chat.", {}
    if not api_key:
        return False, "Missing Gemini API key — configure it on the LLMs tab.", {}
    contents = [
        {"role": ("model" if m["role"] == "assistant" else "user"), "parts": [{"text": m["content"]}]}
        for m in msgs if m["role"] != "system"
    ]
    body: dict = {"contents": contents, "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4}}
    if system_prompt.strip():
        body["systemInstruction"] = {"parts": [{"text": system_prompt.strip()}]}
    env = os.environ.copy()
    env["HUB_DC_URL"] = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    env["HUB_DC_KEY"] = api_key
    env["HUB_DC_MS"] = str(max(1000, int(float(timeout or 30.0) * 1000)))
    script = (
        "const chunks=[]; process.stdin.on('data',c=>chunks.push(c)); process.stdin.on('end',()=>{"
        "const body=Buffer.concat(chunks).toString('utf8');"
        "const ms=parseInt(process.env.HUB_DC_MS||'30000',10)||30000;"
        "fetch(process.env.HUB_DC_URL + '?key=' + encodeURIComponent(process.env.HUB_DC_KEY), "
        "{method:'POST',headers:{'Content-Type':'application/json'},body,signal:AbortSignal.timeout(ms)})"
        ".then(async r => { const t = await r.text(); if (!r.ok) { console.error('HTTP ' + r.status + ': ' + t.slice(0,400)); process.exit(2); } "
        "const j = JSON.parse(t); const c = (j.candidates||[])[0]||{}; const parts = (c.content&&c.content.parts)||[]; "
        "const txt = parts.filter(p => !p.thought).map(p => p.text||'').join('').trim(); "
        "if (!txt) { console.error('Empty Gemini reply (finishReason=' + (c.finishReason||'unknown') + ')'); process.exit(4); } "
        "process.stdout.write(txt); }).catch(e => { console.error(String(e)); process.exit(3); });});"
    )
    t0 = time.monotonic()
    proc = None
    try:
        proc = subprocess.Popen(
            [node, "-e", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=env, creationflags=_NO_WIN,
        )
        out, err = proc.communicate(json.dumps(body), timeout=timeout)
        dur_ms = int((time.monotonic() - t0) * 1000)
        if cancel_event is not None and cancel_event.is_set():
            return False, "Cancelled by user.", {"duration_ms": dur_ms}
        if proc.returncode == 0 and out.strip():
            return True, out.strip(), {"duration_ms": dur_ms, "provider": "gemini", "model": model}
        return False, (err or out or f"Gemini exit {proc.returncode}").strip(), {"duration_ms": dur_ms}
    except subprocess.TimeoutExpired:
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
        return False, f"Gemini request timed out after {timeout:.0f}s.", {"duration_ms": int((time.monotonic() - t0) * 1000)}
    except Exception as ex:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        return False, str(ex), {}


def send_direct_chat_message(
    llm: dict,
    prompt: str,
    history: list[tuple[str, str]] | None = None,
    system_prompt: str = "",
    api_key: str = "",
    context_window: int = 8192,
    max_tokens: int = 2048,
    timeout: float = 120.0,
    on_status=None,
    cancel_event=None,
    slot_num: int | None = None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
    web_search_enabled: bool = False,
) -> tuple[bool, str, dict]:
    """Send a compact direct HTTP chat request (OpenAI-compatible or Gemini) without Cline's ~15k agent harness."""
    prov = (llm.get("provider") or "openai").strip().lower()
    model = (llm.get("model") or "").strip()
    base_url = (llm.get("base_url") or "").strip().rstrip("/")
    if not model:
        return False, "No model configured for the selected LLM slot.", {}

    eff_key = (api_key or "").strip()
    if not eff_key:
        if slot_num is not None:
            eff_key = get_llm_slot_api_key(int(slot_num), prov, vault_path=vault_path)
        if not eff_key:
            eff_key = _cline_saved_api_key(prov, data_dir=data_dir)

    ws_meta: dict = {"enabled": bool(web_search_enabled), "provider": "", "count": 0}
    eff_prompt = prompt
    if web_search_enabled:
        if on_status:
            on_status("Web Search ON — searching live sources...")
        sres = hws.search_web(prompt, max_results=4, timeout=7.0)
        ws_meta["provider"] = str(sres.get("provider") or "")
        ws_meta["count"] = len(sres.get("results") or [])
        ws_meta["detail"] = str(sres.get("detail") or "")
        if sres.get("ok") and sres.get("results"):
            ws_block = hws.format_search_results_for_llm(sres, prompt)
            eff_prompt = f"{ws_block}\n\nUser Request:\n{prompt}"

    eff_ctx = int(context_window or 8192)
    if slot_num is not None and get_live_slot_context(int(slot_num)) > 0:
        eff_ctx = min(eff_ctx, get_live_slot_context(int(slot_num)))
    eff_max_tok = max(256, min(int(max_tokens or 2048), max(512, eff_ctx // 2)))
    msgs = _trim_direct_chat_messages(system_prompt, history or [], eff_prompt, context_window=eff_ctx, reserve_output_tokens=eff_max_tok)

    if on_status:
        ws_lbl = f" + Web({ws_meta['count']} via {ws_meta['provider']})" if ws_meta["count"] else ""
        on_status(f"Direct Chat -> {prov}/{model} (ctx {eff_ctx:,}{ws_lbl})...")
    if prov == "gemini":
        ok_g, txt_g, meta_g = _direct_chat_gemini(model, msgs, system_prompt, eff_key, eff_max_tok, timeout, cancel_event=cancel_event)
        meta_g = dict(meta_g or {})
        meta_g["web_search"] = ws_meta
        return ok_g, txt_g, meta_g
    if not base_url:
        return False, "Base URL is blank — configure it on the LLMs tab.", {"web_search": ws_meta}

    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    req_body = {"model": model, "messages": msgs, "max_tokens": eff_max_tok, "temperature": 0.4, "stream": False}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if eff_key and eff_key.lower() != "none":
        headers["Authorization"] = f"Bearer {eff_key}"
    t0 = time.monotonic()
    try:
        code, raw = _http_json_request(endpoint, payload=req_body, headers=headers, timeout=timeout, cancel_event=cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            return False, "Cancelled by user.", {}
        dur_ms = int((time.monotonic() - t0) * 1000)
        if not (200 <= code < 300):
            msg = raw.strip()
            if msg:
                try:
                    j = json.loads(msg)
                    err = j.get("error")
                    msg = (err.get("message") if isinstance(err, dict) else str(err or "")) or msg
                except Exception:
                    pass
            return False, (f"HTTP {code}: {msg}" if msg else f"HTTP {code}"), {}
        doc = json.loads(raw)
        msg_obj = ((doc.get("choices") or [{}])[0].get("message") or {})
        txt = _strip_empty_think_tags(str(msg_obj.get("content") or ""))
        if not txt:
            txt = str(msg_obj.get("reasoning_content") or "").strip()
        usage = doc.get("usage") if isinstance(doc.get("usage"), dict) else {}
        if not txt:
            return False, "Model returned an empty response.", {"duration_ms": dur_ms, "usage": usage, "web_search": ws_meta}
        return True, txt, {"duration_ms": dur_ms, "usage": usage, "provider": prov, "model": model, "web_search": ws_meta}
    except Exception as ex:
        return False, str(ex), {"web_search": ws_meta}


def _abort_http_conn(conn, resp=None) -> None:
    """Shutdown and close the raw socket so a blocked resp.readline() thread unblocks immediately on Windows."""
    import socket as _sock

    socks = []
    if conn is not None and getattr(conn, "sock", None) is not None:
        socks.append(conn.sock)
    raw = getattr(getattr(resp, "fp", None), "raw", None)
    rsock = getattr(raw, "_sock", None)
    if rsock is not None and rsock not in socks:
        socks.append(rsock)
    for s in socks:
        try:
            s.shutdown(_sock.SHUT_RDWR)
        except Exception:
            pass
        try:
            if hasattr(s, "_real_close"):
                s._real_close()
            else:
                s.close()
        except Exception:
            pass
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def _read_openai_sse_stream(resp, conn, *, eff_to: float, show_thinking: bool, on_chunk=None, cancel_event=None) -> tuple[bool, str]:
    """Consume an OpenAI SSE HTTPResponse line-by-line without short socket timeouts (avoids SocketIO poisoning)."""
    import queue as _queue

    # Keep socket timeout at the full idle budget; poll a daemon reader thread's queue for instant cancel & timeout.
    if conn is not None and conn.sock is not None:
        try:
            conn.sock.settimeout(max(float(eff_to), 10.0) + 10.0)
        except Exception:
            pass
    line_q: _queue.Queue[tuple[str, Any]] = _queue.Queue()
    stop_reader = threading.Event()

    def _reader() -> None:
        try:
            while not stop_reader.is_set():
                ln = resp.readline()
                line_q.put(("line", ln))
                if not ln:
                    break
        except Exception as ex:
            if not stop_reader.is_set():
                line_q.put(("err", ex))

    threading.Thread(target=_reader, daemon=True, name="chat-sse-reader").start()
    full_parts: list[str] = []
    think_parts: list[str] = []
    in_think = False
    last_data = time.monotonic()
    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                stop_reader.set()
                _abort_http_conn(conn, resp)
                return False, "Cancelled by user."
            try:
                kind, item = line_q.get(timeout=0.25)
            except _queue.Empty:
                if time.monotonic() - last_data >= eff_to:
                    stop_reader.set()
                    _abort_http_conn(conn, resp)
                    return False, f"Timed out after {int(eff_to)}s waiting for model stream."
                continue
            if kind == "err":
                if cancel_event is not None and cancel_event.is_set():
                    return False, "Cancelled by user."
                return False, str(item)
            line = item
            if not line:
                break
            last_data = time.monotonic()
            s = line.decode("utf-8", errors="replace").strip()
            if not s or s.startswith(":") or not s.startswith("data:"):
                continue
            data_s = s[5:].strip()
            if data_s == "[DONE]":
                break
            try:
                obj = json.loads(data_s)
            except Exception:
                continue
            delta = ((obj.get("choices") or [{}])[0].get("delta") or {}) if isinstance(obj.get("choices"), list) and obj["choices"] else {}
            r_tok = str(delta.get("reasoning_content") or delta.get("reasoning") or delta.get("thought") or "")
            if r_tok:
                think_parts.append(r_tok)
                if show_thinking and on_chunk:
                    on_chunk(r_tok, True)
            c_tok = str(delta.get("content") or "")
            if c_tok:
                if not show_thinking:
                    if "<think>" in c_tok:
                        in_think = True
                        c_tok = c_tok.split("<think>", 1)[0]
                    if in_think:
                        if "</think>" in c_tok:
                            in_think = False
                            c_tok = c_tok.split("</think>", 1)[1]
                        else:
                            c_tok = ""
                if c_tok:
                    full_parts.append(c_tok)
                    if on_chunk:
                        on_chunk(c_tok, False)
    finally:
        stop_reader.set()
        _abort_http_conn(conn, resp)
    txt = "".join(full_parts).strip() or "".join(think_parts).strip()
    return (bool(txt), txt or "Model returned an empty response.")


def stream_simple_chat_turn(
    slot: dict,
    messages: list[dict[str, str]],
    *,
    api_key: str = "",
    temperature: float = 0.7,
    max_tokens: int = 4096,
    timeout: float = 120.0,
    cold_load_timeout: float = 480.0,
    show_thinking: bool = True,
    on_chunk=None,
    on_status=None,
    cancel_event=None,
    vault_path: Path | None = None,
    data_dir: Path | None = None,
) -> tuple[bool, str, dict]:
    """Stream one simple OpenAI-compatible (or Gemini) chat turn token-by-token via stdlib http.client."""
    import http.client

    prov = str(slot.get("provider") or "openai").strip().lower()
    model = str(slot.get("model") or "").strip() or "local-model"
    base_url = str(slot.get("base_url") or "").strip().rstrip("/")
    snum = slot.get("slot")
    eff_key = (api_key or "").strip()
    if not eff_key:
        if snum is not None:
            eff_key = get_llm_slot_api_key(int(snum), prov, vault_path=vault_path)
        if not eff_key:
            eff_key = _cline_saved_api_key(prov, data_dir=data_dir)
    t0 = time.monotonic()
    if prov == "gemini":
        if on_status:
            on_status(f"Chat UI -> Gemini/{model}...")
        ok_g, txt_g, meta_g = _direct_chat_gemini(model, messages, "", eff_key, int(max_tokens or 4096), timeout, cancel_event=cancel_event)
        if ok_g and txt_g and on_chunk:
            on_chunk(txt_g, False)
        return ok_g, txt_g, meta_g
    if not base_url:
        return False, "Base URL is blank — configure it on the LLMs tab.", {}

    load_info = get_model_load_state(slot, model, api_key=eff_key, timeout=1.5)
    is_cold = bool(
        str(slot.get("tier") or "Local").strip() != "Cloud"
        and load_info.get("online")
        and load_info.get("available")
        and str(load_info.get("state") or "") in ("unloaded", "loading")
    )
    eff_to = max(float(timeout), float(cold_load_timeout)) if is_cold else float(timeout)
    if on_status:
        on_status(f"Loading {model} on {slot.get('name') or base_url}..." if is_cold else f"Streaming from {slot.get('name') or prov}/{model}...")

    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    parsed = urllib.parse.urlparse(endpoint)
    host, is_https = (parsed.hostname or "127.0.0.1"), (parsed.scheme.lower() == "https")
    port = parsed.port or (443 if is_https else 80)
    path = (parsed.path or "/v1/chat/completions") + (f"?{parsed.query}" if parsed.query else "")
    payload = {
        "model": model,
        "messages": [{"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")} for m in messages],
        "stream": True,
        "temperature": float(temperature),
        "max_tokens": int(max_tokens or 4096),
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json", "Content-Length": str(len(raw))}
    if eff_key and eff_key.lower() != "none":
        headers["Authorization"] = f"Bearer {eff_key}"
    conn: http.client.HTTPConnection | None = None
    try:
        conn = http.client.HTTPSConnection(host, port, timeout=8.0) if is_https else http.client.HTTPConnection(host, port, timeout=8.0)
        conn.connect()
        if conn.sock is not None:
            conn.sock.settimeout(eff_to)
        conn.request("POST", path, body=raw, headers=headers)
        resp = conn.getresponse()
        status = int(resp.status)
        if not (200 <= status < 300):
            err_raw = resp.read(4096).decode("utf-8", errors="replace").strip()
            return False, (f"HTTP {status}: {err_raw[:400]}" if err_raw else f"HTTP {status}"), {}
        ctype = (resp.getheader("Content-Type") or "").lower()
        if "text/event-stream" not in ctype and "application/json" in ctype:
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt = str(((doc.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
            if not show_thinking:
                txt = _strip_empty_think_tags(txt)
            if txt and on_chunk:
                on_chunk(txt, False)
            return bool(txt), (txt or "Model returned an empty response."), {"duration_ms": int((time.monotonic() - t0) * 1000), "model": model}
        ok_s, txt_s = _read_openai_sse_stream(resp, conn, eff_to=eff_to, show_thinking=show_thinking, on_chunk=on_chunk, cancel_event=cancel_event)
        return ok_s, txt_s, {"duration_ms": int((time.monotonic() - t0) * 1000), "model": model, "provider": prov}
    except Exception as ex:
        return False, str(ex), {"duration_ms": int((time.monotonic() - t0) * 1000)}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


PROTOCOL_DEFAULT_PORTS: dict[str, int] = {
    "http": 80,
    "https": 443,
    "ssh": 22,
    "ssh-dpapi": 22,
    "ssh-key": 22,
    "winrm": 5985,
    "rdp": 3389,
    "local": 0,
}


def resolve_workspace_endpoint(ws: dict[str, Any] | None) -> dict[str, Any]:
    """Resolve effective (protocol, host, port, effective_url), strictly honoring any custom port override."""
    w = dict(ws or {})
    proto = str(w.get("protocol") or "local").strip().lower() or "local"
    host = str(w.get("host") or "").strip()
    raw_url = str(w.get("url") or w.get("uri_or_path") or "").strip()
    try:
        explicit_port = max(0, min(65535, int(w.get("port") or 0)))
    except (ValueError, TypeError):
        explicit_port = 0

    parsed = urllib.parse.urlparse(raw_url) if raw_url.lower().startswith(("http://", "https://")) else None
    if parsed is not None:
        url_scheme = (parsed.scheme or "http").lower()
        if proto not in ("http", "https"):
            proto = url_scheme
        url_host = parsed.hostname or host or "127.0.0.1"
        url_port = parsed.port or 0
        eff_port = explicit_port if explicit_port > 0 else (url_port if url_port > 0 else PROTOCOL_DEFAULT_PORTS.get(proto, 80))
        default_for_scheme = 443 if proto == "https" else 80
        netloc = f"{url_host}:{eff_port}" if eff_port and eff_port != default_for_scheme else url_host
        path_q = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        eff_url = f"{proto}://{netloc}{path_q}"
        return {"protocol": proto, "host": url_host, "port": eff_port, "effective_url": eff_url, "is_http": True}

    eff_host = host or "127.0.0.1"
    eff_port = explicit_port if explicit_port > 0 else PROTOCOL_DEFAULT_PORTS.get(proto, 0)
    if proto in ("http", "https"):
        default_for_scheme = 443 if proto == "https" else 80
        netloc = f"{eff_host}:{eff_port}" if eff_port and eff_port != default_for_scheme else eff_host
        return {"protocol": proto, "host": eff_host, "port": eff_port, "effective_url": f"{proto}://{netloc}/", "is_http": True}
    return {"protocol": proto, "host": eff_host, "port": eff_port, "effective_url": raw_url, "is_http": False}


def check_test_folder(folder_path: str | Path) -> dict[str, Any]:
    """Check / Test whether the application can access (exists, read, write) a local folder."""
    raw = str(folder_path or "").strip()
    if not raw:
        return {"ok": False, "kind": "folder", "path": "", "readable": False, "writable": False, "item_count": 0, "summary": "[FAIL] Folder path is blank."}
    p = Path(raw)
    if not p.exists():
        return {"ok": False, "kind": "folder", "path": raw, "readable": False, "writable": False, "item_count": 0, "summary": f"[FAIL] Folder does not exist: {raw}"}
    if not p.is_dir():
        return {"ok": False, "kind": "folder", "path": raw, "readable": False, "writable": False, "item_count": 0, "summary": f"[FAIL] Path is not a directory: {raw}"}
    try:
        items = list(os.listdir(p))
        readable = True
    except OSError as ex:
        return {"ok": False, "kind": "folder", "path": raw, "readable": False, "writable": False, "item_count": 0, "summary": f"[FAIL] Cannot read folder '{p.name}': {ex}"}
    writable = False
    probe = p / f".hub_access_probe_{os.getpid()}.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        writable = True
    except OSError:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
    mode_lbl = "read/write OK" if writable else "read-only"
    return {
        "ok": True,
        "kind": "folder",
        "path": str(p),
        "readable": readable,
        "writable": writable,
        "item_count": len(items),
        "summary": f"[PASS] Folder accessible ({mode_lbl}, {len(items)} item(s)): {p.name or str(p)}",
    }


def _tcp_probe(host: str, port: int, timeout: float = 2.5) -> tuple[bool, int, str]:
    import socket
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True, int((time.monotonic() - t0) * 1000), ""
    except OSError as ex:
        return False, int((time.monotonic() - t0) * 1000), str(ex)


def check_test_workspace(ws: dict[str, Any] | None, *, timeout: float = 3.0) -> dict[str, Any]:
    """Check / Test whether the application can connect to / access a Workspace (honoring custom overridden ports)."""
    import http.client
    import ssl

    w = dict(ws or {})
    ep = resolve_workspace_endpoint(w)
    proto, host, port, eff_url = ep["protocol"], ep["host"], int(ep["port"] or 0), ep["effective_url"]
    name = str(w.get("name") or host or "Workspace").strip()
    details: list[str] = []
    ok_conn = True

    if ep["is_http"] and eff_url:
        parsed = urllib.parse.urlparse(eff_url)
        h_host = parsed.hostname or host
        is_https = parsed.scheme.lower() == "https"
        h_port = parsed.port or (443 if is_https else 80)
        h_path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        t0 = time.monotonic()
        conn = None
        try:
            if is_https:
                conn = http.client.HTTPSConnection(h_host, h_port, timeout=timeout, context=ssl._create_unverified_context())
            else:
                conn = http.client.HTTPConnection(h_host, h_port, timeout=timeout)
            conn.request("HEAD", h_path, headers={"User-Agent": "AI-Primer-Agent/1.0"})
            st = int(conn.getresponse().status)
            ms = int((time.monotonic() - t0) * 1000)
            ok_conn = st < 500
            details.append(f"{'OK' if ok_conn else 'ERR'} {eff_url} -> HTTP {st} ({ms}ms)")
        except Exception as ex:
            ok_conn = False
            details.append(f"ERR {eff_url}: {ex}")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
    elif proto == "local" or host.lower() in ("127.0.0.1", "localhost", "::1"):
        if port > 0:
            ok_p, ms, err_p = _tcp_probe("127.0.0.1", port, timeout=timeout)
            ok_conn = ok_p
            details.append(f"{'OK' if ok_p else 'ERR'} localhost:{port} ({ms}ms)" + (f" — {err_p}" if err_p else ""))
        else:
            details.append("OK localhost reachable (local OS)")
    else:
        if port <= 0:
            port = PROTOCOL_DEFAULT_PORTS.get(proto, 22)
        ok_p, ms, err_p = _tcp_probe(host, port, timeout=timeout)
        ok_conn = ok_p
        details.append(f"{'OK' if ok_p else 'ERR'} {host}:{port} ({proto}, {ms}ms)" + (f" — {err_p}" if err_p else ""))

    fld_ok = True
    for fld in (w.get("folders") or []):
        fs = str(fld).strip()
        if fs:
            fr = check_test_folder(fs)
            details.append(fr["summary"])
            if not fr["ok"]:
                fld_ok = False
    svc_ok = True
    for conn in (w.get("connections") or []):
        if isinstance(conn, dict) and int(conn.get("port") or 0) > 0:
            cp = int(conn["port"])
            ch = "127.0.0.1" if (proto == "local" or host.lower() in ("localhost", "127.0.0.1")) else host
            ok_c, ms_c, err_c = _tcp_probe(ch, cp, timeout=min(timeout, 2.0))
            details.append(f"{'OK' if ok_c else 'ERR'} Connection {conn.get('name') or cp} ({ch}:{cp}, {ms_c}ms)" + (f" — {err_c}" if err_c else ""))
            if not ok_c:
                svc_ok = False
    for svc in (w.get("services") or []):
        if isinstance(svc, dict) and int(svc.get("port") or 0) > 0:
            sp = int(svc["port"])
            sh = "127.0.0.1" if (proto == "local" or host.lower() in ("localhost", "127.0.0.1")) else host
            ok_s, ms_s, err_s = _tcp_probe(sh, sp, timeout=min(timeout, 2.0))
            details.append(f"{'OK' if ok_s else 'ERR'} Service {svc.get('name') or sp} ({sh}:{sp}, {ms_s}ms)" + (f" — {err_s}" if err_s else ""))
            if not ok_s:
                svc_ok = False

    overall_ok = bool(ok_conn and fld_ok and svc_ok)
    ep_lbl = eff_url if ep["is_http"] else (f"{host}:{port}" if port > 0 else host)
    return {
        "ok": overall_ok,
        "kind": "workspace",
        "name": name,
        "endpoint": ep,
        "details": details,
        "summary": f"{'[PASS]' if overall_ok else '[FAIL]'} Workspace '{name}' ({ep_lbl}) — {details[0] if details else 'checked'}",
    }


def check_test_task(
    task: dict[str, Any],
    *,
    project_dir: str = "",
    workspace: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check / Test a Task using explicit 'How to Check / Test' criteria or implicit wording from the Task."""
    title = str(task.get("title") or "Untitled Task").strip()
    desc = str(task.get("description") or "").strip()
    explicit = str(task.get("check_test") or task.get("how_to_check_test") or task.get("comments") or task.get("notes") or "").strip()
    mode = "explicit" if explicit else "implicit"
    criteria_text = explicit if explicit else (desc or title)

    pdir = str(project_dir or task.get("project_folder") or "").strip()
    folder_checks: list[dict[str, Any]] = []
    if pdir:
        folder_checks.append(check_test_folder(pdir))
    for fld in (task.get("folders") or []):
        fs = str(fld).strip()
        if fs and fs != pdir:
            folder_checks.append(check_test_folder(fs))

    ws_check = check_test_workspace(workspace) if isinstance(workspace, dict) and (workspace.get("host") or workspace.get("url")) else None
    env_ok = all(fc["ok"] for fc in folder_checks) and (True if ws_check is None else bool(ws_check["ok"]))

    prompt_lines = [
        f"Run a focused Check / Test verification for Task '{title}'.",
        f"- Check Criteria Source: {mode.upper()} ({'user-provided How to Check / Test' if mode == 'explicit' else 'implicit from Task wording'}).",
        f"- Criteria: {criteria_text}",
    ]
    if pdir:
        prompt_lines.append(f"- Project Folder: {pdir}")
    prompt_lines.append("Execute concrete checks/tests against the workspace and report PASS or FAIL with exact evidence.")
    prompt = "\n".join(prompt_lines)
    mode_lbl = "explicit Check/Test criteria" if mode == "explicit" else "implicit Task wording"
    fail_parts = [fc["summary"] for fc in folder_checks if not fc["ok"]]
    if ws_check and not ws_check["ok"]:
        fail_parts.append(ws_check["summary"])
    summary = (
        f"[PASS] Ready to test '{title}' ({mode_lbl}; {len(folder_checks)} folder(s) accessible)"
        if env_ok
        else f"[FAIL] Pre-check failed for '{title}': {'; '.join(fail_parts)}"
    )
    return {
        "ok": env_ok,
        "kind": "task",
        "title": title,
        "criteria_mode": mode,
        "criteria_text": criteria_text,
        "folder_checks": folder_checks,
        "workspace_check": ws_check,
        "prompt": prompt,
        "summary": summary,
    }


def _sessions_db_path(data_dir: Path | None = None) -> Path:
    return sb.cline_data_dir(data_dir) / "db" / "sessions.db"


TASK_CLINE_SESSION_DIRNAME = "cline_session"
set_task_cline_session_id_db = db.set_task_cline_session_id
set_project_properties_db = db.set_project_properties
get_custom_project_types_db = db.get_custom_project_types
add_custom_project_type_db = db.add_custom_project_type


def get_deployed_capabilities(*args, **kwargs):
    import hub_capabilities as _hcap
    return _hcap.get_deployed_capabilities(*args, **kwargs)


def filter_capabilities_for_selection(*args, **kwargs):
    import hub_capabilities as _hcap
    return _hcap.filter_capabilities_for_selection(*args, **kwargs)


def capability_friendly_label(kind: str, canonical: str) -> str:
    import hub_capabilities as _hcap
    return _hcap.friendly_label(kind, canonical)


def capability_canonical_name(kind: str, label_or_canonical: str, catalog=None) -> str:
    import hub_capabilities as _hcap
    return _hcap.canonical_name(kind, label_or_canonical, catalog=catalog)


def list_catalog_assets(*args, **kwargs):
    import hub_capabilities as _hcap
    return _hcap.list_catalog_assets(*args, **kwargs)


def attach_or_request_capability(*args, **kwargs):
    import hub_capabilities as _hcap
    return _hcap.attach_or_request_capability(*args, **kwargs)


def _count_session_messages(messages_file: Path) -> int:
    if not messages_file.is_file():
        return 0
    try:
        doc = json.loads(messages_file.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(doc, list):
            return len(doc)
        if isinstance(doc, dict) and isinstance(doc.get("messages"), list):
            return len(doc["messages"])
    except Exception:
        pass
    return 0


def get_task_cline_session_info(task_dir: str | Path) -> dict:
    """Read-only summary of any Cline session stored inside <task_dir>\\cline_session\\."""
    if not task_dir:
        return {"has_session": False, "session_id": "", "message_count": 0, "saved_at": ""}
    tdir = Path(task_dir)
    sdir = tdir / TASK_CLINE_SESSION_DIRNAME
    meta_f = sdir / "session_meta.json"
    if meta_f.is_file():
        try:
            meta = json.loads(meta_f.read_text(encoding="utf-8", errors="ignore"))
            sid = str(meta.get("session_id") or "").strip()
            if sid:
                m_cnt = int(meta.get("message_count") or 0) or _count_session_messages(sdir / f"{sid}.messages.json")
                return {
                    "has_session": True, "session_id": sid,
                    "message_count": m_cnt, "saved_at": str(meta.get("saved_at") or ""),
                }
        except Exception:
            pass
    tj = tdir / "task.json"
    if tj.is_file():
        try:
            tdoc = json.loads(tj.read_text(encoding="utf-8-sig", errors="ignore"))
            sid = str(tdoc.get("cline_session_id") or "").strip()
            if sid:
                return {"has_session": True, "session_id": sid, "message_count": 0, "saved_at": ""}
        except Exception:
            pass
    return {"has_session": False, "session_id": "", "message_count": 0, "saved_at": ""}


def _find_latest_session_row_for_cwd(
    sessions_db: Path, *, session_id: str = "", cwd: str = "", min_updated_at: str = "",
) -> dict | None:
    if not sessions_db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{sessions_db}?mode=ro", uri=True, timeout=1.5)
        con.row_factory = sqlite3.Row
        try:
            if session_id:
                row = con.execute("SELECT * FROM sessions WHERE session_id=? LIMIT 1", (session_id,)).fetchone()
                return dict(row) if row else None
            rows = con.execute("SELECT * FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 25").fetchall()
            norm_cwd = str(Path(cwd)).lower().rstrip("\\/") if cwd else ""
            for r in rows:
                rd = dict(r)
                if norm_cwd and str(rd.get("cwd") or "").lower().rstrip("\\/") != norm_cwd:
                    continue
                if min_updated_at and str(rd.get("updated_at") or "") < min_updated_at:
                    continue
                return rd
        finally:
            con.close()
    except Exception:
        return None
    return None


def save_task_cline_session(
    task_dir: str | Path,
    session_id: str = "",
    *,
    cwd: str = "",
    min_updated_at: str = "",
    data_dir: Path | None = None,
    archive_existing: bool = False,
) -> dict:
    """Snapshot a Cline session from isolated portable Cline data into <task_dir>\\cline_session\\."""
    if not task_dir:
        return {"ok": False, "session_id": "", "message_count": 0, "error": "Missing task_dir"}
    tdir = Path(task_dir)
    tdir.mkdir(parents=True, exist_ok=True)
    base_data = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    sdb = base_data / "db" / "sessions.db"
    sid = str(session_id or "").strip()
    row = _find_latest_session_row_for_cwd(sdb, session_id=sid, cwd=cwd, min_updated_at=min_updated_at)
    if not sid and row:
        sid = str(row.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "session_id": "", "message_count": 0, "error": "No matching Cline session found"}

    src_dir = base_data / "sessions" / sid
    dst_dir = tdir / TASK_CLINE_SESSION_DIRNAME
    if archive_existing and dst_dir.is_dir():
        old_meta = dst_dir / "session_meta.json"
        if old_meta.is_file():
            try:
                old_sid = str(json.loads(old_meta.read_text(encoding="utf-8", errors="ignore")).get("session_id") or "")
            except Exception:
                old_sid = ""
            if old_sid and old_sid != sid:
                arch = dst_dir / f"archive_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
                arch.mkdir(parents=True, exist_ok=True)
                for f in list(dst_dir.iterdir()):
                    if f.is_file():
                        shutil.move(str(f), str(arch / f.name))

    dst_dir.mkdir(parents=True, exist_ok=True)
    copied_files: list[str] = []
    if src_dir.is_dir():
        for f in src_dir.iterdir():
            if f.is_file():
                shutil.copy2(f, dst_dir / f.name)
                copied_files.append(f.name)
    elif row:
        for pk in ("transcript_path", "messages_path"):
            p_str = str(row.get(pk) or "").strip()
            if p_str and Path(p_str).is_file():
                shutil.copy2(Path(p_str), dst_dir / Path(p_str).name)
                copied_files.append(Path(p_str).name)

    msg_count = _count_session_messages(dst_dir / f"{sid}.messages.json")
    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    meta = {
        "schema_version": 1, "session_id": sid, "saved_at": now_iso,
        "message_count": msg_count, "cwd": str(cwd or (row or {}).get("cwd") or ""),
        "files": sorted(copied_files), "db_row": dict(row) if row else {},
    }
    (dst_dir / "session_meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    tj = tdir / "task.json"
    if tj.is_file():
        try:
            tdoc = json.loads(tj.read_text(encoding="utf-8-sig"))
            if isinstance(tdoc, dict) and tdoc.get("cline_session_id") != sid:
                tdoc["cline_session_id"] = sid
                tj.write_text(json.dumps(tdoc, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return {"ok": True, "session_id": sid, "message_count": msg_count, "session_dir": str(dst_dir), "files": copied_files}


def archive_task_cline_session(task_dir: str | Path) -> str:
    """Move an existing <task_dir>\\cline_session\\ snapshot into an archive_<ts> subfolder so a fresh session starts cleanly."""
    if not task_dir:
        return ""
    sdir = Path(task_dir) / TASK_CLINE_SESSION_DIRNAME
    if not sdir.is_dir():
        return ""
    files = [f for f in sdir.iterdir() if f.is_file()]
    if not files:
        return ""
    arch = sdir / f"archive_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    arch.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.move(str(f), str(arch / f.name))
    return str(arch)


def load_task_cline_session(
    task_dir: str | Path,
    *,
    target_cwd: str = "",
    data_dir: Path | None = None,
) -> dict:
    """Hydrate a Task's stored Cline session from <task_dir>\\cline_session\\ into isolated portable Cline data."""
    if not task_dir:
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
    tdir = Path(task_dir)
    sdir = tdir / TASK_CLINE_SESSION_DIRNAME
    meta_f = sdir / "session_meta.json"
    if not meta_f.is_file():
        info = get_task_cline_session_info(tdir)
        if info["has_session"]:
            return {"ok": True, "session_id": info["session_id"], "message_count": info["message_count"], "hydrated": False}
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
    try:
        meta = json.loads(meta_f.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}
    sid = str(meta.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "session_id": "", "message_count": 0, "hydrated": False}

    base_data = Path(data_dir) if data_dir is not None else portable_cline_data_dir()
    dst_sess_dir = base_data / "sessions" / sid
    dst_sess_dir.mkdir(parents=True, exist_ok=True)
    hydrated = False
    for f in sdir.iterdir():
        if not f.is_file() or f.name == "session_meta.json":
            continue
        dst_f = dst_sess_dir / f.name
        try:
            if (not dst_f.exists()) or f.stat().st_mtime > dst_f.stat().st_mtime:
                shutil.copy2(f, dst_f)
                hydrated = True
        except OSError:
            pass

    eff_cwd = str(target_cwd or meta.get("cwd") or "")
    sdb = base_data / "db" / "sessions.db"
    db_row = dict(meta.get("db_row") or {})
    if sdb.is_file() and db_row:
        try:
            con = sqlite3.connect(str(sdb), timeout=2.0)
            try:
                cols = [str(r[1]) for r in con.execute("PRAGMA table_info(sessions)").fetchall()]
                if cols:
                    t_path, m_path = str(dst_sess_dir / f"{sid}.json"), str(dst_sess_dir / f"{sid}.messages.json")
                    if eff_cwd:
                        db_row["cwd"] = eff_cwd
                        db_row["workspace_root"] = eff_cwd
                    db_row["session_id"] = sid
                    if Path(t_path).is_file():
                        db_row["transcript_path"] = t_path
                    if Path(m_path).is_file():
                        db_row["messages_path"] = m_path
                    use_cols = [c for c in cols if c in db_row]
                    if "session_id" in use_cols:
                        ph = ", ".join("?" for _ in use_cols)
                        cn = ", ".join(f'"{c}"' for c in use_cols)
                        con.execute(f"INSERT OR REPLACE INTO sessions ({cn}) VALUES ({ph})", tuple(db_row[c] for c in use_cols))
                        con.commit()
                        hydrated = True
            finally:
                con.close()
        except Exception:
            pass

    msg_count = _count_session_messages(dst_sess_dir / f"{sid}.messages.json") or int(meta.get("message_count") or 0)
    return {"ok": True, "session_id": sid, "message_count": msg_count, "hydrated": hydrated}


def _render_auto_issue_md(brief_md: str, ctx: dict, clean_err: str, safe_extra: dict) -> str:
    lines = [
        brief_md.rstrip(), "", "## Issue Triggering Context",
        f"- **Item Type:** `Issue` | **Priority:** `High` | **Status:** `Open` | **Source:** `{ctx['source']}`",
        f"- **Detected At:** `{ctx['now_iso']}`",
        f"- **Triggering Project:** `{ctx['pname']}` (`{ctx['ptype']}`) — `{ctx['pdir']}`",
        f"- **Triggering Task:** `{ctx['t_title']}`" + (f" (DB ID: `{ctx['t_id']}`)" if ctx.get("t_id") else ""),
    ]
    if ctx.get("t_dir"):
        lines.append(f"- **Triggering Task Folder:** `{ctx['t_dir']}`")
    if ctx.get("llm_info"):
        lines.append(f"- **Active LLM:** `{vault.redact_secrets(str(ctx['llm_info']))}`")
    lines.extend([
        f"- **Workspace:** `{ctx['ws_summary']}`", f"- **Log File:** `{ctx['log_file']}`",
        "", "## Error / Failure Details", "```text", clean_err, "```",
    ])
    if safe_extra:
        lines.extend(["", "## Additional Context", "```json", json.dumps(safe_extra, indent=2, ensure_ascii=False), "```"])
    return "\n".join(lines) + "\n"


def _alloc_auto_issue_dir(project_dir: Path, today: str, slug: str) -> Path:
    tasks_root = project_dir / proj.TASKS_DIR_NAME
    tasks_root.mkdir(parents=True, exist_ok=True)
    base_name = f"{today} - Issue - {slug}"
    issue_dir, idx = tasks_root / base_name, 2
    while issue_dir.exists():
        issue_dir = tasks_root / f"{base_name} ({idx})"
        idx += 1
    issue_dir.mkdir(parents=True, exist_ok=True)
    (issue_dir / proj.LOGS_DIR_NAME).mkdir(parents=True, exist_ok=True)
    return issue_dir


def _persist_and_log_auto_issue(
    *,
    pdir: Path, issue_dir: Path, issue_title: str, ptype: str, issue_desc: str,
    src_lbl: str, pname: str, t_title: str, trigger_task_id: int | None, t_dir_s: str,
    one_line_err: str, eff_log_dir: Path, db_path: Path | None, install_root: Path | None,
    mirror_to_admin_root: bool,
) -> tuple[dict | None, bool]:
    active_db = Path(db_path).resolve() if db_path is not None else _hp.get_default_db_path().resolve()
    ui_el = f"{pname} / {t_title}"[:120]
    t_rec = upsert_task_db(
        str(pdir), str(issue_dir), issue_title, ptype, description=issue_desc, status="Open",
        comments=f"Auto-created from {src_lbl} | Project: {pname} | Task: {t_title}",
        parent_task_id=trigger_task_id, item_type="Issue", priority="High",
        app_area=src_lbl, ui_element=ui_el, db_path=active_db,
    )
    admin_mirrored = False
    admin_root = Path(install_root).resolve() if install_root is not None else _hp.get_install_root().resolve()
    admin_db = _hp.get_default_db_path(admin_root).resolve()
    if mirror_to_admin_root and admin_db != active_db:
        try:
            upsert_task_db(
                str(pdir), str(issue_dir), issue_title, ptype, description=issue_desc, status="Open",
                comments=f"Mirrored Issue from {pdir} | Project: {pname} | Task: {t_title}",
                parent_task_id=None, item_type="Issue", priority="High",
                app_area=src_lbl, ui_element=ui_el, db_path=admin_db,
            )
            admin_mirrored = True
        except Exception:
            admin_mirrored = False
    ev_details = {
        "issue_id": int(t_rec["id"]) if isinstance(t_rec, dict) and t_rec.get("id") else None,
        "issue_title": issue_title, "issue_dir": str(issue_dir), "source": src_lbl,
        "project_name": pname, "project_dir": str(pdir), "project_type": ptype,
        "task_title": t_title, "task_id": trigger_task_id, "task_dir": t_dir_s,
        "error": one_line_err[:360], "admin_mirrored": admin_mirrored,
    }
    try:
        log_event("issue", "auto_issue_created", status="error", details=ev_details, log_dir=eff_log_dir, project_dir=str(pdir), task_dir=str(issue_dir))
    except Exception:
        pass
    if mirror_to_admin_root:
        admin_logs = admin_root / proj.LOGS_DIR_NAME
        try:
            if admin_logs.resolve() != eff_log_dir.resolve():
                log_event("issue", "auto_issue_created", status="error", details=ev_details, log_dir=admin_logs)
        except Exception:
            pass
    return t_rec, admin_mirrored


def record_auto_issue(
    *,
    project_dir: str | Path,
    error_message: str,
    source: str = "error",
    project_name: str = "",
    project_type: str = "IT Services",
    trigger_task_title: str = "",
    trigger_task_id: int | None = None,
    trigger_task_dir: str = "",
    workspace: dict | None = None,
    llm_info: str = "",
    extra_details: dict | None = None,
    db_path: Path | None = None,
    log_dir: Path | None = None,
    install_root: Path | None = None,
    mirror_to_admin_root: bool = True,
) -> dict:
    """Create an 'Issue' under <project_dir>\\Tasks\\ (Task template), log to Logs\\cline_*.log, and mirror to master install root."""
    import hub_playbooks as hpb

    pdir = Path(project_dir).expanduser().resolve() if str(project_dir or "").strip() else _hp.get_app_root().resolve()
    pdir.mkdir(parents=True, exist_ok=True)
    pname = (project_name or "").strip() or pdir.name or "Project"
    ptype = normalize_project_type(project_type or "IT Services")
    src_lbl = str(source or "error").strip() or "error"
    t_title = (trigger_task_title or "").strip() or "(Active Session / No Specific Task)"
    t_dir_s = str(trigger_task_dir or "").strip()
    clean_err = vault.redact_secrets(str(error_message or "Unknown error")).strip() or "Unknown error"
    one_line_err = re.sub(r"\s+", " ", clean_err).strip()
    short_err = (one_line_err[:62] + "...") if len(one_line_err) > 65 else one_line_err
    now_iso, today = _dt.datetime.now().isoformat(timespec="seconds"), _dt.date.today().isoformat()

    issue_title = f"[{pname} / {t_title}] {src_lbl}: {short_err}"[:140]
    safe_slug = re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*]+', "_", f"{pname}_{t_title}_{src_lbl}")).strip(" ._")[:68] or "Auto_Issue"
    issue_dir = _alloc_auto_issue_dir(pdir, today, safe_slug)
    eff_log_dir = Path(log_dir) if log_dir is not None else (pdir / proj.LOGS_DIR_NAME)
    active_log_file = str(hlog.events_log_path(eff_log_dir))
    ws_dict = dict(workspace or {})
    ws_summary = str(ws_dict.get("name") or ws_dict.get("host") or "localhost (127.0.0.1)")
    safe_extra = hlog.sanitize_value(extra_details) if isinstance(extra_details, dict) else {}

    brief = hpb.compile_structured_brief(
        entity_type="task", title=issue_title, project_type=ptype, workspace=ws_dict, template=None,
        values={"project": f"{pname} ({pdir})", "triggering_task": t_title, "error_source": src_lbl, "summary": one_line_err[:240]},
        folders=[str(pdir)] + ([t_dir_s] if t_dir_s else []),
    )
    issue_desc = (
        f"Auto-created Issue triggered by '{src_lbl}'.\nProject: {pname} ({ptype}) — {pdir}\n"
        f"Task: {t_title}" + (f" (ID: {trigger_task_id})" if trigger_task_id else "")
        + (f"\nTask Folder: {t_dir_s}" if t_dir_s else "") + (f"\nActive LLM: {llm_info}" if llm_info else "")
        + f"\nWorkspace: {ws_summary}\nDetected At: {now_iso}\nLog File: {active_log_file}\n\nError Details:\n{clean_err}"
    )
    md_text = _render_auto_issue_md(
        brief["brief_markdown"],
        {"source": src_lbl, "now_iso": now_iso, "pname": pname, "ptype": ptype, "pdir": pdir,
         "t_title": t_title, "t_id": trigger_task_id, "t_dir": t_dir_s, "llm_info": llm_info,
         "ws_summary": ws_summary, "log_file": active_log_file},
        clean_err, safe_extra,
    )
    brief.update({
        "item_type": "Issue", "priority": "High", "status": "Open", "app_area": src_lbl,
        "ui_element": f"{pname} / {t_title}"[:120], "description": issue_desc,
        "comments": f"Auto-detected from {src_lbl} at {now_iso}", "created_at": now_iso,
        "parent_kind": "project", "parent_iid": "project",
        "trigger_project_name": pname, "trigger_project_dir": str(pdir), "trigger_project_type": ptype,
        "trigger_task_title": t_title, "trigger_task_id": trigger_task_id, "trigger_task_dir": t_dir_s,
        "error_source": src_lbl, "error_message": clean_err, "log_file": active_log_file, "extra": safe_extra,
        "folders": [str(pdir)] + ([t_dir_s] if t_dir_s else []),
    })
    md_path, json_path = issue_dir / proj.TASK_MD_NAME, issue_dir / proj.TASK_JSON_NAME
    md_path.write_text(md_text, encoding="utf-8", newline="\n")
    json_path.write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    t_rec, admin_mirrored = _persist_and_log_auto_issue(
        pdir=pdir, issue_dir=issue_dir, issue_title=issue_title, ptype=ptype, issue_desc=issue_desc,
        src_lbl=src_lbl, pname=pname, t_title=t_title, trigger_task_id=trigger_task_id, t_dir_s=t_dir_s,
        one_line_err=one_line_err, eff_log_dir=eff_log_dir, db_path=db_path, install_root=install_root,
        mirror_to_admin_root=mirror_to_admin_root,
    )
    return {
        "ok": True, "issue_id": (int(t_rec["id"]) if isinstance(t_rec, dict) and t_rec.get("id") else None),
        "title": issue_title, "issue_dir": str(issue_dir), "md_path": str(md_path), "json_path": str(json_path),
        "project_name": pname, "project_dir": str(pdir), "task_title": t_title,
        "admin_mirrored": admin_mirrored, "record": t_rec,
    }


def get_cline_session(session_id: str | None = None, cwd: str = "") -> dict | None:
    """Read-only lookup of a Cline session from isolated portable ClineData sessions.db."""
    db = _sessions_db_path()
    if not db.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
        try:
            if session_id:
                row = con.execute(
                    "SELECT session_id, source, model, cwd, messages_path, updated_at "
                    "FROM sessions WHERE session_id=? LIMIT 1",
                    (session_id,),
                ).fetchone()
            elif cwd:
                norm = str(Path(cwd)).lower().rstrip("\\/")
                rows = con.execute(
                    "SELECT session_id, source, model, cwd, messages_path, updated_at "
                    "FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 15"
                ).fetchall()
                row = next((r for r in rows if (r[3] or "").lower().rstrip("\\/") == norm), None)
            else:
                row = con.execute(
                    "SELECT session_id, source, model, cwd, messages_path, updated_at "
                    "FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 1"
                ).fetchone()
        finally:
            con.close()
        if not row:
            return None
        return {
            "session_id": row[0], "source": row[1] or "", "model": row[2] or "",
            "cwd": row[3] or "", "messages_path": row[4] or "", "updated_at": row[5] or "",
        }
    except Exception:
        return None


def list_recent_sessions(limit: int = 12) -> list[dict]:
    """List recent Cline sessions (CLI, TUI, and VSCodium) from sessions.db."""
    db = _sessions_db_path()
    if not db.is_file():
        return sb.list_recent_sessions(limit)
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
        try:
            rows = con.execute(
                "SELECT session_id, source, model, prompt, updated_at "
                "FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        finally:
            con.close()
        out = []
        for sid, src, mdl, prm, _upd in rows:
            clean = re.sub(r"<[^>]+>", " ", str(prm or "")).strip()
            clean = re.sub(r"\s+", " ", clean)[:65] or sid
            out.append({"id": sid, "title": f"[{src}] {clean}", "model": str(mdl or "")})
        return out
    except Exception:
        return sb.list_recent_sessions(limit)


def read_session_turns(messages_path: str) -> list[tuple[str, str]]:
    """Extract clean (role, text) turns from a Cline .messages.json file (hides tool noise)."""
    p = Path(messages_path) if messages_path else None
    if not p or not p.is_file():
        return []
    try:
        doc = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []
    turns: list[tuple[str, str]] = []
    for msg in doc.get("messages") or []:
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        parts: list[str] = []
        for blk in msg.get("content") or []:
            if isinstance(blk, dict) and blk.get("type") == "text":
                txt = str(blk.get("text") or "")
                if role == "user":
                    txt = re.sub(r"<mode_notice>.*?</mode_notice>", "", txt, flags=re.S)
                    txt = re.sub(r"</?user_input[^>]*>", "", txt)
                txt = txt.strip()
                if txt:
                    parts.append(txt)
        if parts:
            turns.append((role, "\n".join(parts)))
    return turns


def archive_and_trim_cline_session_file(
    messages_path: str | Path,
    max_ctx_tokens: int,
    *,
    archive_dir: str | Path | None = None,
    target_ratio: float = 0.60,
    low_ratio: float = 0.38,
    min_tail_msgs: int = 6,
) -> dict[str, Any]:
    """Pre-launch remedial archiving for oversized Cline .messages.json files (secret-redacted)."""
    import hub_router_guards as _rg
    return _rg.archive_and_trim_cline_session_file(
        messages_path, max_ctx_tokens, archive_dir=archive_dir,
        target_ratio=target_ratio, low_ratio=low_ratio, min_tail_msgs=min_tail_msgs,
        redact_fn=vault.redact_secrets,
    )


def get_work_area() -> tuple[int, int, int, int]:
    """Return Windows primary monitor work area (left, top, width, height) excluding taskbar."""
    if not sb.IS_WINDOWS:
        return (0, 0, 1920, 1040)

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rc = RECT()
    SPI_GETWORKAREA = 0x0030
    if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rc), 0):
        return (int(rc.left), int(rc.top), int(rc.right - rc.left), int(rc.bottom - rc.top))
    return (0, 0, 1920, 1040)


def _visible_top_windows() -> set[int]:
    if not sb.IS_WINDOWS:
        return set()
    user32 = ctypes.windll.user32
    hwnds: set[int] = set()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            hwnds.add(int(hwnd))
        return True

    user32.EnumWindows(cb, 0)
    return hwnds


def get_top_hwnd(tk_widget_id: int) -> int:
    if not sb.IS_WINDOWS:
        return 0
    user32 = ctypes.windll.user32
    GA_ROOT = 2
    return int(user32.GetAncestor(tk_widget_id, GA_ROOT) or user32.GetParent(tk_widget_id) or tk_widget_id)


def get_hwnd_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return outer Win32 window (x, y, w, h) or None if invalid."""
    if not sb.IS_WINDOWS or not hwnd:
        return None
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd):
        return None

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rc = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return None
    return (int(rc.left), int(rc.top), int(rc.right - rc.left), int(rc.bottom - rc.top))


def is_hwnd_alive(hwnd: int) -> bool:
    if not sb.IS_WINDOWS or not hwnd:
        return False
    user32 = ctypes.windll.user32
    return bool(user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd))


def is_hwnd_minimized(hwnd: int) -> bool:
    if not sb.IS_WINDOWS or not hwnd:
        return False
    return bool(ctypes.windll.user32.IsIconic(hwnd))


def move_hwnd(hwnd: int, x: int, y: int, w: int, h: int, restore: bool = False) -> bool:
    """Reposition/resize a Win32 window without stealing focus."""
    if not sb.IS_WINDOWS or not hwnd:
        return False
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd):
        return False
    if restore:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0004, 0x0010, 0x0040
    return bool(user32.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h),
                                    SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW))


def _snap_new_window_async(
    before_hwnds: set[int],
    rect: tuple[int, int, int, int],
    hub_hwnd: int = 0,
    on_found=None,
) -> None:
    if not sb.IS_WINDOWS:
        return
    rx, ry, rw, rh = rect

    def worker():
        deadline = time.time() + 12.0
        while time.time() < deadline:
            now_hwnds = _visible_top_windows() - before_hwnds
            for h in now_hwnds:
                if h == hub_hwnd:
                    continue
                rc = get_hwnd_rect(h)
                if rc and rc[2] >= 240:
                    move_hwnd(h, rx, ry, rw, rh, restore=True)
                    time.sleep(0.35)
                    move_hwnd(h, rx, ry, rw, rh, restore=False)
                    if on_found:
                        on_found(h, rw)
                    return
            time.sleep(0.25)

    threading.Thread(target=worker, daemon=True).start()


def open_native_ui(
    agent: str,
    cwd: str,
    session_id: str | None = None,
) -> None:
    """Open selected Agent UI (Cline TUI, OpenCode, Aider) as a free-floating window."""
    work_dir = cwd if Path(cwd).is_dir() else str(IDE_ROOT)
    if agent == "Cline":
        sync_gemini_relay()
    open_native_agent_tui(agent, work_dir, session_id if agent == "Cline" else None)


def open_and_snap_native_ui(
    agent: str,
    cwd: str,
    session_id: str | None = None,
    snap_rect: tuple[int, int, int, int] | None = None,
    hub_hwnd: int = 0,
    on_found=None,
) -> None:
    """Open native UI (Cline TUI, OpenCode, Aider) snapped to the right of the Hub."""
    work_dir = cwd if Path(cwd).is_dir() else str(IDE_ROOT)
    before = _visible_top_windows() if snap_rect else set()
    if agent == "Cline":
        sync_gemini_relay()
    open_native_agent_tui(agent, work_dir, session_id if agent == "Cline" else None)
    if snap_rect:
        _snap_new_window_async(before, snap_rect, hub_hwnd=hub_hwnd, on_found=on_found)


def get_lookup_values(category: str, active_only: bool = True, db_path: Path | None = None) -> list[dict]:
    return db.get_lookup_values(category, active_only=active_only, db_path=db_path)


# ── Normalized Workspaces Backend Wrappers ───────────────────────────────────

SCHEDULE_FILTERS = db.SCHEDULE_FILTERS
TARGET_TYPES = db.TARGET_TYPES


def upsert_target_db(target_type: str, name: str, **kwargs) -> dict:
    return db.upsert_target(target_type, name, **kwargs)


def list_targets_db(**kwargs) -> list[dict]:
    return db.list_targets(**kwargs)


def list_project_targets_db(project_id: int, **kwargs) -> list[dict]:
    return db.list_project_targets(project_id, **kwargs)


def attach_target_to_project_db(project_id: int, target_id: int, **kwargs) -> dict:
    return db.attach_target_to_project(project_id, target_id, **kwargs)


def set_project_target_enabled_db(project_id: int, target_id: int, enabled: bool, db_path: Path | None = None) -> bool:
    return db.set_project_target_enabled(project_id, target_id, enabled, db_path=db_path)


def detach_target_from_project_db(project_id: int, target_id: int, **kwargs) -> bool:
    return db.detach_target_from_project(project_id, target_id, **kwargs)


def attach_targets_to_entity_db(entity_type: str, entity_id: int, target_ids: list[int], **kwargs) -> list[dict]:
    return db.attach_targets_to_entity(entity_type, entity_id, target_ids, **kwargs)


def list_entity_targets_db(entity_type: str, entity_id: int, db_path: Path | None = None) -> list[dict]:
    return db.list_entity_targets(entity_type, entity_id, db_path=db_path)


def get_available_targets_for_entity_db(entity_type: str, entity_id: int | None = None, **kwargs) -> list[dict]:
    return db.get_available_targets_for_entity(entity_type, entity_id, **kwargs)


def sync_connected_computer_to_targets_db(entry: dict, project_id: int | None = None, db_path: Path | None = None) -> dict:
    return db.sync_connected_computer_to_targets(entry, project_id=project_id, db_path=db_path)


def query_unified_project_tree_db(**kwargs) -> dict:
    return db.query_unified_project_tree(**kwargs)


def clear_last_project() -> None:
    proj.clear_last_project()


def list_chat_history_archives_db(project_id: int | None = None, limit: int = 50, db_path: Path | None = None) -> list[dict]:
    return db.list_chat_history_archives(project_id=project_id, limit=limit, db_path=db_path)


def archive_and_clear_cline_history(
    project_dir: str = "",
    *,
    session_id: str = "",
    turns: list[tuple[str, str]] | None = None,
    project_id: int | None = None,
    task_id: int | None = None,
    agent: str = "Cline",
    db_path: Path | None = None,
    sessions_db_override: Path | None = None,
) -> dict:
    """Archive sanitized Cline/Console context history into <Project>\\History\\ + SQLite, then clear Cline session."""
    import datetime as _dt

    pdir = (project_dir or "").strip()
    eff_sid = (session_id or "").strip()
    sess_db = sessions_db_override or _sessions_db_path()

    # Collect turns from Cline sessions.db if available, merged with in-memory turns
    collected: list[tuple[str, str]] = []
    messages_file: Path | None = None
    if sess_db.is_file() and (eff_sid or pdir):
        try:
            con = sqlite3.connect(f"file:{sess_db}?mode=ro", uri=True, timeout=1.0)
            try:
                if eff_sid:
                    row = con.execute(
                        "SELECT session_id, messages_path FROM sessions WHERE session_id = ? LIMIT 1", (eff_sid,),
                    ).fetchone()
                else:
                    norm = str(Path(pdir)).lower().rstrip("\\/")
                    rows = con.execute(
                        "SELECT session_id, cwd, messages_path FROM sessions WHERE is_subagent=0 ORDER BY updated_at DESC LIMIT 20"
                    ).fetchall()
                    hit = next((r for r in rows if (r[1] or "").lower().rstrip("\\/") == norm), None)
                    row = (hit[0], hit[2]) if hit else None
            finally:
                con.close()
            if row:
                eff_sid = str(row[0] or eff_sid)
                if row[1]:
                    messages_file = Path(str(row[1]))
                    collected = read_session_turns(str(messages_file))
        except Exception:
            pass
    if not collected and turns:
        collected = [(str(r), str(t)) for r, t in turns if str(t or "").strip()]

    clean_turns = [(r, vault.redact_secrets(hlog.sanitize_text(t))) for r, t in collected]

    ts_tag = _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if pdir and Path(pdir).is_dir():
        hist_dir = Path(pdir) / proj.HISTORY_DIR_NAME
    elif _hp.is_portable_install():
        hist_dir = _hp.get_app_root() / proj.HISTORY_DIR_NAME
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        hist_dir = Path(base) / "DevHub" / "History"
    hist_dir.mkdir(parents=True, exist_ok=True)

    stem = f"{ts_tag}_{(agent or 'cline').lower().replace(' ', '_')}_history"
    json_path = hist_dir / f"{stem}.json"
    md_path = hist_dir / f"{stem}.md"

    payload = {
        "archived_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "project_dir": pdir,
        "agent": agent,
        "session_id": eff_sid,
        "turn_count": len(clean_turns),
        "turns": [{"role": r, "text": t} for r, t in clean_turns],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8", newline="\n")

    md_lines = [
        f"# Archived {agent} Context History ({payload['archived_at']})",
        "",
        f"- **Project Folder:** `{pdir or '(None — Direct Chat)'}`",
        f"- **Session ID:** `{eff_sid or '(none)'}`",
        f"- **Turns Archived:** {len(clean_turns)}",
        "",
    ]
    for r, t in clean_turns:
        who = "User" if r == "user" else (agent or "Assistant")
        md_lines.extend([f"### {who}", "", t, ""])
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8", newline="\n")

    # Record archive in SQLite chat_history_archives
    db_rec = db.record_chat_history_archive(
        project_id=project_id,
        task_id=task_id,
        session_id=eff_sid,
        agent=agent,
        turns=clean_turns,
        archive_json_path=str(json_path),
        archive_md_path=str(md_path),
        db_path=db_path,
    )

    # Clear active Cline session from sessions.db (and remove archived messages file) so next session starts clean
    cleared_cline = False
    if eff_sid and sess_db.is_file():
        try:
            con = sqlite3.connect(str(sess_db), timeout=2.0)
            try:
                with con:
                    cur = con.execute("DELETE FROM sessions WHERE session_id = ?", (eff_sid,))
                    cleared_cline = cur.rowcount > 0
            finally:
                con.close()
        except Exception:
            pass
    if messages_file is not None and messages_file.is_file():
        try:
            messages_file.unlink()
            cleared_cline = True
        except OSError:
            pass

    return {
        "archive_id": db_rec.get("id"),
        "session_id": eff_sid,
        "turn_count": len(clean_turns),
        "archive_json_path": str(json_path),
        "archive_md_path": str(md_path),
        "cleared_cline_session": cleared_cline,
    }

